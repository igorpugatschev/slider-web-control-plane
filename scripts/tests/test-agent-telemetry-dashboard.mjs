import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import http from 'node:http';
import core from '../lib/agent-telemetry.cjs';
import dashboard from '../lib/agent-telemetry-dashboard.cjs';
import { createDashboardServer } from '../agent-telemetry-dashboard.mjs';

const A = 'a'.repeat(64), B = 'b'.repeat(64), M = 'c'.repeat(64);
const now = Date.parse('2026-11-10T12:00:00Z');
function fixture(t) {
  const stateDir = fs.mkdtempSync(path.join(os.tmpdir(), 'telemetry-dashboard-'));
  t.after(() => fs.rmSync(stateDir, { recursive: true, force: true }));
  fs.chmodSync(stateDir, 0o700);
  core.setup(stateDir);
  const filename = path.join(stateDir, 'events.sqlite3');
  const db = core.database(filename);
  let id = 0;
  const add = (type, payload = {}, session = A, client = 'opencode', age = 60000) => {
    const at = new Date(now - age + id++).toISOString();
    db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)').run(String(id), at, type, session, client, JSON.stringify(payload));
  };
  add('session.started');
  add('model.started', { model_id: M, message_id: 'msg' });
  add('model.finished', { message_id: 'msg', tokens: { input: 100, output: 20, reasoning: 7, cache_read: 50 }, cost_usd: 0,
    prompt: 'canary-secret', result: 'canary-secret', command: 'canary-secret' });
  add('usage.snapshot', { tokens: { input: 1000, output: 200 } });
  add('tool.started', { call_id: 'one', tool: 'shell' });
  add('tool.finished', { call_id: 'one', tool: 'shell', status: 'error', duration_ms: 40000, error_category: 'timeout' });
  add('retry.scheduled', { attempt: 1, error_category: 'timeout' });
  add('tool.started', { call_id: 'two', tool: 'read', task_id: '123', binding_source: 'explicit_controller' });
  add('tool.finished', { call_id: 'two', tool: 'read', status: 'completed', duration_ms: 100 });
  add('tool.started', { call_id: 'cross' });
  add('tool.finished', { call_id: 'cross', tool: 'shell', status: 'unknown', duration_ms: 5000 }, B, 'codex', 2 * 86400000);
  add('session.ended', { task_id: '999' }, B, 'codex', 2 * 86400000);
  fs.writeFileSync(path.join(stateDir, 'opencode-incomplete.json'), 'canary-secret');
  db.close();
  return { stateDir, filename, add };
}

test('история считает реальные шаги, не cumulative snapshot; p95 из выборки, ID вызовов изолированы сессиями', t => {
  const f = fixture(t);
  const result = dashboard.history(f.stateDir, new URLSearchParams(), now);
  assert.equal(result.sessions.length, 2);
  assert.deepEqual(result.totals.tokens, { input: 100, output: 20, reasoning: 7, cache_read: 50, cache_write: null });
  assert.equal(result.totals.errors, 1);
  assert.equal(result.totals.calls, 3);
  assert.equal(result.totals.p50_ms, 5000);
  assert.equal(result.totals.p95_ms, 40000);
  assert.equal(result.totals.unpaired_started, 1);
  assert.equal(result.totals.unpaired_finished, 1);
  assert.deepEqual(result.sessions.find(s => s.session_id === A).models, [M]);
  assert.deepEqual(result.sessions.find(s => s.session_id === A).tasks, ['123']);
  assert.deepEqual(result.sessions.find(s => s.session_id === B).tasks, []);
  assert.equal(result.sessions.find(s => s.session_id === A).ended, false);
  assert.equal(result.sessions.find(s => s.session_id === B).ended, true);
  assert.equal(result.health.completeness, 'NOT_VERIFIED');
  assert.deepEqual(result.health.incomplete_clients, ['opencode']);
});

test('период, клиент, модель и Сейчас меняют выборку без присвоения неизвестных токенов нулю', t => {
  const f = fixture(t);
  for (const query of ['days=1', `model=${M}`, 'mode=now', 'client=opencode']) {
    const r = dashboard.history(f.stateDir, new URLSearchParams(query), now);
    assert.equal(r.sessions.length, 1, query);
    assert.equal(r.sessions[0].session_id, A);
  }
  const codex = dashboard.history(f.stateDir, new URLSearchParams('client=codex'), now);
  assert.equal(codex.totals.tokens.input, null);
  assert.equal(codex.totals.unpaired_finished, 1);
  assert.equal(dashboard.history(f.stateDir, new URLSearchParams('client=codex&days=1'), now).sessions.length, 0);
});

test('трейс сохраняет ошибку, повтор, последующий успех и непарные события, исключая контент', t => {
  const f = fixture(t);
  const trace = dashboard.trace(f.stateDir, A, 'opencode', now);
  assert.equal(trace.spans.length, 2);
  assert.deepEqual(trace.spans.map(s => s.status), ['error', 'completed']);
  assert.equal(trace.events.filter(e => e.event_type === 'retry.scheduled').length, 1);
  assert.equal(trace.events.find(e => e.event_type === 'model.finished').model_id, M);
  assert.equal(trace.unpaired_started, 1);
  assert.deepEqual(trace.tools.map(tool => [tool.tool, tool.p95_ms, tool.errors]), [['shell', 40000, 1], ['read', 100, 0]]);
  assert.equal(trace.truncated, false);
  assert.match(trace.quality, /Недостаточно данных/);
  assert.doesNotMatch(JSON.stringify(trace), /canary-secret|prompt|command|result/);
});

test('HTTP только локальный GET: Host, Origin, SQL-инъекция, traversal и недоступная БД', async t => {
  const f = fixture(t);
  const server = createDashboardServer({ stateDir: f.stateDir });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise(resolve => server.close(resolve)));
  const base = `http://127.0.0.1:${server.address().port}`;
  const original = crypto.createHash('sha256').update(fs.readFileSync(f.filename)).digest('hex');
  const routes = [
    ['/', {}, 200], ['/dashboard.js', {}, 200], ['/dashboard.css', {}, 200],
    ['/api/history', {}, 200], [`/api/trace?session=${A}&client=opencode`, {}, 200],
    [`/api/trace?session=${M}&client=opencode`, {}, 404],
    ['/api/history?days=0', {}, 400], ['/api/history?model=%27OR%201=1', {}, 400],
    ['/api/trace?session=%27OR%201=1&client=opencode', {}, 400],
    ['/api/history', { method: 'POST' }, 405],
    ['/api/history', { headers: { Origin: 'https://example.com' } }, 403],
    ['/api/history', { headers: { 'Sec-Fetch-Site': 'cross-site' } }, 403],
    ['/..%2f..%2f.env', {}, 404], ['/config.json', {}, 404],
  ];
  for (const [route, init, status] of routes) {
    const response = await fetch(base + route, init);
    assert.equal(response.status, status, route + ' ' + JSON.stringify(init));
    assert.equal(response.headers.get('access-control-allow-origin'), null);
    assert.match(response.headers.get('content-security-policy'), /frame-ancestors 'none'/);
    assert.doesNotMatch(await response.text(), /canary-secret/);
  }
  // fetch переписывает Host, поэтому DNS rebinding проверяется настоящим HTTP-запросом.
  const badHost = await new Promise((resolve, reject) => {
    http.get(base + '/api/history', { headers: { Host: 'evil.example' } }, response => {
      response.resume(); response.on('end', () => resolve(response.statusCode));
    }).on('error', reject);
  });
  assert.equal(badHost, 403);
  assert.equal(crypto.createHash('sha256').update(fs.readFileSync(f.filename)).digest('hex'), original);
  fs.renameSync(f.filename, f.filename + '.saved');
  const unavailable = await fetch(base + '/api/history');
  assert.equal(unavailable.status, 503);
  assert.equal(fs.existsSync(f.filename), false);
});

test('лимит событий явно маркирует частичные показатели и усечённый трейс', t => {
  const f = fixture(t), db = core.database(f.filename);
  db.exec('BEGIN');
  const insert = db.prepare('INSERT INTO events VALUES (?, ?, ?, ?, ?, ?)');
  for (let i = 0; i < 100001; i++) insert.run('large-' + i, new Date(now - 1000 + i / 1000).toISOString(), 'user.message', A, 'opencode', '{}');
  db.exec('COMMIT'); db.close();
  const h = dashboard.history(f.stateDir, new URLSearchParams(), now);
  assert.equal(h.truncated, true);
  assert.equal(h.totals.events, 100000);
  const trace = dashboard.trace(f.stateDir, A, 'opencode', now);
  assert.equal(trace.truncated, true);
  assert.equal(trace.events.length, 100000);
});
