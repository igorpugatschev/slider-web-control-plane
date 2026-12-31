#!/usr/bin/env node
// Явная привязка контроллером: без чтения диалогов и изменения QA-сессии.
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import core from './lib/agent-telemetry.cjs';
import next from './lib/agent-telemetry-next.cjs';
import { recordCheckpoint } from './lib/agent-telemetry-checkpoint.mjs';
import { sourceMetrics, pilotReport } from './lib/rag-phase-metrics.mjs';
const hash = text => createHash('sha256').update(text).digest('hex');
const args = process.argv.slice(2);
const option = name => args.includes(name) ? args[args.indexOf(name) + 1] : undefined;
const state = args.includes('--state-dir') ? option('--state-dir') : core.DEFAULT_STATE;
const unbind = args.includes('--unbind');
const enter = args.includes('--enter-phase'), exit = args.includes('--exit-phase');
const launcher = args.includes('--from-launcher');
function save(config) {
  temporary = path.join(state, `binding-${process.pid}.tmp`);
  fs.writeFileSync(temporary, JSON.stringify(config) + '\n', { flag: 'wx', mode: 0o600 });
  fs.renameSync(temporary, path.join(state, 'config.json')); temporary = null;
}
// Снимок траектории запуска: агрегат по событиям с тем же qa_run_hash.
// Нужен потому, что raw-события могут быть удалены retention-ом раньше метки.
function snapshotTrajectory(stateDir, sessionHashes, runHash, task, phase) {
  let db;
  try {
    db = core.database(path.join(stateDir, 'events.sqlite3'), true);
    const rows = db.prepare('SELECT observed_at, event_type, payload FROM events WHERE session_id IN (?, ?) ORDER BY observed_at, rowid')
      .all(...sessionHashes);
    const cap = 100000, selected = [];
    // Окно от последнего запроса до входа показываем отдельно: принадлежность задаче неизвестна.
    let pending = null, prebind = null;
    let truncated = false;
    for (const row of rows) {
      let payload;
      try { payload = JSON.parse(row.payload); } catch { continue; }
      if (!prebind && payload.session_id === sessionHashes[0]) {
        if (row.event_type === 'user.message') pending = [];
        if (row.event_type === 'qa.phase.exited') pending = null;
        if (row.event_type === 'qa.phase.entered') {
          if (payload.qa_run_hash === runHash && pending) prebind = sourceMetrics(pending);
          pending = null;
        }
        if (pending && !payload.task_id && ['tool.finished', 'context.read', 'context.retrieval'].includes(row.event_type)) {
          pending.push({ type: row.event_type, payload });
        }
      }
      if (payload.qa_run_hash !== runHash || payload.task_id !== task || payload.phase !== phase
        || ['qa.receipt', 'qa.outcome', 'qa.phase.exited'].includes(row.event_type)) continue;
      if (selected.length >= cap) { truncated = true; break; }
      selected.push({ at: Date.parse(row.observed_at), type: row.event_type, payload });
    }
    const counts = {}, tokens = {};
    let first = null, last = null;
    for (const item of selected) {
      counts[item.type] = (counts[item.type] || 0) + 1;
      if (Number.isFinite(item.at)) {
        first = first === null ? item.at : Math.min(first, item.at);
        last = last === null ? item.at : Math.max(last, item.at);
      }
      if (item.type === 'model.finished' && item.payload.tokens) {
        for (const key of ['input', 'output', 'reasoning', 'cache_read', 'cache_write']) {
          const count = item.payload.tokens[key];
          if (Number.isFinite(count)) tokens[key] = (tokens[key] || 0) + count;
        }
      }
    }
    const result = { schema_version: 1, events: selected.length, ...sourceMetrics(selected),
      ...(prebind ? { prebind_reads: prebind.source_reads, prebind_opaque_calls: prebind.opaque_calls } : {}),
      tool_started: counts['tool.started'] || 0, tool_calls: counts['tool.finished'] || 0,
      tool_errors: selected.filter(item => item.type === 'tool.finished' && item.payload.status === 'error').length,
      tool_unknown: selected.filter(item => item.type === 'tool.finished' && item.payload.status === 'unknown').length,
      retries: counts['retry.scheduled'] || 0,
      model_steps: (counts['model.finished'] || 0) + (counts['model.failed'] || 0),
      model_failures: counts['model.failed'] || 0, skill_loads: counts['skill.loaded'] || 0,
      context_reads: counts['context.read'] || 0, user_messages: counts['user.message'] || 0,
      permission_events: (counts['permission.asked'] || 0) + (counts['permission.replied'] || 0) + (counts['permission.evaluated'] || 0),
      semantics: 'observed_events_not_full_client_coverage' };
    if (first !== null) { result.first_at = first; result.last_at = last; result.window_ms = last - first; }
    if (Object.keys(tokens).length) { result.tokens = tokens; result.token_semantics = 'separate_fields_overlap_unknown'; }
    if (truncated) result.truncated = true;
    return result;
  } catch { return null; } finally { try { db?.close(); } catch {} }
}
let lock, temporary, checkpointReceipt;
try {
  const session = option('--session'), task = option('--task'), evidence = option('--evidence-ref');
  const phase = args.includes('--phase') ? option('--phase') : null;
  const run = option('--qa-run-id');
  if (args.includes('--measure')) {
    if (enter || exit || unbind || !/^ses_[a-zA-Z0-9]+$/.test(session || '') ||
        !/^[1-9][0-9]{0,11}$/.test(task || '') || !run ||
        !['context-review', 'testing', 'stage-regression'].includes(phase)) throw new Error('INVALID_BINDING');
    const metrics = snapshotTrajectory(state, [hash(`opencode:${session}`), hash(`codex:${session}`)],
      hash(run), task, phase);
    if (!metrics?.events) throw new Error('BINDING_NOT_FOUND');
    console.log(JSON.stringify({ ...metrics, rag_pilot: pilotReport(metrics) }));
    process.exit(0);
  }
  const phaseCommand = enter || exit;
  if (!args.includes('--session') || !/^ses_[a-zA-Z0-9]+$/.test(session || '')
    || !args.includes('--task') || !/^[1-9][0-9]{0,11}$/.test(task || '')
    || !state || state.startsWith('--') || (unbind || exit ? args.includes('--evidence-ref') : !evidence || evidence.startsWith('--'))
    || (launcher && !enter) || [unbind, enter, exit].filter(Boolean).length > 1
    || (phaseCommand ? !['context-review', 'testing', 'stage-regression'].includes(phase)
      || !/^[a-zA-Z0-9][a-zA-Z0-9._:-]{0,95}$/.test(run || '') : args.includes('--qa-run-id'))
    || (phase !== null && !['context-review', 'testing', 'stage-regression', 'analysis', 'implementation', 'verification'].includes(phase))) throw new Error('INVALID_BINDING');
  core.settings(state);
  const lockPath = path.join(state, 'binding.lock'); const fd = fs.openSync(lockPath, 'wx', 0o600); lock = lockPath; fs.closeSync(fd);
  const config = core.settings(state), id = hash(`opencode:${session}`);
  const previous = config.sessionBindings?.[id];
  let binding = previous;
  const runHash = phaseCommand ? hash(run) : null;
  if (unbind || exit) {
    if (!binding) throw new Error('BINDING_NOT_FOUND');
    if (binding.task_id !== task || binding.phase !== phase || (binding.qa_run_hash || null) !== runHash) throw new Error('BINDING_MISMATCH');
  } else {
    if (binding && (!enter || binding.task_id !== task || binding.phase !== phase
      || binding.qa_run_hash !== runHash || (!launcher && binding.evidence_ref !== hash(evidence)))) throw new Error('BINDING_ALREADY_EXISTS');
    binding ||= { task_id: task, phase, evidence_ref: hash(evidence), source: 'explicit_controller', effective_from: new Date().toISOString(),
      ...(enter ? { qa_run_hash: runHash } : {}) };
  }
  const updated = { ...config, sessionBindings: { ...config.sessionBindings } };
  if (unbind || exit) delete updated.sessionBindings[id];
  else updated.sessionBindings[id] = binding;
  if (phaseCommand) {
    const collector = next.createCollector({ stateDir: state, directory: process.cwd(), maintainStorage: false });
    try {
      if (!collector.enabled) throw new Error('PHASE_RECORD_FAILED');
      if (enter && !previous) save(updated);
      if (exit && ['testing', 'stage-regression'].includes(phase) && state === core.DEFAULT_STATE) {
        try {
          checkpointReceipt = recordCheckpoint(collector, { state, task, phase, run, session, stageId: option('--stage-run-id') });
        } catch { checkpointReceipt = 'CHECKPOINT_UNAVAILABLE'; }
      }
      const trajectory = exit ? snapshotTrajectory(state, [id, hash(`codex:${session}`)], runHash, task, phase) : null;
      const result = collector.record({ type: enter ? 'qa.phase.entered' : 'qa.phase.exited',
        sessionID: session, sourceID: `qa-phase:${task}:${phase}:${runHash}`, qaRunHash: runHash,
        fromLauncher: launcher, ...(trajectory ? { trajectory } : {}) });
      if (result !== 'INSERTED' && !(result === 'DUPLICATE' && previous)) {
        if (enter && !previous) save(config);
        throw new Error(result === 'DUPLICATE' ? 'PHASE_RUN_ALREADY_USED' : 'PHASE_RECORD_FAILED');
      }
      if (exit) save(updated);
    } finally { collector.close(); }
  } else save(updated);
  console.log(JSON.stringify({ status: enter ? 'PHASE_ENTERED' : exit ? 'PHASE_EXITED' : unbind ? 'UNBOUND' : 'BOUND', session_id: id, ...binding, checkpoint_receipt: checkpointReceipt }));
} catch (error) {
  const reasons = ['INVALID_BINDING', 'BINDING_ALREADY_EXISTS', 'BINDING_NOT_FOUND', 'BINDING_MISMATCH',
    'PHASE_RECORD_FAILED', 'PHASE_RUN_ALREADY_USED'];
  console.error(JSON.stringify({ status: 'FAILED', reason: reasons.includes(error.message) ? error.message : 'BINDING_UNAVAILABLE' })); process.exitCode = 1;
} finally {
  if (temporary) fs.rmSync(temporary, { force: true });
  if (lock) fs.rmSync(lock, { force: true });
}
