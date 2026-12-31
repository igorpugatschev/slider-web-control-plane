// Метрики качества решений по явным меткам qa.outcome.
// Одна ось и один класс считаются отдельно; единого балла и рейтинга нет.
import { createHash } from 'node:crypto';
const MIN_RUNS = 20;
const MIN_TASKS = 5;
const round = (value, digits = 4) => value === null || value === undefined ? null : Math.round(value * 10 ** digits) / 10 ** digits;
const eventTime = row => Date.parse(row.occurred_at || row.observed_at) || 0;

// Wilson-интервал для доли: при малом n точечная оценка без него не публикуется.
function wilson(success, total, z = 1.96) {
  if (!total) return { value: null, lower: null, upper: null, n: 0 };
  const p = success / total, denominator = 1 + z * z / total;
  const center = (p + z * z / (2 * total)) / denominator;
  const half = z * Math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator;
  return { value: round(p), lower: round(Math.max(0, center - half)), upper: round(Math.min(1, center + half)), n: total };
}

function score({ tp, fp, tn, fn }, { complete = true } = {}) {
  const labeled = tp + fp + tn + fn;
  const precision = wilson(tp, tp + fp), recall = wilson(tp, tp + fn);
  // Полная матрица 2x2 есть только у вердикта; для findings и tool errors
  // отрицательная совокупность неизвестна, поэтому specificity/accuracy не выдумываются.
  const specificity = complete ? wilson(tn, tn + fp) : { value: null, lower: null, upper: null, n: 0 };
  return { tp, fp, tn, fn, n: labeled, precision, recall, specificity,
    f1: precision.value !== null && recall.value !== null && precision.value + recall.value > 0
      ? round(2 * precision.value * recall.value / (precision.value + recall.value)) : null,
    accuracy: complete ? wilson(tp + tn, labeled) : null,
    balanced_accuracy: complete && recall.value !== null && specificity.value !== null ? round((recall.value + specificity.value) / 2) : null,
    prevalence: complete && labeled ? round((tp + fn) / labeled) : null };
}

const gate = (n, tasks, minRuns, minTasks) => n >= minRuns && tasks >= minTasks ? 'OK' : 'INSUFFICIENT_DATA';
const distribution = values => {
  values = values.filter(Number.isFinite).sort((a, b) => a - b);
  return { samples: values.length,
    p50: values.length ? values[Math.ceil(values.length * .5) - 1] : null,
    p95: values.length ? values[Math.ceil(values.length * .95) - 1] : null,
    max: values.at(-1) ?? null };
};

// Проверяем границы независимо от наличия receipt: иначе потерянные запуски невидимы.
function collectionHealth(rows, receipts, lookup, byEvent, truncated) {
  const runs = new Map();
  function run(row, hash) {
    const key = JSON.stringify([row.task_id, row.phase, hash]);
    if (!runs.has(key)) runs.set(key, { task_id: row.task_id, phase: row.phase, qa_run_hash: hash, gaps: new Set() });
    return runs.get(key);
  }
  for (const row of rows) {
    if (!row.task_id || !row.phase || !row.qa_run_hash || ['qa.receipt', 'qa.outcome'].includes(row.event_type)) continue;
    const item = run(row, row.qa_run_hash);
    if (row.event_type === 'qa.phase.entered') item.enter = row;
    if (row.event_type === 'qa.phase.exited') item.exit = row;
    if (row.event_type === 'tool.finished' && row.status === 'error') {
      const label = byEvent.get(row.event_id);
      if (!label || label.label === 'UNKNOWN' || label.task !== row.task_id) item.gaps.add('TOOL_OWNER_UNKNOWN');
    }
  }
  for (const row of receipts.values()) {
    if (!['context-review', 'testing', 'stage-regression'].includes(row.phase)) continue;
    const hash = createHash('sha256').update(row.qa_run_id).digest('hex');
    const item = run(row, hash);
    item.receipt = row;
    if (row.qa_run_hash && row.qa_run_hash !== hash) item.gaps.add('RUN_HASH_MISMATCH');
    if (row.phase !== 'testing') continue;
    if (!row.qa_models?.length) item.gaps.add('MODEL_MISSING');
    if (row.qa_coverage?.planned == null || row.qa_coverage?.executed == null) item.gaps.add('COVERAGE_MISSING');
    if (!Array.isArray(row.qa_finding_items) || row.qa_findings_incomplete ||
        row.qa_findings?.confirmed_bugs > (row.qa_finding_items || []).filter(f => f.classification === 'product_bug').length)
      item.gaps.add('FINDINGS_INCOMPLETE');
    const known = (kind, id) => ['CONFIRMED', 'REJECTED'].includes(lookup(row.task_id, row.qa_run_id, kind, id)?.label);
    if (!row.qa_verdict && !['FUNCTIONAL_PASS', 'READY_FOR_MERGE'].includes(row.qa_status)) item.gaps.add('VERDICT_MISSING');
    if (row.qa_verdict && !known('verdict', row.qa_run_id)) item.gaps.add('VERDICT_UNVERIFIED');
    if (row.qa_finding_items?.some(f => !known('finding', f.id))) item.gaps.add('FINDING_UNVERIFIED');
  }
  const issues = [];
  for (const { task_id, phase, qa_run_hash, enter, exit, receipt, gaps } of runs.values()) {
    if (!enter) gaps.add('ENTRY_MISSING');
    if (enter?.qa_late_start) gaps.add('LATE_START');
    if (!exit) gaps.add('EXIT_MISSING');
    else if (!exit.qa_trajectory?.events || exit.qa_trajectory.truncated ||
      !(exit.qa_trajectory.model_steps || exit.qa_trajectory.tool_calls)) gaps.add('TRAJECTORY_INCOMPLETE');
    if (phase === 'testing' && !receipt) gaps.add('RECEIPT_MISSING');
    if (gaps.size) issues.push({ task_id, phase, qa_run_hash, gaps: [...gaps] });
  }
  return { status: !runs.size ? 'NO_DATA' : issues.length || truncated ? 'PARTIAL' : 'COMPLETE',
    truncated, runs: runs.size, incomplete: issues.length, issues: issues.slice(-100) };
}

export function buildMetrics(rows, { minRuns = MIN_RUNS, minTasks = MIN_TASKS, truncated = false } = {}) {
  // Последний receipt на запуск: повторная запись не создаёт вторую выборку.
  const receipts = new Map();
  for (const row of rows) {
    if (row.event_type !== 'qa.receipt' || row.qa_receipt_source !== 'explicit_controller') continue;
    if (!row.task_id || !row.qa_run_id) continue;
    const key = JSON.stringify([row.task_id, row.phase, row.qa_run_id]);
    if (!receipts.has(key) || eventTime(row) >= eventTime(receipts.get(key))) receipts.set(key, row);
  }
  // Метки группируются по цели; конфликт разных меток не разрешается молча.
  const groups = new Map();
  for (const row of rows) {
    if (row.event_type !== 'qa.outcome') continue;
    if (!row.task_id || !row.qa_run_id || !row.qa_target_kind || !row.qa_target_id || !row.qa_label) continue;
    const key = JSON.stringify([row.task_id, row.qa_run_id, row.qa_target_kind, row.qa_target_id]);
    const group = groups.get(key) || { labels: new Map(), oracleKinds: new Set(), targetPhase: row.qa_target_phase || 'testing' };
    group.labels.set(row.qa_label, (group.labels.get(row.qa_label) || 0) + 1);
    if (row.qa_oracle_kind) group.oracleKinds.add(row.qa_oracle_kind);
    groups.set(key, group);
  }
  const resolved = [], conflicts = [];
  for (const [key, group] of groups) {
    const [task, run, kind, target] = JSON.parse(key), labels = [...group.labels.keys()];
    if (labels.length > 1) { conflicts.push({ task_id: task, target_kind: kind, target_id: target, labels }); continue; }
    resolved.push({ task, run, kind, target, label: labels[0],
      oracle_kind: [...group.oracleKinds][0] ?? null, target_phase: group.targetPhase });
  }
  const byTarget = new Map(resolved.map(item => [JSON.stringify([item.task, item.run, item.kind, item.target]), item]));
  const lookup = (task, run, kind, target) => byTarget.get(JSON.stringify([task, run, kind, target])) || null;
  const byEvent = new Map(resolved.filter(item => item.kind === 'tool_error').map(item => [item.target, item]));

  // Вердикт testing: положительный класс FAIL, истина — подтверждение дефекта.
  const verdict = { tp: 0, fp: 0, tn: 0, fn: 0 }, verdictTasks = new Set();
  const phaseStatuses = { testing: {}, 'stage-regression': {} };
  for (const row of receipts.values()) {
    const counts = phaseStatuses[row.phase];
    if (counts && row.qa_status) counts[row.qa_status] = (counts[row.qa_status] || 0) + 1;
  }
  const verdictReceipts = [...receipts.values()].filter(row => row.phase === 'testing' && ['PASS', 'FAIL'].includes(row.qa_verdict)
    && row.qa_status === row.qa_verdict && (!row.qa_run_hash || row.qa_run_hash === createHash('sha256').update(row.qa_run_id).digest('hex')));
  for (const receipt of verdictReceipts) {
    const label = lookup(receipt.task_id, receipt.qa_run_id, 'verdict', receipt.qa_run_id);
    if (!label || label.label === 'UNKNOWN' || label.target_phase !== 'testing') continue;
    const predicted = receipt.qa_verdict === 'FAIL', actual = label.label === 'CONFIRMED';
    if (predicted && actual) verdict.tp++;
    else if (predicted) verdict.fp++;
    else if (actual) verdict.fn++;
    else verdict.tn++;
    verdictTasks.add(receipt.task_id);
  }

  // Заявленные findings: TP/FP по меткам; подтверждённый не заявленный дефект — FN.
  const claimed = new Map();
  for (const receipt of receipts.values()) {
    for (const item of receipt.qa_finding_items || []) {
      if (item?.id) claimed.set(JSON.stringify([receipt.task_id, receipt.qa_run_id, item.id]), receipt);
    }
  }
  let foundTp = 0, foundFp = 0;
  const findingTasks = new Set();
  for (const [key, receipt] of claimed) {
    const [task, run, id] = JSON.parse(key), label = lookup(task, run, 'finding', id);
    if (!label || label.label === 'UNKNOWN') continue;
    if (label.label === 'CONFIRMED') foundTp++; else foundFp++;
    findingTasks.add(task);
  }
  let foundFn = 0;
  for (const item of resolved) {
    if (item.kind !== 'finding' || item.label !== 'CONFIRMED') continue;
    if (!claimed.has(JSON.stringify([item.task, item.run, item.target]))) { foundFn++; findingTasks.add(item.task); }
  }

  // Ошибки инструментов: истина — независимая классификация владельца, не stage.
  const errorEvents = rows.filter(row => row.event_type === 'tool.finished' && row.status === 'error');
  let toolConfirmed = 0, toolRejected = 0;
  const toolTasks = new Set();
  for (const event of errorEvents) {
    const label = event.event_id ? byEvent.get(event.event_id) : null;
    if (!label || label.label === 'UNKNOWN') continue;
    if (label.label === 'CONFIRMED') toolConfirmed++; else toolRejected++;
    if (event.task_id) toolTasks.add(event.task_id);
  }

  // Модель: первый ID receipt-а считается основной; иначе unknown.
  const models = new Map();
  for (const receipt of verdictReceipts) {
    const model = Array.isArray(receipt.qa_models) && receipt.qa_models[0] ? String(receipt.qa_models[0]).slice(0, 8) : 'unknown';
    const entry = models.get(model) || { model, runs: 0, tasks: new Set(), verdict: { tp: 0, fp: 0, tn: 0, fn: 0 } };
    entry.runs++; entry.tasks.add(receipt.task_id);
    const label = lookup(receipt.task_id, receipt.qa_run_id, 'verdict', receipt.qa_run_id);
    if (label && label.label !== 'UNKNOWN' && label.target_phase === 'testing') {
      const predicted = receipt.qa_verdict === 'FAIL', actual = label.label === 'CONFIRMED';
      if (predicted && actual) entry.verdict.tp++;
      else if (predicted) entry.verdict.fp++;
      else if (actual) entry.verdict.fn++;
      else entry.verdict.tn++;
    }
    models.set(model, entry);
  }
  const byModel = [...models.values()].sort((a, b) => b.runs - a.runs).slice(0, 20).map(entry => {
    const result = score(entry.verdict);
    return { model: entry.model, runs: entry.runs, tasks: entry.tasks.size, verdict: result,
      status: gate(result.n, entry.tasks.size, minRuns, minTasks) };
  });

  // Траектория: компактный снимок qa.phase.exited, без чтения raw-событий.
  const exits = new Map();
  for (const row of rows) {
    if (row.event_type !== 'qa.phase.exited' || !row.qa_trajectory) continue;
    const key = JSON.stringify([row.task_id, row.phase, row.qa_run_hash]);
    if (!exits.has(key) || eventTime(row) >= eventTime(exits.get(key))) exits.set(key, row);
  }
  const processByPhase = ['context-review', 'testing', 'stage-regression', 'unknown'].map(phase => {
    const items = [...exits.values()].filter(row => (row.phase || 'unknown') === phase);
    const field = name => distribution(items.map(row => row.qa_trajectory[name]));
    return { phase, runs: items.length,
      events: field('events'), tool_calls: field('tool_calls'), tool_errors: field('tool_errors'),
      retries: field('retries'), model_steps: field('model_steps'), window_ms: field('window_ms'),
      tokens_input: distribution(items.map(row => row.qa_trajectory.tokens?.input)),
      tokens_output: distribution(items.map(row => row.qa_trajectory.tokens?.output)),
      status: items.length >= minRuns ? 'OK' : 'INSUFFICIENT_DATA' };
  });
  const calls = new Map();
  for (const row of rows) {
    if (row.event_type !== 'tool.finished') continue;
    const phase = row.phase || 'unknown';
    const entry = calls.get(phase) || { phase, completed: 0, error: 0, unknown: 0 };
    if (row.status === 'error') entry.error++; else if (row.status === 'unknown') entry.unknown++; else entry.completed++;
    calls.set(phase, entry);
  }
  const toolErrorRate = [...calls.values()].map(entry => {
    const measured = entry.completed + entry.error;
    return { ...entry, measured, error_rate: measured ? round(entry.error / measured) : null,
      unknown_share: measured + entry.unknown ? round(entry.unknown / (measured + entry.unknown)) : null };
  });

  const verdictScore = score(verdict), verdictStatus = gate(verdictScore.n, verdictTasks.size, minRuns, minTasks);
  const findingScore = score({ tp: foundTp, fp: foundFp, tn: 0, fn: foundFn }, { complete: false });
  const findingStatus = gate(foundTp + foundFp, findingTasks.size, minRuns, minTasks);
  const toolScore = score({ tp: toolConfirmed, fp: toolRejected, tn: 0, fn: 0 }, { complete: false });
  const toolStatus = gate(toolConfirmed + toolRejected, toolTasks.size, minRuns, minTasks);
  const statuses = [verdictStatus, findingStatus, toolStatus];
  return { schema_version: 1,
    status: statuses.every(item => item === 'OK') ? 'OK' : statuses.includes('OK') ? 'PARTIAL' : 'INSUFFICIENT_DATA',
    collection: collectionHealth(rows, receipts, lookup, byEvent, truncated),
    phase_statuses: phaseStatuses,
    thresholds: { min_runs: minRuns, min_tasks: minTasks },
    oracle: { groups: groups.size, resolved: resolved.length,
      unknown: resolved.filter(item => item.label === 'UNKNOWN').length,
      conflicts: { count: conflicts.length, items: conflicts.slice(0, 10) },
      by_kind: Object.fromEntries(['finding', 'verdict', 'tool_error'].map(kind => [kind, resolved.filter(item => item.kind === kind).length])) },
    classes: {
      verdict: { status: verdictStatus, tasks: verdictTasks.size,
        coverage: { labeled: verdictScore.n, candidates: verdictReceipts.length }, ...verdictScore },
      finding: { status: findingStatus, tasks: findingTasks.size,
        coverage: { claimed: claimed.size, labeled: foundTp + foundFp,
          confirmed_unclaimed: foundFn },
        ...findingScore,
        recall: { status: 'INSUFFICIENT_DATA', reason: 'ORACLE_SWEEP_NOT_PROVEN', lower_bound: foundTp + foundFn ? round(foundTp / (foundTp + foundFn)) : null } },
      tool_error: { status: toolStatus, tasks: toolTasks.size,
        coverage: { labeled: toolConfirmed + toolRejected, errors: errorEvents.length },
        ...toolScore,
        recall: { status: 'INSUFFICIENT_DATA', reason: 'ERROR_OWNER_SWEEP_NOT_PROVEN' } },
    },
    by_model: byModel,
    process: { by_phase: processByPhase, tool_error_rate_by_phase: toolErrorRate },
    limitations: ['LABELS_REQUIRE_EXPLICIT_QA_OUTCOME', 'STAGE_REGRESSION_IS_NOT_FULLY_INDEPENDENT',
      'FAIL_CASES_MAY_LACK_STAGE_LABEL', 'FINDING_AND_TOOL_RECALL_NEED_ORACLE_SWEEP',
      'CODEX_EXCLUDED_BY_OPENCODE_ONLY_SLICE', 'CONFLICTING_LABELS_ARE_EXCLUDED',
      'NO_AGGREGATE_SCORE_OR_MODEL_RANKING', 'RETENTION_MAY_DROP_RAW_EVENTS'] };
}
