// Локальный журнал: только разрешённые факты, без текста сообщений и результатов.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');

// maxPages и maxBytes согласованы: 131072 страниц по 4096 байт = 512 МиБ.
// Ориентир ёмкости: ~10-12 МиБ/день на активном OpenCode ⇒ 31 день ≈ 330-370 МиБ.
const LIMITS = Object.freeze({ retentionDays: 31, maxBytes: 512 * 1024 * 1024, maxPages: 131072, eventBytes: 4096, busyMs: 20 });
const DEFAULT_STATE = path.join(os.homedir(), '.local/state/slider-agent-telemetry');
const TYPES = new Set(['collector.attached', 'session.started', 'session.ended', 'session.compacted',
  'user.message', 'tool.started', 'tool.finished', 'skill.loaded', 'context.read', 'context.retrieval',
  'router.calculated', 'router.emitted', 'router.suppressed', 'router.delivered']);
const TOOLS = new Set(['skill', 'read', 'read_file', 'read_ex', 'exec_command', 'shell', 'execute',
  'js', 'patch', 'apply_patch', 'grep', 'glob', 'webfetch', 'websearch', 'question', 'compress',
  'subagent', 'task', 'multi_tool_use.parallel', 'ctx_execute', 'ctx_batch', 'ctx_search', 'ctx_index', 'ctx_resume']);

function database(filename, readOnly = false) {
  const driver = typeof Bun === 'undefined' ? require('node:sqlite') : require('bun:sqlite');
  const Database = driver.Database || driver.DatabaseSync;
  return new Database(filename, typeof Bun === 'undefined' ? { readOnly } : { readonly: readOnly, create: !readOnly });
}

function hash(value) { return crypto.createHash('sha256').update(String(value)).digest('hex'); }
function opaque(value) { return value == null ? null : hash(value); }
function safeFile(filename) {
  const stat = fs.lstatSync(filename);
  if (stat.isSymbolicLink() || (stat.mode & 0o077) || (process.getuid && stat.uid !== process.getuid())) {
    throw new Error('UNSAFE_STORAGE');
  }
}
function prepareState(stateDir) {
  fs.mkdirSync(stateDir, { recursive: true, mode: 0o700 });
  safeFile(stateDir);
}
function settings(stateDir) {
  safeFile(stateDir);
  safeFile(path.join(stateDir, 'config.json'));
  const config = JSON.parse(fs.readFileSync(path.join(stateDir, 'config.json'), 'utf8'));
  if (config.schema_version !== 1 || !Array.isArray(config.skills)) throw new Error('CONFIG_VERSION');
  return config;
}
function setup(stateDir = DEFAULT_STATE, root = process.cwd()) {
  prepareState(stateDir);
  const configPath = path.join(stateDir, 'config.json');
  if (fs.existsSync(configPath)) throw new Error('ALREADY_CONFIGURED');
  const skillRoot = path.join(root, '.agents/skills');
  const skills = fs.readdirSync(skillRoot, { withFileTypes: true }).filter((entry) => entry.isDirectory()).map((entry) => entry.name);
  const filename = path.join(stateDir, 'events.sqlite3');
  if (fs.existsSync(filename)) throw new Error('DATABASE_EXISTS');
  fs.closeSync(fs.openSync(filename, 'wx', 0o600));
  const db = database(filename);
  try {
    db.exec(`PRAGMA journal_mode = WAL; PRAGMA max_page_count = ${LIMITS.maxPages};
      CREATE TABLE sessions (session_id TEXT PRIMARY KEY, client TEXT NOT NULL, first_seen TEXT NOT NULL);
      CREATE TABLE events (event_id TEXT PRIMARY KEY, observed_at TEXT NOT NULL, event_type TEXT NOT NULL,
        session_id TEXT, client TEXT NOT NULL, payload TEXT NOT NULL CHECK (LENGTH(CAST(payload AS BLOB)) <= 4096));
      CREATE INDEX idx_events__observed_at ON events(observed_at);
      CREATE TABLE context_versions (context_id TEXT PRIMARY KEY, content_hash TEXT NOT NULL);
      CREATE TABLE collector_health (client TEXT PRIMARY KEY, last_written TEXT NOT NULL);
      CREATE TABLE review_annotations (annotation_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, classification TEXT NOT NULL, evidence_ref TEXT NOT NULL);
      PRAGMA user_version = 1;`);
    const insert = db.prepare('INSERT INTO context_versions VALUES (?, ?)');
    for (const skill of skills) {
      const filename = path.join(skillRoot, skill, 'SKILL.md');
      if (fs.existsSync(filename)) insert.run(skill, hash(fs.readFileSync(filename)));
    }
  } finally { db.close(); }
  fs.writeFileSync(configPath, JSON.stringify({ schema_version: 1, enabled: false, skills,
    limits: LIMITS, collector_version: 1 }, null, 2) + '\n', { mode: 0o600, flag: 'wx' });
  return { enabled: false, schema_version: 1 };
}

// Обслуживание только при старте/явной CLI-команде, никогда из record().
// Ограниченный пакет с суточным маркером; ошибка не мешает клиенту.
function maintain(stateDir = DEFAULT_STATE, limits = LIMITS) {
  let db;
  try {
    if (settings(stateDir).enabled !== true) return { status: 'DISABLED' };
    const marker = path.join(stateDir, 'maintenance.json');
    const today = new Date().toISOString().slice(0, 10);
    if (fs.existsSync(marker)) {
      safeFile(marker);
      if (JSON.parse(fs.readFileSync(marker, 'utf8')).day === today) return { status: 'ALREADY_RAN' };
    }
    const filename = path.join(stateDir, 'events.sqlite3');
    safeFile(filename);
    db = database(filename);
    db.exec('PRAGMA busy_timeout = 0');
    if (db.prepare('PRAGMA user_version').get().user_version !== 1) throw new Error('SCHEMA_VERSION');
    const cutoff = new Date(Date.now() - limits.retentionDays * 86400000).toISOString();
    db.exec('BEGIN IMMEDIATE');
    // Другой процесс мог завершить обслуживание после первоначальной проверки.
    if (fs.existsSync(marker)) {
      safeFile(marker);
      if (JSON.parse(fs.readFileSync(marker, 'utf8')).day === today) {
        db.exec('ROLLBACK');
        return { status: 'ALREADY_RAN' };
      }
    }
    // Возрастная очистка пакетами: приток (~тысячи событий/день) выше одного
    // пакета, одиночный пакет оставлял бы неограниченный хвост устаревших.
    const deleteExpired = db.prepare('DELETE FROM events WHERE event_id IN (SELECT event_id FROM events WHERE observed_at < ? LIMIT 1000)');
    let batch = deleteExpired.run(cutoff).changes;
    let deleted = batch;
    while (batch === 1000 && deleted < 20000) { batch = deleteExpired.run(cutoff).changes; deleted += batch; }
    db.exec(`DELETE FROM sessions WHERE session_id IN (SELECT session_id FROM sessions
      WHERE NOT EXISTS (SELECT 1 FROM events WHERE events.session_id = sessions.session_id) LIMIT 1000);
      DELETE FROM review_annotations WHERE annotation_id IN (SELECT annotation_id FROM review_annotations
      WHERE NOT EXISTS (SELECT 1 FROM events WHERE events.event_id = review_annotations.event_id) LIMIT 1000);
      `);
    // Давление страниц: если занято больше 90% лимита, retention может уже нечего
    // удалять (все данные свежие) — вытесняем самые старые события до 80% лимита.
    let evicted = 0;
    const pagesUsed = () => {
      const { page_count } = db.prepare('PRAGMA page_count').get();
      return page_count - db.prepare('PRAGMA freelist_count').get().freelist_count;
    };
    const pressureLow = Math.floor(limits.maxPages * 0.8);
    if (pagesUsed() > Math.floor(limits.maxPages * 0.9)) {
      const evictOldest = db.prepare('DELETE FROM events WHERE event_id IN (SELECT event_id FROM events ORDER BY observed_at ASC LIMIT 1000)');
      let batch = evictOldest.run().changes;
      evicted += batch;
      while (batch === 1000 && evicted < 20000 && pagesUsed() > pressureLow) {
        batch = evictOldest.run().changes;
        evicted += batch;
      }
    }
    const result = { status: 'PASS', day: today, deleted_events: Number(deleted),
      evicted_events: Number(evicted), batch_limit: 1000 };
    db.exec('COMMIT; PRAGMA wal_checkpoint(PASSIVE)');
    fs.writeFileSync(marker, JSON.stringify(result) + '\n', { mode: 0o600 });
    return result;
  } catch {
    try { db?.exec('ROLLBACK'); } catch {}
    return { status: 'DEFERRED', exact_reason: 'MAINTENANCE_UNAVAILABLE' };
  } finally { try { db?.close(); } catch {} }
}

function normalize(event, config, client, directory) {
  if (!TYPES.has(event.type)) throw new Error('EVENT_TYPE');
  const value = { schema_version: 1, collector_version: 1, client, event_type: event.type,
    client_version: null,
    session_id: event.sessionID == null ? null : opaque(`${client}:${event.sessionID}`),
    call_id: opaque(event.callID), worktree_id: opaque(directory),
    source_kind: client === 'codex' ? 'hook' : 'plugin', task_id: null, phase: null,
    occurred_at: null, observation_level: 'direct' };
  if (event.sourceKind === 'history') {
    value.source_kind = 'history'; value.observation_level = 'recovered';
    if (Number.isFinite(event.occurredAt) && event.occurredAt > 0 && event.occurredAt <= Date.now()) {
      value.occurred_at = new Date(event.occurredAt).toISOString();
    }
  }
  if (event.tool) value.tool = TOOLS.has(event.tool) ? event.tool : 'other';
  if (['completed', 'error', 'unknown', 'cancelled'].includes(event.status)) value.status = event.status;
  if (Number.isFinite(event.durationMs) && event.durationMs >= 0) value.duration_ms = Math.round(event.durationMs * 100) / 100;
  if (value.duration_ms !== undefined && event.durationSource === 'observer_hook_interval') value.duration_source = event.durationSource;
  if (config.skills.includes(event.skill)) value.skill = event.skill;
  if (Array.isArray(event.skills)) value.skills = [...new Set(event.skills.filter((skill) => config.skills.includes(skill)))].slice(0, 20);
  if (event.sourceID != null) value.source_id = opaque(event.sourceID);
  // Хэш версии принимается только как hex; пути и текст никогда не принимаются.
  if (/^[a-f0-9]{64}$/.test(event.version || '')) value.context_version = event.version;
  if (Number.isSafeInteger(event.offset) && event.offset >= 0) value.offset = event.offset;
  if (Number.isSafeInteger(event.limit) && event.limit >= 0) value.limit = event.limit;
  if (event.type === 'context.retrieval') {
    if (event.channel === 'qa-knowledge' && ['rag_search', 'rag_context', 'rag_explore', 'rag_affected'].includes(event.operation)) {
      value.rag_operation = event.operation;
      for (const key of ['chars', 'reused', 'gaps', 'scip']) {
        const n = event.rag?.[key];
        if (Number.isSafeInteger(n) && n >= 0 && (key !== 'scip' || n <= 1)) value[`rag_${key}`] = n;
      }
    }
    if (['slider-context', 'graphify', 'qa-docs', 'qa-knowledge', 'filesystem', 'other'].includes(event.channel)) value.channel = event.channel;
    if (/^[a-f0-9]{64}$/.test(event.queryHash || '')) value.query_hash = event.queryHash;
    if (Number.isSafeInteger(event.resultCount) && event.resultCount >= 0) value.result_count = event.resultCount;
  }
  return value;
}

function createCollector({ client, directory, stateDir = DEFAULT_STATE } = {}) {
  if (!['codex', 'opencode'].includes(client)) throw new Error('CLIENT');
  let config;
  let db;
  let gap = false;
  try { config = settings(stateDir); } catch { return { record() {}, close() {}, enabled: false }; }
  if (config.enabled !== true) return { record() {}, close() {}, enabled: false };
  const filename = path.join(stateDir, 'events.sqlite3');
  const markGap = () => {
    gap = true;
    try { fs.writeFileSync(path.join(stateDir, `${client}-incomplete.json`),
      '{"incomplete":true,"reason":"COLLECTION_FAILED","exact_loss_count":"unknown"}\n',
      { mode: 0o600, flag: 'wx' }); } catch {}
  };
  try {
    safeFile(filename);
    db = database(filename);
    // OpenCode не ждёт занятого писателя в основном потоке.
    db.exec(`PRAGMA busy_timeout = ${client === 'opencode' ? 0 : LIMITS.busyMs}; PRAGMA wal_autocheckpoint = 128; PRAGMA max_page_count = ${LIMITS.maxPages}`);
    if (db.prepare('PRAGMA user_version').get().user_version !== 1) throw new Error('SCHEMA_VERSION');
  } catch { db?.close(); markGap(); return { record() {}, close() {}, enabled: false }; }
  function record(event) {
    let transaction = false;
    try {
      // Управляющий флаг перечитывается: disable действует и на живой plugin.
      if (settings(stateDir).enabled !== true) return;
      const value = normalize(event, config, client, directory);
      const payload = JSON.stringify(value);
      if (Buffer.byteLength(payload) > LIMITS.eventBytes) throw new Error('EVENT_SIZE');
      const key = event.sourceID != null || (event.callID != null && event.sessionID != null)
        ? hash(`${client}|${value.session_id}|${value.call_id}|${value.source_id}|${event.type}|${value.skill || ''}|${JSON.stringify(value.skills || [])}`)
        : crypto.randomUUID();
      db.exec('BEGIN IMMEDIATE'); transaction = true;
      const bytes = [filename, `${filename}-wal`].reduce((sum, file) => sum + (fs.existsSync(file) ? fs.statSync(file).size : 0), 0);
      if (bytes + 65536 > LIMITS.maxBytes) throw new Error('STORAGE_LIMIT');
      const now = new Date().toISOString();
      if (value.session_id) db.prepare('INSERT OR IGNORE INTO sessions VALUES (?, ?, ?)').run(value.session_id, client, now);
      const inserted = db.prepare('INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?, ?)').run(key, now, event.type, value.session_id, client, payload);
      db.prepare('INSERT INTO collector_health VALUES (?, ?) ON CONFLICT(client) DO UPDATE SET last_written = excluded.last_written').run(client, now);
      db.exec('COMMIT'); transaction = false;
      return Number(inserted.changes) === 1 ? 'INSERTED' : 'DUPLICATE';
    } catch {
      if (transaction) try { db.exec('ROLLBACK'); } catch {}
      if (!gap) markGap();
      return 'FAILED';
    }
  }
  return { enabled: true, record, close() { try { db.close(); } catch {} } };
}

function observeCodex(collector, event) {
  const type = { PreToolUse: 'tool.started', PostToolUse: 'tool.finished', SessionStart: 'session.started',
    SessionEnd: 'session.ended', PostCompact: 'session.compacted', UserPromptSubmit: 'user.message' }[event?.hook_event_name];
  if (type) collector.record({ type, sessionID: event.session_id, callID: event.tool_use_id,
    tool: event.tool_name, sourceID: event.turn_id,
    status: event.hook_event_name === 'PostToolUse' ? 'unknown' : undefined });
}

module.exports = { LIMITS, DEFAULT_STATE, database, setup, settings, maintain, normalize, createCollector, observeCodex };
