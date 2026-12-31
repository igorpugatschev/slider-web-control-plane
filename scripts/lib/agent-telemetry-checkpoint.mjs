import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import path from 'node:path';
import core from './agent-telemetry.cjs';

function context(action, args) {
  const root = path.resolve(import.meta.dirname, '../..');
  const json = execFileSync('./.venv/bin/python', ['scripts/slider_context_client.py'], {
    cwd: root, input: JSON.stringify({ action, args }), encoding: 'utf8',
    timeout: 5000, maxBuffer: 8 * 1024 * 1024, stdio: ['pipe', 'pipe', 'pipe'],
  });
  return JSON.parse(json).result;
}

export function checkpointReceipt(stage, task, phase, run) {
  const c = stage?.checkpoint;
  if (!c || stage.status !== 'COMPLETED' || stage.phase !== phase || String(c.task_id) !== task ||
      (c.telemetry_run || c.qa_run_id || stage.id) !== run || (c.phase && c.phase !== phase) ||
      (c.qa_run_id && c.qa_run_id !== run)) return null;
  const status = phase === 'stage-regression' ? c.stage_regression?.status ?? c.product_verdict : c.product_verdict;
  if (!['PASS', 'FAIL', 'BLOCKED', 'WAITING', 'NOT_APPLICABLE'].includes(status) &&
      !(phase === 'testing' && ['FUNCTIONAL_PASS', 'READY_FOR_MERGE'].includes(status))) return null;
  const checks = Object.keys(c.regression_package?.checks || {});
  const coverage = checks.length && c.results_by_check ? {
    planned: checks.length, executed: checks.filter(key => c.results_by_check[key]?.revision_id).length,
  } : c.coverage;
  const defects = c.confirmed_defects ?? c.defects;
  const findings = { ...c.findings };
  if (!findings.items && Array.isArray(defects)) {
    findings.confirmed_bugs = defects.length;
    findings.items = defects.map(d => {
      const revision = d?.failure_revision_id ?? (defects.length === 1 ? c.failure_revision_id : null);
      return { id: d?.id || (Number.isSafeInteger(revision) ? `revision-${revision}` : null),
        classification: 'product_bug', severity: d?.severity, evidence_ref: revision };
    }).filter(d => d.id);
  }
  return { task_id: task, phase, qa_run_id: run, status, coverage, findings, flow: c.qa_flow, evidence_refs: [stage.id] };
}

export function recordCheckpoint(collector, { state, task, phase, run, session, stageId, read = context }) {
  const hash = createHash('sha256').update(run).digest('hex');
  const db = core.database(path.join(state, 'events.sqlite3'), true);
  let prior, exitedAt;
  const models = new Set();
  try {
    const rows = db.prepare(`SELECT payload,event_type,observed_at FROM events WHERE client='opencode'
      AND event_type IN ('qa.receipt','model.started','model.finished','qa.phase.exited')
      AND json_extract(payload,'$.qa_run_hash')=? ORDER BY observed_at,rowid`).all(hash);
    for (const row of rows) {
      const value = JSON.parse(row.payload);
      if (value.task_id !== task || value.phase !== phase) continue;
      if (row.event_type === 'qa.phase.exited') exitedAt = Date.parse(row.observed_at);
      else if (row.event_type === 'qa.receipt') prior = value;
      else if (value.model_id) models.add(value.model_id);
    }
  } finally { db.close(); }
  if (prior && !['WAITING', 'BLOCKED'].includes(prior.qa_status)) return 'ALREADY_RECORDED';
  const stages = read('list_stages', { scope_id: `task:slider-ai:${task}`, limit: 100 }).items
    .filter(s => s.phase === phase && s.status === 'COMPLETED' && (!stageId || s.id === stageId));
  const candidates = stages.some(s => s.id === run) ? stages.filter(s => s.id === run) : stages;
  const matches = candidates.map(s => checkpointReceipt(read('get_stage', { run_id: s.id }), task, phase, run)).filter(Boolean);
  if (matches.length !== 1) return matches.length ? 'AMBIGUOUS_CHECKPOINT' : 'NO_COMPLETED_CHECKPOINT';
  const receipt = matches[0];
  receipt.coverage ??= prior?.qa_coverage;
  return collector.record({ type: 'qa.receipt', sessionID: session, receiptSource: 'explicit_controller', occurredAt: exitedAt,
    sourceID: `qa-checkpoint:${task}:${phase}:${hash}:${receipt.status}`, receipt,
    observedModels: prior?.qa_models?.length ? prior.qa_models : [...models] });
}
