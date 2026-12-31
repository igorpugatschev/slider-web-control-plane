import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, execFile, spawnSync } from 'node:child_process';
import { promisify } from 'node:util';
import { performance } from 'node:perf_hooks';
import telemetry from '../lib/agent-telemetry.cjs';
import { reconcileSession } from '../lib/agent-telemetry-history.mjs';

test('сверка истории восстанавливает только выполненные вызовы и не переписывает live-факты', async (context) => {
  const f = fixture(context); f.enable();
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  context.after(() => collector.close());
  collector.record({ type: 'tool.finished', sessionID: 'ses_probe', callID: 'live', tool: 'shell', status: 'completed' });
  const tool = id => ({ type: 'tool', id, name: 'shell', executed: true,
    time: { ran: Date.now() - 100, completed: Date.now() - 50 },
    state: { status: 'error', input: { command: 'canary-secret' }, error: 'canary-secret' } });
  const page = { data: [{ type: 'assistant', content: [tool('live'), tool('missing'),
    { ...tool('not-executed'), executed: false }, { type: 'text', text: 'canary-secret' }] }], cursor: { next: null } };
  const first = await reconcileSession({ sessionID: 'ses_probe', collector, requestPage: async () => page });
  assert.equal(first.inserted, 3); assert.equal(first.duplicates, 1); assert.equal(first.skipped, 1);
  const second = await reconcileSession({ sessionID: 'ses_probe', collector, requestPage: async () => page });
  assert.equal(second.inserted, 0); assert.equal(second.duplicates, 4);
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events').all().map(row => JSON.parse(row.payload));
  assert.equal(rows.filter(row => row.source_kind === 'history' && row.observation_level === 'recovered').length, 3);
  assert.equal(rows.filter(row => row.source_kind === 'plugin' && row.status === 'completed').length, 1);
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret|not-executed/);
});

test('сверка ограничивает страницы и отвергает повтор курсора', async () => {
  const collector = { enabled: true, record() { throw new Error('Не должно быть событий'); } };
  let calls = 0;
  const limited = await reconcileSession({ sessionID: 'ses_probe', collector, requestPage: async () =>
    ({ data: [], cursor: { next: String(++calls) } }) });
  assert.equal(calls, 3); assert.equal(limited.status, 'PAGE_LIMIT');
  await assert.rejects(reconcileSession({ sessionID: 'ses_probe', collector, requestPage: async () =>
    ({ data: [], cursor: { next: 'same' } }) }), /HISTORY_CURSOR/);
});

function fixture(context) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'slider-telemetry-test-'));
  context.after(() => fs.rmSync(home, { recursive: true }));
  const stateDir = path.join(home, '.local/state/slider-agent-telemetry');
  telemetry.setup(stateDir);
  const config = path.join(stateDir, 'config.json');
  const enable = () => {
    const value = JSON.parse(fs.readFileSync(config)); value.enabled = true;
    fs.writeFileSync(config, JSON.stringify(value));
  };
  return { home, stateDir, enable, filename: path.join(stateDir, 'events.sqlite3') };
}

test('сбор по умолчанию выключен; включённый журнал хранит только allowlist и дедуплицирует вызовы', (context) => {
  const f = fixture(context);
  let collector = telemetry.createCollector({ client: 'codex', stateDir: f.stateDir });
  assert.equal(collector.enabled, false);
  f.enable();
  collector = telemetry.createCollector({ client: 'codex', stateDir: f.stateDir, directory: '/private/project' });
  const event = { type: 'tool.finished', sessionID: 'private-session', callID: 'call', tool: 'shell',
    status: 'unknown', prompt: 'canary-secret', command: 'canary-secret', output: 'canary-secret' };
  collector.record({ ...event, durationMs: 1 });
  collector.record({ ...event, durationMs: 2 });
  collector.record({ ...event, sessionID: 'second-session' });
  collector.close();
  const otherClient = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  otherClient.record(event); otherClient.close();
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT * FROM events').all();
  assert.equal(rows.length, 3);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM sessions').get().n, 3);
  assert.notEqual(rows[0].session_id, rows[1].session_id);
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret|private-session|private\/project/);
  assert.equal(fs.statSync(f.filename).mode & 0o077, 0);
});

test('занятая БД не ломает вызывающий код, отмечает неизвестную полноту и восстанавливает запись', (context) => {
  const f = fixture(context); f.enable();
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  context.after(() => collector.close());
  const blocker = telemetry.database(f.filename); context.after(() => blocker.close());
  blocker.exec('BEGIN IMMEDIATE');
  assert.doesNotThrow(() => collector.record({ type: 'tool.started', sessionID: 'a' }));
  assert.equal(JSON.parse(fs.readFileSync(path.join(f.stateDir, 'opencode-incomplete.json'))).incomplete, true);
  blocker.exec('ROLLBACK');
  collector.record({ type: 'tool.finished', sessionID: 'a' });
  assert.equal(blocker.prepare('SELECT COUNT(*) AS n FROM events').get().n, 1);
});

test('Node и Bun пишут один формат; hook молчит и не копирует payload', (context) => {
  const f = fixture(context); f.enable();
  const env = { ...process.env, HOME: f.home };
  const input = JSON.stringify({ hook_event_name: 'PostToolUse', session_id: 's', tool_use_id: 'c', tool_name: 'shell',
    tool_response: { secret: 'canary-secret' }, tool_input: { command: 'canary-secret' } });
  for (const runtime of ['node', 'bun']) {
    const hook = spawnSync(runtime, ['scripts/agent-telemetry-hook.cjs'], { env, input, encoding: 'utf8' });
    assert.equal(hook.status, 0);
    assert.equal(hook.stdout, '');
    assert.equal(hook.stderr, '');
  }
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT * FROM events').all();
  assert.equal(rows.length, 1);
  assert.equal(JSON.parse(rows[0].payload).status, 'unknown');
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret/);
});

test('адаптер V2 связывает параллельные вызовы, сохраняет ошибки без мутации и освобождает регистрации', (context) => {
  const f = fixture(context); f.enable();
  const script = `
    import assert from 'node:assert/strict';
    import plugin from './.opencode/plugins/agent-telemetry.js';
    const hooks = new Map(); let disposed = 0;
    const hook = async (name, fn) => { hooks.set(name, fn); return {dispose: async()=>{disposed++}}; };
    const cleanup = await plugin.setup({location:{directory:process.cwd()},session:{hook},tool:{hook}});
    const events = [
      {sessionID:'s',id:'same-id',tool:'shell',status:'error',input:{command:'canary-secret'},error:{message:'canary-secret'}},
      {sessionID:'other',id:'same-id',tool:'shell',status:'completed',input:{command:'canary-secret'},result:{content:'canary-secret'}}
    ];
    const before = JSON.stringify(events);
    for (const event of events) await hooks.get('execute.before')(event);
    for (const event of events.toReversed()) await hooks.get('execute.after')(event);
    await hooks.get('execute.after')(events[0]); // Повтор доставки не создаёт второе завершение.
    await hooks.get('execute.after')({sessionID:'s',id:'orphan',tool:'shell',status:'error'});
    assert.equal(JSON.stringify(events), before);
    await cleanup(); assert.equal(disposed,3);
  `;
  execFileSync('bun', ['--eval', script], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT * FROM events').all();
  assert.equal(rows.length, 6);
  assert.equal(rows.filter(row => row.event_type === 'collector.attached').length, 1);
  const payloads = rows.map(row => JSON.parse(row.payload));
  assert.ok(payloads.every(row => row.collector_version === 2));
  const paired = payloads.filter(row => row.event_type === 'tool.finished' && row.duration_ms !== undefined);
  assert.equal(paired.length, 2);
  assert.deepEqual(paired.map(row => row.status).sort(), ['completed', 'error']);
  for (const row of paired) {
    assert.equal(row.duration_source, 'observer_hook_interval');
    assert.ok(row.duration_ms >= 0);
    assert.ok(payloads.some(start => start.event_type === 'tool.started' && start.call_id === row.call_id && start.session_id === row.session_id));
  }
  assert.equal(payloads.filter(row => row.event_type === 'tool.finished' && row.duration_ms === undefined).length, 1);
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret/);
});

test('ограничитель объёма не принимает новое событие, prune удаляет только устаревшие записи', (context) => {
  const f = fixture(context); f.enable();
  const db = telemetry.database(f.filename); context.after(() => db.close());
  db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)').run('old', '2000-01-01T00:00:00Z', 'tool.started', null, 'codex', '{}');
  const command = ['scripts/agent-telemetry.mjs', 'prune', '--state-dir', f.stateDir];
  const plan = JSON.parse(execFileSync('node', command, { encoding: 'utf8' }));
  assert.equal(plan.eligible_events, 1);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 1);
  execFileSync('node', [...command, '--apply']);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 0);
  // Sparse-файл — проверка реального дискового guard без создания 512 МиБ данных.
  fs.truncateSync(f.filename, telemetry.LIMITS.maxBytes);
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  collector.record({ type: 'tool.started' }); collector.close();
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 0);
});

test('лимиты согласованы: 31 день retention, бюджет 512 МиБ равен page-лимиту', () => {
  assert.equal(telemetry.LIMITS.retentionDays, 31);
  assert.equal(telemetry.LIMITS.maxPages, 131072);
  assert.equal(telemetry.LIMITS.maxBytes, telemetry.LIMITS.maxPages * 4096);
});

test('maintain вытесняет самые старые события при давлении страниц и не трогает свежие', (context) => {
  const f = fixture(context); f.enable();
  const db = telemetry.database(f.filename); context.after(() => db.close());
  const insert = db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)');
  // «Толстые» события (~страница каждое) и возраст в минутах: всё моложе 31 дня,
  // срабатывает только вытеснение по давлению, а не возрастная очистка.
  const fat = JSON.stringify({ note: 'x'.repeat(4000) });
  db.exec('BEGIN');
  for (let n = 0; n < 1100; n++) insert.run(`old-${n}`, new Date(Date.now() - (n + 1) * 60000).toISOString(), 'tool.started', null, 'codex', fat);
  for (let n = 0; n < 10; n++) insert.run(`new-${n}`, new Date().toISOString(), 'tool.started', null, 'codex', fat);
  db.exec('COMMIT');
  const usedPages = () => {
    const { page_count } = db.prepare('PRAGMA page_count').get();
    return page_count - db.prepare('PRAGMA freelist_count').get().freelist_count;
  };
  // Порог 90% от текущего объёма уже пройден; цель — опуститься до 80%.
  const limits = { ...telemetry.LIMITS, maxPages: usedPages() };
  const result = telemetry.maintain(f.stateDir, limits);
  assert.equal(result.status, 'PASS');
  assert.equal(result.deleted_events, 0);
  assert.ok(result.evicted_events >= 1);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM events WHERE event_id LIKE 'new-%'").get().n, 10);
  // Вытеснение идёт от самых старых: old-1099 (1100 минут назад) удалён, относительно свежие остались.
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM events WHERE event_id = 'old-1099'").get().n, 0);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM events WHERE event_id = 'old-0'").get().n, 1);
  assert.ok(usedPages() <= Math.floor(limits.maxPages * 0.8) || result.evicted_events >= 1100);
});

test('CLI переключает запись живого коллектора, обслуживание ограничено и не трогает свежие события', (context) => {
  const f = fixture(context);
  const command = operation => JSON.parse(execFileSync('node', ['scripts/agent-telemetry.mjs', operation, '--state-dir', f.stateDir], { encoding: 'utf8' }));
  assert.equal(command('enable').enabled, true);
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  context.after(() => collector.close());
  collector.record({ type: 'tool.started', sessionID: 's', callID: 'fresh' });
  assert.equal(command('disable').enabled, false);
  collector.record({ type: 'tool.started', sessionID: 's', callID: 'disabled' });
  assert.equal(command('enable').enabled, true);
  const db = telemetry.database(f.filename); context.after(() => db.close());
  const insert = db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)');
  db.exec('BEGIN');
  for (let n = 0; n < 1001; n++) insert.run(`old-${n}`, '2000-01-01T00:00:00Z', 'tool.started', null, 'codex', '{}');
  db.exec('COMMIT');
  const blocker = telemetry.database(f.filename); blocker.exec('BEGIN IMMEDIATE');
  assert.equal(telemetry.maintain(f.stateDir).status, 'DEFERRED');
  blocker.exec('ROLLBACK'); blocker.close();
  // Возрастная очистка пакетами до 20000 за запуск: все 1001 устаревших удаляются сразу.
  assert.equal(command('maintain').deleted_events, 1001);
  assert.equal(command('maintain').status, 'ALREADY_RAN');
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 1);
  assert.equal(command('check').retention.eligible_events, 0);
});

test('недельный report исключает старые события и не подменяет неизвестные интервалы нулём', (context) => {
  const f = fixture(context); f.enable();
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  collector.record({ type: 'tool.finished', sessionID: 's', callID: 'measured', tool: 'shell', status: 'completed',
    durationMs: 40, durationSource: 'observer_hook_interval' });
  collector.record({ type: 'tool.finished', sessionID: 's', callID: 'unknown', tool: 'shell', status: 'completed' });
  collector.record({ type: 'tool.finished', sessionID: 's', callID: 'recovered-old', tool: 'shell', status: 'completed',
    sourceKind: 'history', occurredAt: Date.now() - 10 * 86400000 });
  collector.close();
  const db = telemetry.database(f.filename); context.after(() => db.close());
  db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)').run('outside-week',
    new Date(Date.now() - 10 * 86400000).toISOString(), 'tool.finished', null, 'opencode',
    JSON.stringify({ tool: 'shell', status: 'completed', duration_ms: 900 }));
  const report = JSON.parse(execFileSync('node', ['scripts/agent-telemetry.mjs', 'report', '--state-dir', f.stateDir], { encoding: 'utf8' }));
  assert.equal(report.period_days, 7);
  assert.equal(report.completeness, 'NOT_VERIFIED');
  assert.equal(report.tools.length, 1);
  assert.equal(report.tools[0].count, 2);
  assert.equal(report.tools[0].measured_intervals, 1);
  assert.equal(report.tools[0].mean_observer_interval_ms, 40);
  const status = JSON.parse(execFileSync('node', ['scripts/agent-telemetry.mjs', 'status', '--state-dir', f.stateDir], { encoding: 'utf8' }));
  assert.equal(status.events[0].count, 4);
});

test('измерение локальных записей: p95 публикуется, а не подменяется оценкой эффективности', (context) => {
  const f = fixture(context); f.enable();
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  const times = [];
  for (let n = 0; n < 200; n++) {
    const start = performance.now(); collector.record({ type: 'tool.finished', sessionID: 's', callID: String(n) });
    times.push(performance.now() - start);
  }
  collector.close(); times.sort((a, b) => a - b);
  const p95 = times[Math.floor(times.length * .95)];
  context.diagnostic(`SQLite write p95=${p95.toFixed(3)}ms; цель OpenCode <5ms, не live-smoke`);
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 200);
});

test('независимые процессы разделяют WAL; потеря при конкуренции не маскируется отсутствием событий', async (context) => {
  const f = fixture(context); f.enable();
  const run = promisify(execFile);
  const script = `
    const telemetry = require('./scripts/lib/agent-telemetry.cjs');
    const collector = telemetry.createCollector({client:'codex',stateDir:process.argv[1]});
    for(let n=0;n<25;n++) collector.record({type:'tool.finished',sessionID:process.argv[2],callID:String(n)});
    collector.close();
  `;
  await Promise.all(Array.from({ length: 4 }, (_, n) => run('node', ['-e', script, f.stateDir, String(n)])));
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const count = db.prepare('SELECT COUNT(*) AS n FROM events').get().n;
  assert.ok(count > 0 && count <= 100);
  if (count < 100) assert.equal(JSON.parse(fs.readFileSync(path.join(f.stateDir, 'codex-incomplete.json'))).incomplete, true);
  assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check, 'ok');
  context.diagnostic(`Параллельные процессы: доставлено ${count}/100; live hooks не проверяются`);
});
