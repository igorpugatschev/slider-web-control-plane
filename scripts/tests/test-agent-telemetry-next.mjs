import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync, spawnSync } from 'node:child_process';
import telemetry from '../lib/agent-telemetry.cjs';
import next from '../lib/agent-telemetry-next.cjs';
import { analyze } from '../lib/agent-telemetry-analysis.mjs';
import { recordCheckpoint } from '../lib/agent-telemetry-checkpoint.mjs';
import { buildReport } from '../agent-telemetry-viewer.mjs';
import { sourceMetrics } from '../lib/rag-phase-metrics.mjs';

test('пилот считает вызов один раз, отличает диапазон, версию и непрозрачный канал', () => {
  const row = (type, call_id, fields) => ({ type, payload: { call_id, ...fields } });
  const read = (id, offset, context_version) => row('context.read', id,
    { source_id: 'private', offset, context_version });
  const rows = [read('a', 1, 'v1'), row('tool.finished', 'a', { tool: 'read', duration_ms: 12 }),
    read('b', 1, 'v1'), read('c', 2, 'v1'), read('d', 1, 'v2'), read('e', 1),
    row('tool.finished', 'f', { tool: 'shell' }),
    row('context.retrieval', 'g', { duration_ms: 7, status: 'error' })];
  assert.deepEqual(sourceMetrics(rows), { source_reads: 6, repeat_reads: 1, source_ms: 19,
    opaque_calls: 1, source_errors: 1, unversioned_reads: 1, untimed_reads: 4 });
});

function fixture(t) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'slider-telemetry-next-'));
  t.after(() => fs.rmSync(home, { recursive: true }));
  const stateDir = path.join(home, '.local/state/slider-agent-telemetry');
  telemetry.setup(stateDir);
  const config = path.join(stateDir, 'config.json');
  fs.writeFileSync(config, JSON.stringify({ ...telemetry.settings(stateDir), enabled: true }));
  return { home, stateDir, filename: path.join(stateDir, 'events.sqlite3') };
}

test('выход берёт свой завершённый checkpoint, не выдаёт готовность за PASS и сохраняет ручной итог', t => {
  const { stateDir } = fixture(t);
  const collector = next.createCollector({ stateDir });
  t.after(() => collector.close());
  const stage = { phase: 'testing', id: 'context', status: 'COMPLETED',
    checkpoint: { task_id: '42', product_verdict: 'FUNCTIONAL_PASS', telemetry_run: 'other', confirmed_defects: [] } };
  const write = () => recordCheckpoint(collector, { task: '42', phase: stage.phase, run: 'goal', state: stateDir,
    read: action => action === 'list_stages' ? { items: [stage] } : stage });
  assert.equal(write(), 'NO_COMPLETED_CHECKPOINT');
  stage.checkpoint.telemetry_run = 'goal';
  stage.status = 'INTERRUPTED';
  assert.equal(write(), 'NO_COMPLETED_CHECKPOINT');
  stage.status = 'COMPLETED';
  assert.equal(write(), 'INSERTED');
  stage.checkpoint.telemetry_run = 'ready';
  stage.checkpoint.product_verdict = 'READY_FOR_MERGE';
  assert.equal(recordCheckpoint(collector, { task: '42', phase: 'testing', run: 'ready', state: stateDir,
    read: action => action === 'list_stages' ? { items: [stage] } : stage }), 'INSERTED');
  stage.phase = 'stage-regression';
  stage.checkpoint.telemetry_run = 'goal';
  stage.checkpoint.stage_regression = { status: 'PASS' };
  stage.checkpoint.qa_flow = { started_at: 1000, finished_at: 1091000, full_run: true,
    timing: { preparation_ms: 60000, selection_ms: 60000, execution_ms: 540000,
      retry_ms: 0, wait_user_ms: 370000, analysis_ms: 30000, report_ms: 30000 } };
  assert.equal(write(), 'INSERTED');
  assert.equal(write(), 'ALREADY_RECORDED');
  const { metrics, goals } = buildReport(stateDir).report;
  const run = goals.qa_flow.runs.find(r => r.phase === 'stage-regression');
  assert.deepEqual(run.stage_target, { status: 'OVER_TARGET', exceeded: ['elapsed_ms'], missing: [] });
  assert.equal(run.unaccounted_ms, 0);
  assert.deepEqual(metrics.phase_statuses, { testing: { FUNCTIONAL_PASS: 1, READY_FOR_MERGE: 1 }, 'stage-regression': { PASS: 1 } });
  assert.equal(metrics.classes.verdict.coverage.candidates, 0);
});

test('отчёт сохраняет начало большого окна и последнее событие', t => {
  const { stateDir, filename } = fixture(t);
  const db = telemetry.database(filename);
  const now = new Date().toISOString();
  try {
    db.prepare(`WITH RECURSIVE seq(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM seq WHERE n<20001)
      INSERT INTO events SELECT n, ?, 'session.started', NULL, 'opencode', '{"event_type":"session.started"}' FROM seq`).run(now);
  } finally { db.close(); }
  const view = buildReport(stateDir);
  assert.equal(view.report.event_count, 20001);
  assert.equal(view.health.observed_last_event, now);
});

test('привязка задачи явная, действует только вперёд и не придумывает фазу или переписывает историю', t => {
  const f = fixture(t), collector = next.createCollector({ stateDir: f.stateDir });
  t.after(() => collector.close());
  assert.equal(collector.record({ type: 'tool.started', sessionID: 'ses_fixture', callID: 'before', tool: 'read' }), 'INSERTED');
  const bind = ['scripts/agent-telemetry-bind.mjs', '--state-dir', f.stateDir, '--session', 'ses_fixture', '--task', '24284', '--evidence-ref', 'canary-source-reference'];
  const result = execFileSync(process.execPath, bind, { encoding: 'utf8' });
  assert.doesNotMatch(result, /canary-source-reference|ses_fixture/);
  assert.equal(collector.record({ type: 'tool.started', sessionID: 'ses_fixture', callID: 'after', tool: 'read' }), 'INSERTED');
  assert.equal(collector.record({ type: 'model.started', sessionID: 'ses_fixture', sourceID: 'old', occurredAt: Date.now() - 86400000 }), 'INSERTED');
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  assert.deepEqual(rows.map(r => r.task_id), [null, '24284', null]);
  assert.equal(rows[1].phase, null);
  assert.equal(rows[1].binding_source, 'explicit_controller');
  assert.equal(analyze(rows).capabilities.task_phase_binding, 'OBSERVED_PARTIAL');
  assert.equal(spawnSync(process.execPath, bind, { encoding: 'utf8' }).status, 1);
  const other = [...bind]; other[other.indexOf('ses_fixture')] = 'ses_other';
  execFileSync(process.execPath, [...other, '--phase', 'testing'], { encoding: 'utf8' });
  assert.equal(collector.record({ type: 'tool.started', sessionID: 'ses_other', callID: 'explicit', tool: 'read' }), 'INSERTED');
  const explicit = JSON.parse(db.prepare('SELECT payload FROM events ORDER BY rowid DESC LIMIT 1').get().payload);
  assert.equal(explicit.phase, 'testing');
  const lock = path.join(f.stateDir, 'binding.lock'); fs.writeFileSync(lock, 'other owner');
  assert.equal(spawnSync(process.execPath, bind, { encoding: 'utf8' }).status, 1);
  assert.equal(fs.readFileSync(lock, 'utf8'), 'other owner');
});

test('завершение сохраняет имя начала при изменении имени SDK и изолирует одинаковые ID сессий', t => {
  const f = fixture(t);
  execFileSync('bun', ['--eval', `
    import assert from 'node:assert/strict';
    import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
    const hooks = new Map();
    const hook = async (name, fn) => { hooks.set(name, fn); return {dispose: async()=>{}}; };
    const cleanup = await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook}});
    const events = [{sessionID:'a',id:'same',tool:'execute'}, {sessionID:'b',id:'same',tool:'shell'}];
    for (const event of events) await hooks.get('execute.before')(event);
    const end = {sessionID:'a',id:'same',tool:'unknown-sdk-name',status:'error',error:{message:'canary-secret'}};
    const original = JSON.stringify(end);
    await hooks.get('execute.after')(end);
    assert.equal(JSON.stringify(end), original);
    await hooks.get('execute.after')({...events[1],status:'completed'});
    await cleanup();
  `], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const ends = db.prepare("SELECT payload FROM events WHERE event_type='tool.finished' ORDER BY observed_at").all().map(r => JSON.parse(r.payload));
  assert.deepEqual(ends.map(e => e.tool), ['execute', 'shell']);
  assert.equal(ends[0].tool_name_conflict, true);
  assert.equal(ends[0].client_version, '2.2.5');
  assert.doesNotMatch(JSON.stringify(ends), /canary-secret|unknown-sdk-name/);
});

test('поздняя привязка показывает пробел после последнего запроса без присвоения чтений этапу', t => {
  const f = fixture(t);
  const collector = next.createCollector({ stateDir: f.stateDir, maintainStorage: false });
  t.after(() => collector.close());
  const sessionID = 'ses_fixture';
  const finish = callID => collector.record({ type: 'tool.finished', sessionID, callID,
    tool: 'read', status: 'completed' });
  finish('old');
  collector.record({ type: 'user.message', sessionID, sourceID: 'prompt' });
  finish('early');
  const args = ['scripts/agent-telemetry-bind.mjs', '--state-dir', f.stateDir, '--session', sessionID,
    '--task', '24284', '--phase', 'testing', '--qa-run-id', 'run'];
  execFileSync(process.execPath, [...args, '--enter-phase', '--evidence-ref', 'launch']);
  finish('inside');
  const metrics = JSON.parse(execFileSync(process.execPath, [...args, '--measure']));
  assert.equal(metrics.prebind_reads, 1);
  assert.equal(metrics.source_reads, 1);
});

test('границы QA-фазы связывают события с одним запуском и не захватывают следующий', t => {
  const f = fixture(t);
  const args = ['scripts/agent-telemetry-bind.mjs', '--state-dir', f.stateDir, '--session', 'ses_fixture',
    '--task', '24284', '--phase', 'testing'];
  const command = (action, run, extra = []) => {
    const result = spawnSync(process.execPath, [...args, action, '--qa-run-id', run, ...extra], { encoding: 'utf8' });
    return JSON.parse(result.stdout || result.stderr);
  };
  const collector = next.createCollector({ stateDir: f.stateDir, maintainStorage: false });
  t.after(() => collector.close());
  const observe = (callID, sessionID = 'ses_fixture') =>
    assert.equal(collector.record({ type: 'tool.started', sessionID, callID, tool: 'read' }), 'INSERTED');
  observe('before');
  assert.equal(command('--enter-phase', 'run-one', ['--evidence-ref', 'source']).status, 'PHASE_ENTERED');
  assert.equal(command('--enter-phase', 'run-one', ['--evidence-ref', 'source']).status, 'PHASE_ENTERED');
  observe('inside');
  observe('other', 'ses_other');
  assert.equal(command('--exit-phase', 'wrong-run').reason, 'BINDING_MISMATCH');
  assert.equal(command('--exit-phase', 'run-one').status, 'PHASE_EXITED');
  assert.equal(command('--enter-phase', 'run-one', ['--evidence-ref', 'source']).reason, 'PHASE_RUN_ALREADY_USED');
  observe('after');
  assert.equal(command('--enter-phase', 'run-two', ['--evidence-ref', 'source']).status, 'PHASE_ENTERED');
  assert.equal(command('--exit-phase', 'run-one').reason, 'BINDING_MISMATCH');
  assert.equal(command('--exit-phase', 'run-two').status, 'PHASE_EXITED');
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  assert.deepEqual(rows.map(r => [r.event_type, r.task_id, r.phase]), [
    ['tool.started', null, null],
    ['qa.phase.entered', '24284', 'testing'],
    ['tool.started', '24284', 'testing'],
    ['tool.started', null, null],
    ['qa.phase.exited', '24284', 'testing'],
    ['tool.started', null, null],
    ['qa.phase.entered', '24284', 'testing'],
    ['qa.phase.exited', '24284', 'testing'],
  ]);
  assert.match(rows[1].qa_run_hash, /^[a-f0-9]{64}$/);
  assert.equal(rows[1].qa_run_hash, rows[2].qa_run_hash);
  assert.equal(rows[1].qa_run_hash, rows[4].qa_run_hash);
  assert.equal(rows[5].qa_run_hash, undefined);
  assert.equal(rows[6].qa_run_hash, rows[7].qa_run_hash);
  assert.notEqual(rows[1].qa_run_hash, rows[6].qa_run_hash);
  const exited = rows.filter(row => row.event_type === 'qa.phase.exited');
  assert.equal(exited[0].qa_trajectory.events, 2);
  assert.equal(exited[0].qa_trajectory.source_reads, 0);
  assert.equal(exited[0].qa_trajectory.tool_started, 1);
  assert.equal(exited[0].qa_trajectory.tool_calls, 0);
  assert.equal(exited[0].qa_trajectory.semantics, 'observed_events_not_full_client_coverage');
  assert.equal(exited[1].qa_trajectory.events, 1);
});

test('два прогона и анализ между ними образуют одну фазу без исторических записей другой задачи', t => {
  const f = fixture(t), sessionID = 'ses_fixture';
  const bind = (...args) => execFileSync(process.execPath, ['scripts/agent-telemetry-bind.mjs',
    '--state-dir', f.stateDir, '--session', sessionID, '--task', '123', '--phase', 'testing', '--qa-run-id', 'current', ...args]);
  bind('--enter-phase', '--evidence-ref', 'launch');
  const collector = next.createCollector({ stateDir: f.stateDir, maintainStorage: false });
  t.after(() => collector.close());
  const record = event => assert.equal(collector.record({ sessionID, ...event }), 'INSERTED');
  for (const name of ['first', 'second']) {
    bind('--enter-phase', '--from-launcher', '--evidence-ref', name);
    record({ type: 'tool.finished', callID: name, tool: 'shell', status: 'ok' });
    if (name === 'first') record({ type: 'tool.finished', callID: 'review', tool: 'read', status: 'ok' });
  }
  record({ type: 'qa.receipt', receiptSource: 'explicit_controller',
    receipt: { task_id: '456', qa_run_id: 'past', phase: 'testing', status: 'FAIL' } });
  record({ type: 'qa.outcome', outcome: { task_id: '456', qa_run_id: 'past', target_kind: 'verdict',
    target_id: 'past', label: 'CONFIRMED', oracle_kind: 'manual_triage', oracle_ref: 'source' } });
  bind('--exit-phase');
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  assert.equal(rows.filter(r => r.event_type === 'qa.phase.entered').length, 1);
  assert.equal(rows.at(-1).qa_trajectory.events, 4);
  assert.equal(rows.at(-1).qa_trajectory.tool_calls, 3);
  const past = rows.filter(r => r.task_id === '456');
  assert.equal(past.length, 2);
  assert.equal(past[0].qa_run_hash, past[1].qa_run_hash);
  assert.notEqual(past[0].qa_run_hash, rows[0].qa_run_hash);
  assert.ok(past.every(r => !r.binding_evidence_ref));
  const report = analyze(rows);
  assert.equal(report.chains.sessions[0].task_id, '123');
  assert.equal(report.chains.sessions[0].qa_status, null);
  assert.equal(report.metrics.collection.incomplete, 2);
});

test('qa.outcome хранит метку oracle-а без сырых ссылок и отклоняет неполную метку', t => {
  const f = fixture(t);
  const base = ['scripts/agent-telemetry-outcome.mjs', '--state-dir', f.stateDir, '--session', 'ses_qa',
    '--task', '29062', '--qa-run-id', '29062-run-1', '--target-kind', 'finding', '--target-id', 'F-1',
    '--label', 'CONFIRMED', '--oracle-kind', 'stage_regression', '--oracle-ref', 'canary-oracle-reference'];
  const output = execFileSync(process.execPath, base, { encoding: 'utf8' });
  assert.deepEqual(JSON.parse(output), { status: 'RECORDED', duplicate: false, task_id: '29062', qa_run_id: '29062-run-1',
    target_kind: 'finding', target_id: 'F-1', label: 'CONFIRMED', oracle_kind: 'stage_regression', target_phase: 'testing' });
  assert.doesNotMatch(output, /canary-oracle-reference/);
  assert.equal(JSON.parse(execFileSync(process.execPath, base, { encoding: 'utf8' })).duplicate, true);
  const invalidLabel = [...base]; invalidLabel[invalidLabel.indexOf('CONFIRMED')] = 'MAYBE';
  assert.equal(spawnSync(process.execPath, invalidLabel, { encoding: 'utf8' }).status, 1);
  const missingRef = base.filter((item, index) => item !== '--oracle-ref' && base[index - 1] !== '--oracle-ref');
  assert.equal(spawnSync(process.execPath, missingRef, { encoding: 'utf8' }).status, 1);
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare("SELECT payload FROM events WHERE event_type='qa.outcome'").all().map(row => JSON.parse(row.payload));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].task_id, '29062');
  assert.equal(rows[0].qa_label, 'CONFIRMED');
  assert.equal(rows[0].qa_oracle_kind, 'stage_regression');
  assert.match(rows[0].qa_oracle_ref, /^[a-f0-9]{64}$/);
  assert.equal(rows[0].qa_target_phase, 'testing');
  assert.doesNotMatch(JSON.stringify(rows), /canary-oracle-reference/);
});

test('дубликат не передвигает последнее успешное добавление', t => {
  const f = fixture(t);
  const collector = next.createCollector({ stateDir: f.stateDir });
  t.after(() => collector.close());
  const event = { type: 'tool.started', sessionID: 's', callID: 'one', tool: 'shell' };
  assert.equal(collector.record(event), 'INSERTED');
  const db = telemetry.database(f.filename); t.after(() => db.close());
  const timestamp = '2020-01-01T00:00:00.000Z';
  db.prepare('UPDATE collector_health SET last_written=?').run(timestamp);
  assert.equal(collector.record(event), 'DUPLICATE');
  assert.equal(db.prepare('SELECT last_written FROM collector_health').get().last_written, timestamp);
});

test('здоровье отличает disabled, config error, busy и восстановление; v1 остаётся совместимым', t => {
  const f = fixture(t), config = path.join(f.stateDir, 'config.json');
  const settings = telemetry.settings(f.stateDir);
  fs.writeFileSync(config, JSON.stringify({ ...settings, enabled: false }));
  assert.equal(next.createCollector({ stateDir: f.stateDir }).health().status, 'DISABLED');
  fs.writeFileSync(config, '{}');
  assert.equal(next.createCollector({ stateDir: f.stateDir }).health().status, 'CONFIG_ERROR');
  fs.writeFileSync(config, JSON.stringify(settings));
  const collector = next.createCollector({ stateDir: f.stateDir }); t.after(() => collector.close());
  const db = telemetry.database(f.filename); t.after(() => db.close());
  db.exec('BEGIN IMMEDIATE');
  assert.equal(collector.record({ type: 'tool.started', sessionID: 'a', callID: 'busy' }), 'FAILED');
  assert.equal(collector.health().reason, 'SQLITE_BUSY');
  db.exec('ROLLBACK');
  assert.equal(collector.record({ type: 'tool.started', sessionID: 'a', callID: 'recovered' }), 'INSERTED');
  assert.equal(collector.health().status, 'RECOVERED_WITH_GAPS');
  const legacy = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  assert.equal(legacy.record({ type: 'tool.started', sessionID: 'old', callID: 'old' }), 'INSERTED'); legacy.close();
  assert.equal(db.prepare('PRAGMA user_version').get().user_version, 1);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM events').get().n, 2);
  assert.equal(JSON.parse(fs.readFileSync(path.join(f.stateDir, 'opencode-next-incomplete.json'))).reason, 'SQLITE_BUSY');
});

test('расширенные события сохраняют только разрешённые поля, а read-only отчёт исправляет исторические имена', t => {
  const f = fixture(t), collector = next.createCollector({ stateDir: f.stateDir });
  t.after(() => collector.close());
  const write = event => assert.equal(collector.record({ sessionID: 's', ...event }), 'INSERTED');
  write({ type: 'tool.started', callID: 'old', tool: 'execute' });
  write({ type: 'tool.finished', callID: 'old', tool: 'other', status: 'error', durationMs: 10, durationSource: 'observer_hook_interval' });
  write({ type: 'skill.loaded', callID: 'skill-a', skill: 'not-installed-canary-secret' });
  write({ type: 'skill.loaded', callID: 'skill-b' });
  for (const [sourceID, cost, count] of [['first', 1, 10], ['second', 2, 20]]) {
    write({ type: 'usage.snapshot', sourceID, cost, tokens: { input: count, output: count, reasoning: 3, cache: { read: 5 } },
      prompt: 'canary-secret', output: 'canary-secret', model: { id: 'canary-secret', providerID: 'canary-secret' } });
  }
  assert.equal(collector.record({ sessionID: 's', type: 'usage.snapshot', sourceID: 'second', cost: 2 }), 'DUPLICATE');
  write({ type: 'usage.auxiliary', sourceID: 'title', cost: 100, usageSource: 'title' });
  write({ type: 'permission.asked', sourceID: 'ask', requestID: 'request', action: 'shell', resources: ['canary-secret'], metadata: { secret: 'canary-secret' } });
  write({ type: 'permission.replied', sourceID: 'reply', requestID: 'request', reply: 'reject' });
  write({ type: 'context.read', callID: 'read-a', sourceID: 'canary-secret', offset: 1, limit: 4 });
  write({ type: 'retry.scheduled', sourceID: 'retry', attempt: 2, retryAt: Date.now(), errorCategory: next.errorCategory({ status: 429, message: 'canary-secret' }) });
  write({ type: 'router.emitted', sourceID: 'same-rendered-context', skills: ['graphify-first'] });
  write({ type: 'router.delivered', sourceID: 'same-rendered-context' });
  assert.equal(collector.record({ type: 'router.delivered', sessionID: 'other', sourceID: 'same-rendered-context' }), 'INSERTED');
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const before = db.prepare('SELECT * FROM events ORDER BY event_id').all();
  const report = JSON.parse(execFileSync('node', ['scripts/agent-telemetry-analyze.mjs', '--state-dir', f.stateDir, '--session', 's'], { encoding: 'utf8' }));
  assert.deepEqual(db.prepare('SELECT * FROM events ORDER BY event_id').all(), before);
  assert.equal(report.integrity.derived_names, 1);
  assert.equal(report.goals.latency.tools[0].tool, 'execute');
  assert.equal(report.integrity.unnamed_skills, 2);
  assert.equal(report.goals.cost.snapshots[0].reported_lifetime_cost_usd, 2);
  assert.equal(report.goals.cost.snapshots[0].window_cost_delta_usd, null);
  assert.equal(report.goals.cost.auxiliary_events_not_added, 1);
  assert.equal(report.goals.cost.token_total, null);
  assert.equal(report.goals.policy.confirmed_violations, null);
  assert.equal(report.capabilities.context_versions, 'UNAVAILABLE');
  assert.equal(report.recommendations.linked_by_source, 1);
  assert.equal(report.skills.find(s => s.skill === 'graphify-first').delivered, 1);
  const allSessions = JSON.parse(execFileSync('node', ['scripts/agent-telemetry-analyze.mjs', '--state-dir', f.stateDir], { encoding: 'utf8' }));
  assert.equal(allSessions.recommendations.unmatched_or_ambiguous, 1);
  const payloads = before.map(r => JSON.parse(r.payload));
  assert.equal(payloads.find(r => r.event_type === 'retry.scheduled').error_category, 'rate_limit');
  assert.deepEqual(new Set(payloads.filter(r => r.event_type === 'skill.loaded').map(r => r.skill_gap)), new Set(['not_in_registry', 'name_unavailable']));
  assert.doesNotMatch(JSON.stringify({ before, report }), /canary-secret/);
});

test('QA receipt явно связывает результат, candidate, coverage и skill effects без сырых evidence', t => {
  const f = fixture(t), collector = next.createCollector({ stateDir: f.stateDir, directory: process.cwd() });
  t.after(() => collector.close());
  const result = collector.record({ type: 'qa.receipt', sessionID: 'ses_qa', sourceID: 'qa:29062-run-1',
    receiptSource: 'explicit_controller', taskId: '29062', qaRunId: '29062-run-1', phase: 'testing', receipt: {
      task_id: '29062', qa_run_id: '29062-run-1', phase: 'testing', status: 'FAIL',
      candidate: { frontend_sha: 'a'.repeat(40), backend_sha: 'b'.repeat(40), build_id: 'build-1' },
      environment: { browser: 'chrome', browser_version: '157', os: 'macos', viewport: '1280x720', deployment: 'olddev' },
      coverage: { planned: 4, executed: 4, passed: 3, failed: 1, blocked: 0, not_tested: 0 },
      findings: { confirmed_bugs: 1, observations: 2, oracle_gaps: 0, tool_blockers: 0,
        items: [{ id: 'F-1', classification: 'product_bug', severity: 'major', evidence_ref: 'canary-evidence-ref' },
          { id: 'bad id!', classification: 'product_bug' }] },
      verdict: 'FAIL', models: ['canary-model', 'model-b'], harness_sha: 'd'.repeat(40),
      oracle_sources: ['requirements', 'figma', 'implementation_only'],
      developer_tests: { observed: true, used_for_test_design: true, counted_as_qa_coverage: false, counted_as_oracle: false, counted_as_verdict_evidence: false },
      interventions: { user_corrections: 1, oracle_corrections: 0 }, retries: { technical: 1, methodological: 0 },
      skill_effects: [{ skill: 'graphify-first', result: 'useful', decision_changed: true, trigger: 'source_discovery', prevented_issue: 'stale_source' }],
      evidence_refs: ['private/path/report.md'], started_at: Date.now() - 1000, finished_at: Date.now(),
      active_skill: 'slider-qa-loop', prompt_refs: ['QA-LAUNCH', 'slider-qa-task-full-cycle.md'],
      prompt: 'must not be stored', raw_evidence: 'must not be stored',
    } });
  assert.equal(result, 'INSERTED');
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events').all().map(row => JSON.parse(row.payload));
  const receipt = rows.find(row => row.event_type === 'qa.receipt');
  assert.equal(receipt.qa_run_id, '29062-run-1');
  assert.deepEqual(receipt.qa_coverage, { planned: 4, executed: 4, passed: 3, failed: 1, blocked: 0, not_tested: 0 });
  assert.equal(receipt.qa_developer_tests.counted_as_qa_coverage, false);
  assert.equal(receipt.qa_skill_effects[0].result, 'useful');
  assert.equal(receipt.qa_evidence_refs.length, 1);
  assert.equal(receipt.qa_active_skill, 'slider-qa-loop');
  assert.deepEqual(receipt.qa_prompt_refs, ['QA-LAUNCH', 'slider-qa-task-full-cycle.md']);
  assert.equal(receipt.qa_verdict, 'FAIL');
  assert.equal(receipt.qa_harness_sha, 'd'.repeat(40));
  assert.equal(receipt.qa_models.length, 2);
  assert.ok(receipt.qa_models.every(model => /^[a-f0-9]{64}$/.test(model)));
  assert.deepEqual(receipt.qa_finding_items.map(item => item.id), ['F-1']);
  assert.equal(receipt.qa_finding_items[0].classification, 'product_bug');
  assert.match(receipt.qa_finding_items[0].evidence_ref, /^[a-f0-9]{64}$/);
  assert.doesNotMatch(JSON.stringify(receipt), /must not be stored|private\/path|canary-model|canary-evidence-ref/);
  const report = analyze(rows);
  assert.equal(report.goals.qa.runs_total, 1);
  assert.equal(report.goals.qa.statuses.FAIL, 1);
  assert.equal(report.chains.sessions[0].qa_run_id, '29062-run-1');
  assert.equal(report.chains.sessions[0].qa_status, 'FAIL');
  assert.equal(report.chains.sessions[0].qa_phase, 'testing');
  assert.equal(report.chains.sessions[0].qa_evidence_ref_count, 1);
  assert.equal(report.chains.sessions[0].qa_active_skill, 'slider-qa-loop');
  assert.deepEqual(report.chains.sessions[0].qa_prompt_refs, ['QA-LAUNCH', 'slider-qa-task-full-cycle.md']);
});

test('CLI записывает только явно переданный QA receipt в указанное хранилище', t => {
  const f = fixture(t), receiptPath = path.join(f.home, 'receipt.json');
  fs.writeFileSync(receiptPath, JSON.stringify({ status: 'PASS', candidate: { frontend_sha: 'c'.repeat(40) } }));
  const output = execFileSync(process.execPath, ['scripts/agent-telemetry-qa-receipt.mjs', '--state-dir', f.stateDir,
    '--session', 'ses_cli', '--task', '29166', '--qa-run-id', '29166-run-1', '--phase', 'testing', '--receipt', receiptPath,
    '--skill', 'slider-qa-loop', '--prompt', 'QA-LAUNCH', '--prompt', 'slider-qa-task-full-cycle.md'], { encoding: 'utf8' });
  assert.deepEqual(JSON.parse(output), { status: 'RECORDED', qa_run_id: '29166-run-1', task_id: '29166', phase: 'testing',
    active_skill: 'slider-qa-loop', prompt_refs: ['QA-LAUNCH', 'slider-qa-task-full-cycle.md'] });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const row = db.prepare("SELECT payload FROM events WHERE event_type='qa.receipt'").get();
  assert.equal(JSON.parse(row.payload).task_id, '29166');
  assert.equal(JSON.parse(row.payload).qa_status, 'PASS');
  assert.equal(JSON.parse(row.payload).qa_active_skill, 'slider-qa-loop');
  assert.deepEqual(JSON.parse(row.payload).qa_prompt_refs, ['QA-LAUNCH', 'slider-qa-task-full-cycle.md']);
});

test('пассивная подписка наблюдает usage/retry/compaction/permission и отменяется без изменения событий', t => {
  const f = fixture(t);
  execFileSync('bun', ['--eval', `
    import assert from 'node:assert/strict';
    import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
    const hook = async()=>({dispose:async()=>{}});
    let signal;
    const events = [
      {id:'u',type:'session.usage.updated',created:Date.now(),data:{sessionID:'s',cost:2,tokens:{input:10,output:2,reasoning:1,cache:{read:3,write:0}}}},
      {id:'r',type:'session.retry.scheduled',data:{sessionID:'s',attempt:2,at:Date.now(),error:{status:429,message:'canary-secret'}}},
      {id:'c',type:'session.compaction.ended',data:{sessionID:'s',text:'canary-secret',native:'canary-secret'}},
      {id:'p',type:'permission.replied',data:{sessionID:'s',requestID:'p',reply:'reject',metadata:'canary-secret'}}
    ];
    const original = JSON.stringify(events);
    const cleanup=await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook},
      event:{subscribe:({signal:s})=>{signal=s;return (async function*(){for(const e of events)yield e;})()}}});
    await new Promise(resolve=>setImmediate(resolve));
    await cleanup(); assert.equal(signal.aborted,true); assert.equal(JSON.stringify(events),original);
  `], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT * FROM events').all();
  assert.equal(rows.length, 5);
  assert.deepEqual(rows.filter(r => r.event_type !== 'collector.attached').map(r => r.event_type).sort(),
    ['usage.snapshot', 'retry.scheduled', 'session.compacted', 'permission.replied'].sort());
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret/);
});

test('параллельные интервалы не суммируются, snapshots сравниваются с границей окна без вымышленного расхода', () => {
  const rows = [
    { event_type: 'tool.finished', observed_at: '2026-11-03T00:00:00.100Z', duration_ms: 100, duration_source: 'observer_hook_interval' },
    { event_type: 'tool.finished', observed_at: '2026-11-03T00:00:00.150Z', duration_ms: 100, duration_source: 'observer_hook_interval' },
    { event_type: 'usage.snapshot', session_id: 's', cost_usd: 2, tokens: { input: 20, output: 2, reasoning: 1 } },
    { event_type: 'usage.snapshot', session_id: 's', cost_usd: 3, tokens: { input: 30, output: 4, reasoning: 2 } },
    { event_type: 'usage.snapshot', session_id: 'reset', cost_usd: 1, tokens: { input: 1 } },
  ];
  const report = analyze(rows, { baselines: [
    { session_id: 's', cost_usd: 1, tokens: { input: 10, output: 1 } },
    { session_id: 'reset', cost_usd: 5, tokens: { input: 50 } },
  ] });
  assert.equal(report.goals.latency.reconstructed_interval_union_ms, 150);
  assert.equal(report.goals.latency.critical_path_ms, null);
  const [usage, reset] = report.goals.cost.snapshots;
  assert.equal(usage.window_cost_delta_usd, 2);
  assert.equal(usage.window_token_deltas.input, 20);
  assert.equal(usage.window_token_deltas.reasoning, null);
  assert.equal(reset.window_cost_delta_usd, null);
  assert.equal(reset.window_token_deltas.input, null);
});

test('CLI сверки направляет восстановление только в явно указанную временную БД', t => {
  const f = fixture(t), bin = path.join(f.home, 'bin'); fs.mkdirSync(bin);
  const page = { data: [{ type: 'assistant', content: [{ type: 'tool', id: 'c', name: 'shell', executed: true,
    time: { ran: Date.now() - 10, completed: Date.now() - 1 }, state: { status: 'completed', input: { command: 'canary-secret' } } }] }], cursor: { next: null } };
  fs.writeFileSync(path.join(bin, 'opencode'), '#!/usr/bin/env node\nprocess.stdout.write(' + JSON.stringify(JSON.stringify(page)) + ');\n', { mode: 0o700 });
  const receipt = JSON.parse(execFileSync(process.execPath, ['scripts/agent-telemetry-reconcile.mjs', '--session', 'ses_check', '--state-dir', f.stateDir], {
    env: { PATH: `${bin}${path.delimiter}${path.dirname(process.execPath)}`, HOME: path.join(f.home, 'unused-home') }, encoding: 'utf8',
  }));
  assert.equal(receipt.inserted, 2);
  assert.equal(fs.existsSync(path.join(f.home, 'unused-home')), false);
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events').all();
  assert.equal(rows.length, 2); assert.doesNotMatch(JSON.stringify(rows), /canary-secret/);
});

test('P1 связывает версии возвращённых диапазонов и модельные шаги без текста и двойного расхода', t => {
  const f = fixture(t);
  execFileSync('bun', ['--eval', `
    import assert from 'node:assert/strict';
    import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
    const hooks = new Map();
    const hook = async(name,fn)=>{hooks.set(name,fn);return {dispose:async()=>{}}};
    const now=Date.now()-1000;
    const events=[
      {id:'start',created:now,type:'session.step.started',data:{sessionID:'s',assistantMessageID:'m',started:now,model:{id:'canary-secret',providerID:'private-provider'}}},
      {id:'retry',created:now+20,type:'session.retry.scheduled',data:{sessionID:'s',assistantMessageID:'m',attempt:2,at:now+40,error:{status:429,message:'canary-secret'}}},
      {id:'stream',created:now+50,type:'session.step.streamed',data:{sessionID:'s',assistantMessageID:'m'}},
      {id:'end',created:now+100,type:'session.step.ended',data:{sessionID:'s',assistantMessageID:'m',cost:1,tokens:{input:10,output:2},native:'canary-secret'}},
      {id:'usage',created:now+101,type:'session.usage.updated',data:{sessionID:'s',cost:1,tokens:{input:10,output:2}}}
    ];
    const original=JSON.stringify(events);
    const cleanup=await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook},
      event:{subscribe:()=> (async function*(){for(const e of events)yield e;})()}});
    for(let n=0;n<4;n++) {
      const e={sessionID:'s',id:'r'+n,tool:'read',input:{path:'/private/canary-secret',offset:1,limit:2}};
      await hooks.get('execute.before')(e);
      await hooks.get('execute.after')({sessionID:'s',id:e.id,tool:'read',status:'completed',result:n===1?{output:'canary-secret'}:{content:[{type:'text',text:n===3?'x'.repeat(65537):n===2?'changed':'canary-secret'}]}});
    }
    await new Promise(resolve=>setImmediate(resolve));
    const batch={sessionID:'s',id:'batch',tool:'ctx_batch',input:{commands:['canary-secret'],queries:['first','second']}};
    await hooks.get('execute.before')(batch);
    await hooks.get('execute.after')({...batch,status:'completed'});
    assert.equal(JSON.stringify(events),original); await cleanup();
  `], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT * FROM events ORDER BY rowid').all().map(r => ({ ...JSON.parse(r.payload), event_id: r.event_id, observed_at: r.observed_at }));
  const reads = rows.filter(r => r.event_type === 'context.read');
  assert.ok(reads.slice(0,3).every(r => r.source_id && r.context_version && r.version_scope === 'returned_text'));
  assert.equal(reads[3].context_version, undefined);
  assert.equal(reads[3].version_state, 'unavailable');
  assert.equal(reads[0].context_version, reads[1].context_version);
  assert.notEqual(reads[1].context_version, reads[2].context_version);
  assert.equal(reads[0].offset, 1);
  const metrics = sourceMetrics(rows.map(payload => ({type: payload.event_type, payload})));
  assert.equal(metrics.batch_queries, 2);
  assert.equal(metrics.batch_commands, 1);
  assert.equal(metrics.source_reads, 4);
  assert.equal(metrics.opaque_calls, 1);
  const report = analyze(rows);
  assert.equal(report.goals.debugging.review_candidates[0].count, 2);
  assert.equal(report.goals.latency.model_steps[0].interval_ms, 100);
  assert.equal(report.goals.latency.model_steps[0].first_stream_ms, 50);
  assert.equal(report.goals.latency.retry_backoff[0].scheduled_wait_ms, 20);
  assert.equal(report.goals.cost.snapshots[0].reported_lifetime_cost_usd, 1);
  assert.equal(report.goals.cost.step_events_not_added, 1);
  assert.match(report.goals.cost.step_observations[0].model_id, /^[a-f0-9]{64}$/);
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret|private-provider/);
});

test('модель шага атрибутируется tool-событиям и завершению без сырого ID', t => {
  const f = fixture(t);
  execFileSync('bun', ['--eval', `
    import assert from 'node:assert/strict';
    import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
    const hooks = new Map();
    const hook = async (name, fn) => { hooks.set(name, fn); return {dispose: async()=>{}}; };
    const now = Date.now() - 1000;
    const events = [
      {id:'start',created:now,type:'session.step.started',data:{sessionID:'s',assistantMessageID:'m',started:now,model:{id:'canary-model',providerID:'canary-provider'}}},
      {id:'end',created:now+100,type:'session.step.ended',data:{sessionID:'s',assistantMessageID:'m',cost:0,tokens:{input:1}}}
    ];
    const cleanup = await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook},
      event:{subscribe:()=> (async function*(){for(const e of events)yield e;})()}});
    await new Promise(resolve=>setImmediate(resolve));
    const call = {sessionID:'s',id:'call-1',tool:'read',input:{path:'/private/canary'}};
    await hooks.get('execute.before')(call);
    await hooks.get('execute.after')({...call,status:'completed',result:'text'});
    await cleanup();
  `], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  const started = rows.find(r => r.event_type === 'model.started');
  const finished = rows.find(r => r.event_type === 'model.finished');
  const tools = rows.filter(r => ['tool.started', 'tool.finished'].includes(r.event_type));
  assert.match(started.model_id, /^[a-f0-9]{64}$/);
  assert.equal(finished.model_id, started.model_id);
  assert.equal(tools.length, 2);
  assert.ok(tools.every(r => r.model_id === started.model_id));
  assert.doesNotMatch(JSON.stringify(rows), /canary-model|canary-provider/);
});

test('имена промпта и навыка только из реестров; приоритет задачи bind, затем ветка, затем путь', t => {
  const f = fixture(t), collector = next.createCollector({ stateDir: f.stateDir, directory: process.cwd() });
  t.after(() => collector.close());
  const write = event => assert.equal(collector.record({ sessionID: 'ses_one', ...event }), 'INSERTED');
  write({ type: 'user.message', sourceID: 'm1' });
  write({ type: 'context.read', callID: 'r1', promptRef: 'slider-qa-design', skillRef: 'graphify-first', taskCandidate: '24284' });
  write({ type: 'skill.loaded', callID: 'k1', skill: 'graphify-first' });
  write({ type: 'tool.started', callID: 't1', tool: 'read' });
  write({ type: 'tool.finished', callID: 't1', tool: 'read', status: 'completed', durationMs: 5, durationSource: 'observer_hook_interval' });
  write({ type: 'context.read', callID: 'r2', promptRef: 'canary-secret', skillRef: 'canary-secret', taskCandidate: '0' });
  write({ type: 'session.context', sourceID: 'ctx:s', taskSource: 'branch_derived', taskId: '27084' });
  write({ type: 'session.context', sessionID: 'ses_two', sourceID: 'ctx:s2', taskSource: 'no_task_branch' });
  write({ type: 'session.context', sessionID: 'ses_three', sourceID: 'ctx:s3', taskSource: 'unavailable' });
  const bind = ['scripts/agent-telemetry-bind.mjs', '--state-dir', f.stateDir, '--session', 'ses_one', '--task', '24284', '--evidence-ref', 'task-evidence'];
  execFileSync(process.execPath, bind, { encoding: 'utf8' });
  write({ type: 'context.read', callID: 'r3', taskCandidate: '999' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  const [cr1, cr2, cr3] = rows.filter(r => r.event_type === 'context.read');
  assert.equal(cr1.prompt_ref, 'slider-qa-design');
  assert.equal(cr1.skill_ref, 'graphify-first');
  assert.equal(cr1.task_id, '24284');
  assert.equal(cr1.binding_source, 'path_derived');
  assert.equal(cr2.prompt_ref, undefined);
  assert.equal(cr2.skill_ref, undefined);
  assert.equal(cr2.task_id, null);
  assert.equal(cr3.task_id, '24284');
  assert.equal(cr3.binding_source, 'explicit_controller');
  const context = rows.find(r => r.event_type === 'session.context' && r.task_id);
  assert.equal(context.task_id, '27084');
  assert.equal(context.binding_source, 'branch_derived');
  assert.equal(context.task_source, 'branch_derived');
  assert.deepEqual(rows.filter(r => r.event_type === 'session.context').map(r => r.task_source),
    ['branch_derived', 'no_task_branch', 'unavailable']);
  const report = JSON.parse(execFileSync('node', ['scripts/agent-telemetry-analyze.mjs', '--state-dir', f.stateDir, '--session', 'ses_one'], { encoding: 'utf8' }));
  assert.equal(report.chains.sessions.length, 1);
  assert.equal(report.chains.sessions[0].task_id, '24284');
  assert.equal(report.chains.sessions[0].task_source, 'explicit_controller');
  assert.equal(report.chains.sessions[0].qa_run_id, null);
  assert.equal(report.chains.sessions[0].qa_status, null);
  assert.equal(report.chains.sessions[0].qa_phase, null);
  assert.equal(report.chains.sessions[0].qa_evidence_ref_count, 0);
  assert.deepEqual(report.chains.sessions[0].segments[0].prompt_refs, ['slider-qa-design']);
  assert.deepEqual(report.chains.sessions[0].segments[0].skills, ['graphify-first']);
  assert.deepEqual(report.chains.sessions[0].segments[0].tools, { read: 1 });
  assert.deepEqual(report.chains.sessions[0].segments[0].results, { ok: 1, error: 0 });
  assert.equal(report.capabilities.prompt_refs, 'OBSERVED_PARTIAL');
  assert.equal(report.capabilities.task_branch, 'OBSERVED_PARTIAL');
  assert.equal(report.capabilities.work_chains, 'OBSERVED_PARTIAL');
  assert.ok(report.limitations.includes('BRANCH_SNAPSHOT_ONCE_PER_SESSION'));
  assert.ok(report.skills.find(s => s.skill === 'graphify-first').loaded >= 1);
  assert.doesNotMatch(JSON.stringify({ rows, report }), /canary-secret/);
});

test('read-путь даёт имена без пути, ветка сессии даёт задачу, путь остаётся fallback', t => {
  const f = fixture(t);
  const repo = path.join(f.home, 'repo');
  fs.mkdirSync(repo);
  execFileSync('git', ['init', '-q', repo]);
  execFileSync('git', ['-C', repo, 'checkout', '-q', '-b', 'codex/qa-24284']);
  execFileSync('bun', ['--eval', `
    import assert from 'node:assert/strict';
    import plugin from './scripts/lib/agent-telemetry-opencode-next.mjs';
    const hooks = new Map();
    const hook = async (name, fn) => { hooks.set(name, fn); return {dispose: async()=>{}}; };
    const repo = ${JSON.stringify(repo)};
    const calls = [];
    const client = { session: { get: async ({ sessionID }) => { calls.push(sessionID); return { location: { directory: repo }, title: 'Читаем телеметрию' }; } } };
    const cleanup = await plugin.setup({location:{directory:process.cwd()},app:{version:'2.2.5'},session:{hook},tool:{hook},client});
    await hooks.get('prompt')({sessionID:'s1', messageID:'m1'});
    const read = async (id, sessionID, source) => {
      const event = {sessionID, id, tool:'read', input:{path: source}};
      await hooks.get('execute.before')(event);
      await hooks.get('execute.after')({...event, status:'completed', result:'text'});
    };
    await read('r1', 's1', process.cwd() + '/agents/slider-ai-qa/prompts/slider-qa-design.md');
    await read('r2', 's1', process.cwd() + '/.agents/skills/graphify-first/SKILL.md');
    await read('r3', 's1', '/tmp/canary-secret/SKILL.md');
    await read('r4', 's2', '/x/.worktrees/slider-autotests-26714/tests/a.py');
    await new Promise(resolve => setTimeout(resolve, 150));
    assert.deepEqual(calls, ['s1']);
    await cleanup();
  `], { env: { ...process.env, HOME: f.home }, encoding: 'utf8' });
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events ORDER BY rowid').all().map(r => JSON.parse(r.payload));
  const reads = rows.filter(r => r.event_type === 'context.read');
  const [r1, r2, r3, r4] = reads;
  assert.equal(r1.prompt_ref, 'slider-qa-design');
  assert.equal(r2.skill_ref, 'graphify-first');
  assert.equal(r3.skill_ref, undefined);
  assert.equal(r3.prompt_ref, undefined);
  assert.equal(r4.task_id, '26714');
  assert.equal(r4.binding_source, 'path_derived');
  assert.equal(reads.length, 4);
  const branch = rows.find(r => r.event_type === 'session.context');
  assert.equal(branch.task_id, '24284');
  assert.equal(branch.binding_source, 'branch_derived');
  assert.equal(branch.session_title, 'Читаем телеметрию');
  assert.equal(rows.filter(r => r.event_type === 'session.context').length, 1);
  assert.equal(r1.task_id, null);
  assert.equal(r2.task_id, null);
  assert.doesNotMatch(JSON.stringify(rows), /codex\/qa-24284|canary-secret|slider-autotests-26714/);
});

test('viewer отдаёт HTML с цепочками работ и открывает отдельную сессию', async t => {
  const f = fixture(t);
  const collector = next.createCollector({ stateDir: f.stateDir, directory: process.cwd() });
  t.after(() => collector.close());
  assert.equal(collector.record({ type: 'user.message', sessionID: 's1', sourceID: 'm1' }), 'INSERTED');
  assert.equal(collector.record({ type: 'context.read', sessionID: 's1', callID: 'r1', promptRef: 'QA-LAUNCH', skillRef: 'graphify-first' }), 'INSERTED');
  assert.equal(collector.record({ type: 'tool.started', sessionID: 's1', callID: 't1', tool: 'read' }), 'INSERTED');
  assert.equal(collector.record({ type: 'tool.finished', sessionID: 's1', callID: 't1', tool: 'read', status: 'completed', durationMs: 5.5, durationSource: 'observer_hook_interval' }), 'INSERTED');
  assert.equal(collector.record({ type: 'tool.started', sessionID: 's1', callID: 't2', tool: 'execute' }), 'INSERTED');
  assert.equal(collector.record({ type: 'tool.finished', sessionID: 's1', callID: 't2', tool: 'execute', status: 'error', durationMs: 12, durationSource: 'observer_hook_interval' }), 'INSERTED');
  assert.equal(collector.record({ type: 'session.context', sessionID: 's1', taskSource: 'no_task_branch', sessionTitle: 'QA-сессия телеметрии' }), 'INSERTED');
  const { startServer } = await import('../agent-telemetry-viewer.mjs');
  const server = startServer({ stateDir: f.stateDir, port: 0 });
  t.after(() => server.close());
  await new Promise(resolve => server.once('listening', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const html = await (await fetch(`${base}/`)).text();
  assert.match(html, /Цепочки работ/);
  assert.match(html, /Состояние сбора/);
  assert.match(html, /Метрики качества решений/);
  assert.match(html, /Траектория по фазам/);
  assert.match(html, /промпт: <b>QA-LAUNCH<\/b>/);
  assert.match(html, /read×1, execute×1/);
  assert.match(html, /1 ok \/ 1 err/);
  assert.match(html, /graphify-first/);
  assert.equal((await fetch(`${base}/x`)).status, 404);
  const db = telemetry.database(f.filename, true); t.after(() => db.close());
  const hash = db.prepare('SELECT session_id FROM sessions LIMIT 1').get().session_id;
  const single = await (await fetch(`${base}/?s=${hash}`)).text();
  assert.match(single, /Сессия QA-сессия телеметрии/);
  assert.match(single, /← все сессии/);
  assert.match(single, /промпт: <b>QA-LAUNCH<\/b>/);
  assert.match(single, /Сводка сессии/);
  assert.match(single, /Хроника вызовов \(2 из 2\)/);
  assert.match(single, /<td>read<\/td><td>[0-9.]+<\/td><td class="ok">completed<\/td>/);
  assert.match(single, /class="warn">error<\/td>/);
});

test('telemetry MCP проходит handshake и отвечает инструментами без сырых payload', t => {
  const f = fixture(t);
  const frames = [
    { jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'test' } } },
    { jsonrpc: '2.0', method: 'notifications/initialized' },
    { jsonrpc: '2.0', id: 2, method: 'tools/list' },
    { jsonrpc: '2.0', id: 3, method: 'tools/call', params: { name: 'telemetry_status', arguments: {} } },
    { jsonrpc: '2.0', id: 4, method: 'tools/call', params: { name: 'telemetry_chains', arguments: {} } },
    { jsonrpc: '2.0', id: 5, method: 'tools/call', params: { name: 'telemetry_metrics', arguments: {} } },
  ];
  const result = spawnSync(process.execPath, ['scripts/agent-telemetry-mcp.mjs', '--state-dir', f.stateDir, '--no-viewer'], {
    input: frames.map(frame => JSON.stringify(frame)).join('\n') + '\n', encoding: 'utf8', timeout: 20000,
  });
  assert.equal(result.status, 0);
  const replies = result.stdout.trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(replies.map(frame => frame.id), [1, 2, 3, 4, 5]);
  assert.equal(replies[0].result.protocolVersion, '2025-06-18');
  assert.deepEqual(replies[1].result.tools.map(tool => tool.name), ['telemetry_status', 'telemetry_chains', 'telemetry_report', 'telemetry_metrics']);
  const status = JSON.parse(replies[2].result.content[0].text);
  assert.equal(status.enabled, true);
  assert.equal(status.event_count, 0);
  assert.equal(status.absence_of_marker_proves_completeness, false);
  const chains = JSON.parse(replies[3].result.content[0].text);
  assert.equal(chains.sessions_total, 0);
  assert.equal(chains.task_precedence, 'explicit_controller_then_branch_derived_then_path_derived');
  const metrics = JSON.parse(replies[4].result.content[0].text);
  assert.equal(metrics.status, 'INSUFFICIENT_DATA');
  assert.deepEqual(metrics.thresholds, { min_runs: 20, min_tasks: 5 });
  assert.doesNotMatch(result.stdout, /canary-secret/);
});
