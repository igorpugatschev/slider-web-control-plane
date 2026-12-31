import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import telemetry from '../lib/agent-telemetry.cjs';
import { sourceMetrics } from '../lib/rag-phase-metrics.mjs';

function fixture(context) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'slider-retrieval-test-'));
  context.after(() => fs.rmSync(home, { recursive: true }));
  const stateDir = path.join(home, '.local/state/slider-agent-telemetry');
  telemetry.setup(stateDir);
  const config = path.join(stateDir, 'config.json');
  const value = JSON.parse(fs.readFileSync(config)); value.enabled = true;
  fs.writeFileSync(config, JSON.stringify(value));
  return { home, stateDir, filename: path.join(stateDir, 'events.sqlite3') };
}

test('context.retrieval хранит только channel, query_hash, result_count и задержку', (context) => {
  const f = fixture(context);
  const collector = telemetry.createCollector({ client: 'opencode', stateDir: f.stateDir });
  context.after(() => collector.close());
  const queryHash = 'a'.repeat(64);
  const result = collector.record({ type: 'context.retrieval', sessionID: 'ses_probe', callID: 'call-1',
    sourceID: 'scope-28984', queryHash, resultCount: 7, durationMs: 12.345, status: 'completed',
    channel: 'slider-context', query: 'canary-secret', evidence_path: '/private/path' });
  assert.equal(result, 'INSERTED');
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events').all().map(row => JSON.parse(row.payload));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].event_type, 'context.retrieval');
  assert.equal(rows[0].channel, 'slider-context');
  assert.equal(rows[0].query_hash, queryHash);
  assert.equal(rows[0].result_count, 7);
  assert.equal(rows[0].duration_ms, 12.35);
  assert.doesNotMatch(JSON.stringify(rows), /canary-secret|\/private\/path/);
});

test('CLI записывает retrieval-событие и отвергает путь и некорректные значения', (context) => {
  const f = fixture(context);
  const script = path.resolve('scripts/agent-telemetry-retrieval.mjs');
  const base = [script, '--state-dir', f.stateDir, '--session', 'ses_probe', '--call-id', 'cli-call',
    '--source-id', 'scope-28984', '--query-hash', 'b'.repeat(64), '--result-count', '3',
    '--latency-ms', '8', '--status', 'completed', '--channel', 'graphify'];
  const ok = spawnSync('node', base, { encoding: 'utf8' });
  assert.equal(ok.status, 0, ok.stdout + ok.stderr);
  assert.equal(JSON.parse(ok.stdout).status, 'INSERTED');
  const invalid = spawnSync('node', [script, '--state-dir', f.stateDir, '--session', 'ses_probe',
    '--source-id', '/private/path', '--query-hash', 'b'.repeat(64), '--result-count', '3',
    '--latency-ms', '8', '--status', 'completed'], { encoding: 'utf8' });
  assert.equal(invalid.status, 1);
  assert.equal(JSON.parse(invalid.stdout).reason, 'INVALID_RETRIEVAL');
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare('SELECT payload FROM events').all().map(row => JSON.parse(row.payload));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].channel, 'graphify');
  assert.doesNotMatch(JSON.stringify(rows), /private\/path/);
});

test('пилот различает инструменты, повтор и смену версии в снимке этапа', context => {
  const f = fixture(context);
  const args = ['--state-dir', f.stateDir, '--session', 'ses_pilot'];
  const phase = action => {
    const p = spawnSync(process.execPath, ['scripts/agent-telemetry-bind.mjs', ...args,
      '--task', '24284', '--phase', 'testing', '--qa-run-id', 'pilot', action,
      ...(action === '--enter-phase' ? ['--evidence-ref', 'launch'] : [])], { encoding: 'utf8' });
    assert.equal(p.status, 0, p.stderr);
    return JSON.parse(p.stdout);
  };
  phase('--enter-phase');
  for (const [op, version] of [['rag_explore','a'], ['rag_explore','a'], ['rag_explore','b'], ['rag_affected','b']]) {
    const p = spawnSync(process.execPath, ['scripts/agent-telemetry-retrieval.mjs', ...args,
      '--operation', op, '--channel', 'qa-knowledge', '--source-id', op, '--query-hash', 'c'.repeat(64),
      '--version', version.repeat(64), '--rag-chars', '121', '--rag-reused', '2', '--rag-gaps', '1',
      '--result-count', '3', '--latency-ms', '4', '--status', 'completed']);
    assert.equal(p.status, 0);
  }
  const value = phase('--measure');
  assert.equal(value.rag_pilot.tools.rag_explore, 'OBSERVED');
  assert.equal(value.rag_pilot.tools.rag_affected, 'OBSERVED');
  assert.equal(value.rag_pilot.status, 'PARTIAL');
  assert.ok(value.rag_pilot.gaps.includes('missing_input_tokens'));
  phase('--exit-phase');
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const saved = JSON.parse(db.prepare("SELECT payload FROM events WHERE event_type='qa.phase.exited'").get().payload);
  for (const m of [value, saved.qa_trajectory]) {
    assert.equal(m.rag_explore_completed, 3);
    assert.equal(m.rag_affected_completed, 1);
    assert.equal(m.rag_repeats, 1);
    assert.equal(m.source_reads, 4);
    assert.equal(m.rag_chars, 484);
    assert.equal(m.rag_items, 12);
    assert.equal(m.rag_reused, 8);
    assert.equal(m.rag_gaps, 4);
  }
  const error = sourceMetrics([{type:'context.retrieval', payload:{
    status:'error', rag_operation:'rag_explore', channel:'qa-knowledge'}}]);
  assert.equal(error.rag_errors, 1);
  assert.equal(error.rag_explore_completed, undefined);
});

test('qa-knowledge получает явную фазу до снятия привязки и не меняет историю', (context) => {
  const f = fixture(context);
  const { home, stateDir } = f;
  const session = 'ses_probe';
  const bind = (...args) => spawnSync(process.execPath, ['scripts/agent-telemetry-bind.mjs',
    '--state-dir', stateDir, '--session', session, ...args], { encoding: 'utf8' });
  const digest = text => createHash('sha256').update(text).digest('hex');
  const search = (query) => {
    const result = spawnSync(process.env.PYTHON_BIN || './.venv/bin/python', ['scripts/qa_knowledge_mcp.py'], {
      encoding: 'utf8',
      env: { ...process.env, HOME: home, SLIDER_CONTEXT_DB: path.join(home, 'missing.sqlite3'),
        SLIDER_QA_DOCS_PATH: home, SLIDER_AUTOTESTS_ROOT: home, PYTHONDONTWRITEBYTECODE: '1' },
      input: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call', params: {
        name: 'qa_facts_search', arguments: { query, session_id: session },
      } }) + '\n',
    });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.equal(JSON.parse(result.stdout).result.isError, false);
  };
  const firstQuery = '29040', nextQuery = '29041';
  const firstHash = digest('["qa_facts_search",{"query":"29040"}]');
  const nextHash = digest('["qa_facts_search",{"query":"29041"}]');
  assert.equal(bind('--task', firstQuery, '--phase', 'testing', '--evidence-ref', 'fixture').status, 0);
  search(firstQuery);
  const db = telemetry.database(f.filename, true); context.after(() => db.close());
  const rows = db.prepare("SELECT payload FROM events WHERE event_type='context.retrieval'");
  const [first] = rows.all();
  const event = JSON.parse(first.payload);
  assert.equal(event.collector_version, 2);
  assert.equal(event.task_id, firstQuery);
  assert.equal(event.phase, 'testing');
  assert.equal(event.binding_source, 'explicit_controller');
  assert.equal(event.channel, 'qa-knowledge');
  assert.equal(event.query_hash, firstHash);
  assert.equal(event.source_id, digest('qa_facts_search:29040'));
  assert.match(event.call_id, /^[a-f0-9]{64}$/);
  assert.equal(event.result_count, 0);
  assert.ok(Number.isFinite(event.duration_ms) && event.duration_ms >= 0);

  const unbind = (task, phase) => bind('--unbind', '--task', task, '--phase', phase);
  const config = path.join(stateDir, 'config.json');
  const before = fs.readFileSync(config, 'utf8');
  for (const [task, phase] of [[nextQuery, 'testing'], [firstQuery, 'context-review']]) {
    const mismatch = unbind(task, phase);
    assert.equal(mismatch.status, 1);
    assert.equal(JSON.parse(mismatch.stderr).reason, 'BINDING_MISMATCH');
    assert.equal(fs.readFileSync(config, 'utf8'), before);
  }
  const removed = unbind(firstQuery, 'testing');
  assert.equal(removed.status, 0, removed.stdout + removed.stderr);
  assert.equal(JSON.parse(removed.stdout).status, 'UNBOUND');
  const missing = unbind(firstQuery, 'testing');
  assert.equal(missing.status, 1);
  assert.equal(JSON.parse(missing.stderr).reason, 'BINDING_NOT_FOUND');
  search(nextQuery);
  const after = rows.all();
  assert.equal(after.length, 2);
  assert.ok(after.some(row => row.payload === first.payload), 'ранее записанное событие не меняется');
  const later = after.map(row => JSON.parse(row.payload)).find(row => row.query_hash === nextHash);
  assert.equal(later.session_id, event.session_id);
  assert.equal(later.task_id, null);
  assert.equal(later.phase, null);
  assert.equal(bind('--task', nextQuery, '--phase', 'context-review', '--evidence-ref', 'fixture').status, 0);
});
