// Явные агрегаты Controller: отсутствие наблюдения не означает нулевую задержку.
const TIMING = ['preparation_ms', 'selection_ms', 'execution_ms', 'retry_ms', 'report_ms', 'automation_ms', 'analysis_ms',
  'wait_deploy_ms', 'wait_user_ms', 'wait_fix_ms', 'tool_recovery_ms', 'rework_ms'];
const SELECTION = ['eligible', 'selected', 'executed', 'mapping_age_ms', 'missed_tests'];
const count = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
const timestamp = value => Number.isSafeInteger(value) && value > 0 && value <= 8640000000000000 ? value : null;
const pick = (value, fields) => Object.fromEntries(fields.filter(key => count(value?.[key]) !== null).map(key => [key, value[key]]));

function normalizeFlow(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const ready = timestamp(input.ready_at), started = timestamp(input.started_at), finished = timestamp(input.finished_at);
  if ((ready && started && ready > started) || (started && finished && started > finished)
    || (ready && finished && ready > finished)) throw new Error('QA_FLOW_ORDER');
  const timing = pick(input.timing, TIMING), selection = pick(input.selection, SELECTION);
  // Категории взаимоисключающие, а не CPU-время конкурентных исполнителей.
  if (Object.keys(timing).length && (!started || !finished
    || Object.values(timing).reduce((sum, value) => sum + value, 0) > finished - started)) throw new Error('QA_FLOW_TIMING');
  if ((selection.selected != null && selection.eligible != null && selection.selected > selection.eligible)
    || (selection.executed != null && selection.selected != null && selection.executed > selection.selected)) throw new Error('QA_FLOW_SELECTION');
  return { ready_at: ready, started_at: started, finished_at: finished, timing, selection,
    full_run: typeof input.full_run === 'boolean' ? input.full_run : null };
}

const STAGE_LIMITS = { preparation_ms: 120000, selection_ms: 120000, execution_ms: 600000,
  analysis_and_report_ms: 180000, elapsed_ms: 1020000 };

function stageTarget(flow, elapsed_ms) {
  const t = flow?.timing ?? {};
  const values = { ...t, elapsed_ms, analysis_and_report_ms: t.analysis_ms + t.report_ms };
  const exceeded = Object.keys(STAGE_LIMITS).filter(k => values[k] > STAGE_LIMITS[k]);
  const missing = ['preparation_ms', 'selection_ms', 'execution_ms', 'retry_ms', 'analysis_ms',
    'wait_user_ms', 'report_ms'].filter(k => t[k] == null);
  const accounted = Object.values(t).reduce((a, b) => a + b, 0);
  if (elapsed_ms !== accounted) missing.push('wall_time');
  if (flow?.full_run !== true) missing.push('full_run');
  return { status: exceeded.length ? 'OVER_TARGET' : missing.length ? 'INCOMPLETE' : 'WITHIN_TARGET',
    exceeded, missing };
}

function summarizeFlow(rows, { truncated = false } = {}) {
  const unique = new Map();
  for (const row of rows.filter(row => row.event_type === 'qa.receipt' && row.qa_receipt_source === 'explicit_controller')) {
    if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(row.qa_run_id || '') || !/^[1-9][0-9]{0,11}$/.test(row.task_id || '')) continue;
    const key = JSON.stringify([row.client, row.task_id, row.phase, row.qa_run_id]);
    if (!unique.has(key) || (row.observed_at || '') > (unique.get(key).observed_at || '')) unique.set(key, row);
  }
  const runs = [...unique.values()].map(row => {
    let flow = null;
    try { flow = normalizeFlow(row.qa_flow); } catch { /* Повреждённое наблюдение не становится нулём. */ }
    const elapsed = flow?.started_at && flow?.finished_at ? flow.finished_at - flow.started_at : null;
    const terminal = ['testing', 'stage-regression'].includes(row.phase) && ['PASS', 'FAIL'].includes(row.qa_status);
    return { task_id: row.task_id, phase: row.phase, qa_run_id: row.qa_run_id, status: row.qa_status,
      queue_ms: flow?.ready_at && flow?.started_at ? flow.started_at - flow.ready_at : null,
      elapsed_ms: elapsed,
      ...(row.phase === 'stage-regression' ? { stage_target: stageTarget(flow, elapsed) } : {}),
      time_to_verdict_ms: terminal && flow?.ready_at && flow?.finished_at ? flow.finished_at - flow.ready_at : null,
      unaccounted_ms: elapsed !== null && Object.keys(flow.timing).length ? elapsed - Object.values(flow.timing).reduce((a, b) => a + b, 0) : elapsed,
      timing: flow?.timing || {}, selection: flow?.selection || {}, full_run: flow?.full_run ?? null,
      retries: pick(row.qa_retries, ['technical', 'methodological']) };
  });
  const distribution = values => {
    values = values.filter(value => value !== null).sort((a, b) => a - b);
    return { samples: values.length, p50_ms: values.length ? values[Math.ceil(values.length * .5) - 1] : null,
      p95_ms: values.length ? values[Math.ceil(values.length * .95) - 1] : null };
  };
  return { completeness: truncated ? 'TRUNCATED' : runs.length ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
    stage_limits_ms: STAGE_LIMITS, runs_total: runs.length, runs, queue: distribution(runs.map(run => run.queue_ms)),
    time_to_verdict: distribution(runs.map(run => run.time_to_verdict_ms)),
    timing: Object.fromEntries(TIMING.map(key => [key, distribution(runs.map(run => run.timing[key] ?? null))])),
    semantics: 'explicit_exclusive_wall_time_not_tool_duration_or_acceptance',
    scope: 'receipt_window_not_full_backlog_or_task_throughput' };
}

module.exports = { normalizeFlow, summarizeFlow };
