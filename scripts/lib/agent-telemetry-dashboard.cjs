// Read-only представление. Никаких payload целиком, SQL от клиента и выводов о качестве.
const fs = require('node:fs');
const path = require('node:path');
const core = require('./agent-telemetry.cjs');
const reading = require('./agent-telemetry-reading.cjs');
const qaFlow = require('./agent-telemetry-qa-flow.cjs');
const MAX_EVENTS = 100000;
const FIELDS = ['call_id', 'message_id', 'tool', 'status', 'duration_ms', 'model_id',
  'error_category', 'skill', 'attempt', 'action_category', 'observed_effect', 'reply',
  'pair_state', 'usage_kind', 'cost_source', 'compaction_reason', 'reason', 'phase'];
const TOKEN_FIELDS = ['input', 'output', 'reasoning', 'cache_read', 'cache_write'];

function safeEvent(row) {
  const p = JSON.parse(row.payload);
  const event = { event_id: row.event_id, observed_at: row.observed_at,
    event_type: row.event_type, client: row.client, session_id: row.session_id,
    time: Number.isFinite(Date.parse(p.occurred_at)) ? p.occurred_at : row.observed_at };
  for (const key of FIELDS) {
    if (typeof p[key] === 'string') event[key] = p[key].slice(0, 160);
    if (typeof p[key] === 'number' && Number.isFinite(p[key]) && p[key] >= 0) event[key] = p[key];
  }
  if (p.binding_source === 'explicit_controller' && /^[1-9][0-9]{0,11}$/.test(p.task_id || '')) event.task_id = p.task_id;
  if (row.event_type === 'qa.receipt' && p.qa_receipt_source === 'explicit_controller') {
    event.qa_receipt_source = p.qa_receipt_source;
    if (/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(p.qa_run_id || '')) event.qa_run_id = p.qa_run_id;
    if (['PASS', 'FAIL', 'WAITING', 'BLOCKED', 'NOT_APPLICABLE'].includes(p.qa_status)) event.qa_status = p.qa_status;
    try { event.qa_flow = qaFlow.normalizeFlow(p.qa_flow); } catch { event.qa_flow = null; }
    event.qa_retries = Object.fromEntries(['technical', 'methodological'].filter(key => Number.isSafeInteger(p.qa_retries?.[key]) && p.qa_retries[key] >= 0).map(key => [key, p.qa_retries[key]]));
  }
  if (p.tokens) event.tokens = Object.fromEntries(TOKEN_FIELDS.map(k => [k,
    typeof p.tokens[k] === 'number' && Number.isFinite(p.tokens[k]) && p.tokens[k] >= 0 ? p.tokens[k] : null]));
  return event;
}

function summarize(events, now) {
  const tools = events.filter(e => e.event_type === 'tool.finished');
  const durations = tools.map(e => e.duration_ms).filter(Number.isFinite);
  const tokens = Object.fromEntries(TOKEN_FIELDS.map(k => [k, null]));
  // Только шаги model.finished; cumulative usage.snapshot не суммируется повторно.
  for (const e of events.filter(e => e.event_type === 'model.finished')) {
    for (const k of TOKEN_FIELDS) if (e.tokens?.[k] != null) tokens[k] = (tokens[k] ?? 0) + e.tokens[k];
  }
  const pairs = reading.pairSpans(events.map(e => ({ ...e,
    call_id: e.call_id ? `${e.client}:${e.session_id}:${e.call_id}` : null })));
  const first = events[0]?.time ?? null, last = events.at(-1)?.time ?? null;
  return { events: events.length, calls: tools.length, errors: tools.filter(e => e.status === 'error').length,
    model_errors: events.filter(e => e.event_type === 'model.failed').length,
    retries: events.filter(e => e.event_type === 'retry.scheduled').length,
    models: [...new Set(events.map(e => e.model_id).filter(Boolean))],
    tasks: [...new Set(events.map(e => e.task_id).filter(Boolean))], tokens,
    p50_ms: reading.percentile(durations, 50), p95_ms: reading.percentile(durations, 95),
    measured_intervals: durations.length, first, last,
    window_ms: first ? Date.parse(last) - Date.parse(first) : null,
    ended: events.at(-1)?.event_type === 'session.ended',
    recent: last ? now - Date.parse(last) < 15 * 60000 : false,
    unpaired_started: pairs.unpaired_started, unpaired_finished: pairs.unpaired_finished };
}

function enrichModels(events) {
  const models = new Map();
  const key = e => `${e.client}:${e.session_id}:${e.message_id}`;
  for (const e of events) if (e.event_type === 'model.started' && e.message_id && e.model_id) models.set(key(e), e.model_id);
  for (const e of events) if (e.event_type.startsWith('model.') && e.message_id && !e.model_id && models.has(key(e))) e.model_id = models.get(key(e));
  return events;
}

function withDatabase(stateDir, action) {
  const config = core.settings(stateDir);
  const filename = path.join(stateDir, 'events.sqlite3');
  const stat = fs.lstatSync(filename);
  if (!stat.isFile() || stat.isSymbolicLink() || (process.platform !== 'win32' && (stat.mode & 0o077))
    || (process.getuid && stat.uid !== process.getuid())) throw new Error('UNSAFE_STORAGE');
  const db = core.database(filename, true);
  try {
    db.exec('PRAGMA query_only = ON; PRAGMA busy_timeout = 20; BEGIN');
    if (db.prepare('PRAGMA user_version').get().user_version !== 1) throw new Error('SCHEMA_VERSION');
    return action(db, config);
  } finally { db.close(); }
}

function health(db, stateDir, config, now) {
  const size = suffix => {
    try { return fs.statSync(path.join(stateDir, 'events.sqlite3' + suffix)).size; }
    catch (error) { if (error.code === 'ENOENT') return 0; throw error; }
  };
  const span = db.prepare('SELECT MIN(observed_at) AS first, MAX(observed_at) AS last FROM events').get();
  const clients = db.prepare('SELECT * FROM collector_health').all();
  const incomplete = ['codex', 'opencode'].filter(c => fs.existsSync(path.join(stateDir, `${c}-incomplete.json`)));
  const storage = { database_bytes: size(''), wal_bytes: size('-wal'), limit_bytes: core.LIMITS.maxBytes };
  const alerts = reading.evaluateAlerts({ now: new Date(now).toISOString(), health: clients,
    limits: core.LIMITS, storage, incomplete_clients: incomplete,
    data_span_days: span.first ? Math.max(1, (Date.parse(span.last) - Date.parse(span.first)) / 86400000) : 0 });
  return { observed_at: new Date(now).toISOString(), enabled: config.enabled, clients, storage, span, incomplete_clients: incomplete,
    completeness: 'NOT_VERIFIED', alerts,
    gaps: ['Полнота истории не подтверждена; вложенные вызовы могут быть ненаблюдаемы.',
      'Исторические маркеры потерь не определяют точное число и затронутые сессии.',
      'Интервалы наблюдения не равны времени исполнения; тишина не доказывает зависание.'] };
}

function history(stateDir, params, now = Date.now()) {
  const days = Number(params.get('days') || 7);
  const client = params.get('client') || '';
  const model = params.get('model') || '';
  const mode = params.get('mode') || 'history';
  if (![1, 7, 21, 31].includes(days) || !['', 'opencode', 'codex'].includes(client)
    || !['history', 'now'].includes(mode) || (model && !/^[a-f0-9]{64}$/.test(model))) throw new Error('BAD_QUERY');
  return withDatabase(stateDir, (db, config) => {
    const cutoff = new Date(now - days * 86400000).toISOString();
    const rows = db.prepare(`SELECT * FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ?
      AND COALESCE(json_extract(payload, '$.occurred_at'), observed_at) <= ?
      AND (? = '' OR client = ?) ORDER BY observed_at DESC, event_id DESC LIMIT ?`)
      .all(cutoff, new Date(now).toISOString(), client, client, MAX_EVENTS + 1);
    const truncated = rows.length > MAX_EVENTS;
    const events = enrichModels(rows.slice(0, MAX_EVENTS).map(safeEvent).sort((a,b) => a.time.localeCompare(b.time) || a.observed_at.localeCompare(b.observed_at)));
    const grouped = new Map();
    for (const e of events) {
      if (!e.session_id) continue;
      const key = `${e.client}:${e.session_id}`;
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(e);
    }
    const models = [...new Set(events.map(e => e.model_id).filter(Boolean))].sort();
    const sessions = [...grouped.values()].map(es => ({ client: es[0].client, session_id: es[0].session_id,
      ...summarize(es, now) })).filter(s => (!model || s.models.includes(model)) && (mode !== 'now' || s.recent));
    const keys = new Set(sessions.map(s => `${s.client}:${s.session_id}`));
    const selected = events.filter(e => keys.has(`${e.client}:${e.session_id}`));
    const daily = new Map();
    for (const e of selected) {
      const day = e.time.slice(0,10);
      if (!daily.has(day)) daily.set(day, []);
      daily.get(day).push(e);
    }
    return { generated_at: new Date(now).toISOString(), cutoff, truncated, event_limit: MAX_EVENTS, models,
      qa_flow: qaFlow.summarizeFlow(selected, { truncated }),
      health: health(db, stateDir, config, now), totals: summarize(selected, now),
      sessions: sessions.sort((a,b) => b.last.localeCompare(a.last)),
      daily: [...daily].map(([day, es]) => ({ day, ...summarize(es, now),
        by_model: [...new Set(es.filter(e => e.event_type === 'model.finished').map(e => e.model_id || 'unknown'))]
          .map(model_id => ({ model_id, tokens: summarize(es.filter(e => e.event_type === 'model.finished' && (e.model_id || 'unknown') === model_id), now).tokens })) })),
      unscoped_events: events.filter(e => !e.session_id).length,
      scope: 'События периода; фильтр модели выбирает сессии целиком в пределах периода.' };
  });
}

function trace(stateDir, session, client, now = Date.now()) {
  if (!/^[a-f0-9]{64}$/.test(session) || !['opencode', 'codex'].includes(client)) throw new Error('BAD_QUERY');
  return withDatabase(stateDir, (db, config) => {
    const rows = db.prepare('SELECT * FROM events WHERE session_id = ? AND client = ? ORDER BY observed_at, event_id LIMIT ?')
      .all(session, client, MAX_EVENTS + 1);
    if (!rows.length) throw new Error('SESSION_NOT_FOUND');
    const events = enrichModels(rows.slice(0, MAX_EVENTS).map(safeEvent).sort((a,b) => a.time.localeCompare(b.time) || a.observed_at.localeCompare(b.observed_at)));
    return { session_id: session, client, ...summarize(events, now), events,
      qa_flow: qaFlow.summarizeFlow(events, { truncated: rows.length > MAX_EVENTS }),
      health: health(db, stateDir, config, now),
      spans: reading.pairSpans(events).spans, truncated: rows.length > MAX_EVENTS,
      tools: reading.bottlenecks(events.filter(e => e.event_type === 'tool.finished')).slowest,
      quality: 'Недостаточно данных: сборщик не регистрирует подтверждения проверок и приёмки.' };
  });
}

module.exports = { history, trace };
