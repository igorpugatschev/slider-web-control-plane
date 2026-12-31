#!/usr/bin/env node
// Явная метка oracle-а для оценки траектории: stage-regression, пользователь или triage.
// Читает только аргументы и пишет одно санитизированное событие qa.outcome.
import core from './lib/agent-telemetry.cjs';
import next from './lib/agent-telemetry-next.cjs';

const args = process.argv.slice(2);
const option = name => args.includes(name) ? args[args.indexOf(name) + 1] : null;
const stateDir = option('--state-dir') || core.DEFAULT_STATE;
const session = option('--session');
const task = option('--task');
const run = option('--qa-run-id');
const targetKind = option('--target-kind');
const targetId = option('--target-id');
const label = option('--label');
const oracleKind = option('--oracle-kind');
const oracleRef = option('--oracle-ref');
const reason = option('--reason');
const targetPhase = option('--target-phase') || 'testing';

try {
  const token = (value, max) => typeof value === 'string' && value.length <= max && /^[A-Za-z0-9][A-Za-z0-9._:-]*$/.test(value);
  if (!['finding', 'verdict', 'tool_error'].includes(targetKind) || !['CONFIRMED', 'REJECTED', 'UNKNOWN'].includes(label)
    || !['stage_regression', 'user_acceptance', 'manual_triage'].includes(oracleKind)
    || !token(targetId, 96) || !/^[1-9][0-9]{0,11}$/.test(task || '') || !token(run, 96)
    || !['context-review', 'testing', 'stage-regression'].includes(targetPhase)
    || (label !== 'UNKNOWN' && !oracleRef)
    || (session !== null && !/^ses_[A-Za-z0-9]+$/.test(session))
    || (reason !== null && !['reproduced', 'fixed', 'not_reproduced', 'invalid', 'out_of_scope', 'unavailable'].includes(reason))) {
    throw new Error('INVALID_ARGUMENTS');
  }
  const collector = next.createCollector({ stateDir, directory: process.cwd(), maintainStorage: false });
  if (!collector.enabled) throw new Error('TELEMETRY_UNAVAILABLE');
  try {
    const result = collector.record({ type: 'qa.outcome', sessionID: session ?? undefined,
      sourceID: `qa-outcome:${task}:${run}:${targetKind}:${targetId}:${label}:${oracleKind}`,
      taskId: task, qaRunId: run,
      outcome: { task_id: task, qa_run_id: run, target_kind: targetKind, target_id: targetId,
        label, oracle_kind: oracleKind, target_phase: targetPhase,
        ...(oracleRef ? { oracle_ref: oracleRef } : {}), ...(reason ? { reason } : {}) } });
    if (result !== 'INSERTED' && result !== 'DUPLICATE') throw new Error('RECORD_FAILED');
    // Сырая ссылка на oracle не выводится: сохраняется только её SHA256.
    console.log(JSON.stringify({ status: 'RECORDED', duplicate: result === 'DUPLICATE', task_id: task,
      qa_run_id: run, target_kind: targetKind, target_id: targetId, label, oracle_kind: oracleKind,
      target_phase: targetPhase }));
  } finally { collector.close(); }
} catch (error) {
  console.error(JSON.stringify({ status: 'FAILED',
    reason: ['INVALID_ARGUMENTS', 'TELEMETRY_UNAVAILABLE', 'RECORD_FAILED'].includes(error.message)
      ? error.message : 'OUTCOME_UNAVAILABLE' }));
  process.exitCode = 1;
}
