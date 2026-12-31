// Производные выводы: исходные события v1/v2 остаются неизменными.
import { analyzePolicy } from './agent-telemetry-policy.mjs';
import { buildMetrics } from './agent-telemetry-metrics.mjs';
import qaFlow from './agent-telemetry-qa-flow.cjs';
const quantile = (values, p) => values.length ? values[Math.min(values.length - 1, Math.ceil(values.length * p) - 1)] : null;
const pairKey = row => JSON.stringify([row.client, row.session_id, row.call_id]);

export function analyze(rows, { truncated = false, baselines = [], segmentCap = 8 } = {}) {
  const starts = new Map(), ends = [], skills = [], snapshots = new Map(), baseline = new Map();
  const qaReceipts = [...new Map(rows.filter(row => row.event_type === 'qa.receipt')
    .map(row => [JSON.stringify([row.client, row.task_id, row.phase, row.qa_run_id]), row])).values()];
  const counts = {}, intervals = [], annotations = [];
  for (const row of baselines) baseline.set(row.session_id, row);
  let labelConflicts = 0, derivedNames = 0, orphanEnds = 0;
  for (const row of rows) {
    counts[row.event_type] = (counts[row.event_type] || 0) + 1;
    if (row.event_type === 'tool.started' && row.session_id && row.call_id) starts.set(pairKey(row), row);
    if (row.event_type === 'tool.finished') {
      const start = row.session_id && row.call_id ? starts.get(pairKey(row)) : null;
      if (!start) orphanEnds++;
      const conflict = !!start && start.tool !== row.tool;
      if (conflict || row.tool_name_conflict) labelConflicts++;
      if (conflict) derivedNames++;
      ends.push({ ...row, derived_tool: start?.tool || row.tool || 'unknown', matched: !!start });
      const end = Date.parse(row.observed_at);
      if (Number.isFinite(row.duration_ms) && row.duration_source === 'observer_hook_interval' && Number.isFinite(end)) intervals.push([end - row.duration_ms, end]);
    }
    if (row.event_type === 'skill.loaded') skills.push(row);
    if (row.event_type === 'usage.snapshot') snapshots.set(row.session_id, row);
  }
  const toolGroups = new Map();
  for (const row of ends) {
    const key = row.derived_tool;
    if (!toolGroups.has(key)) toolGroups.set(key, { tool: key, count: 0, errors: 0, intervals: [] });
    const group = toolGroups.get(key); group.count++; group.errors += row.status === 'error' ? 1 : 0;
    if (row.duration_source === 'observer_hook_interval' && Number.isFinite(row.duration_ms)) group.intervals.push(row.duration_ms);
  }
  let occupied = 0, left = null, right = null;
  for (const [start, end] of intervals.sort((a, b) => a[0] - b[0])) {
    if (left === null) { left = start; right = end; }
    else if (start <= right) right = Math.max(right, end);
    else { occupied += right - left; left = start; right = end; }
  }
  if (left !== null) occupied += right - left;
  const usage = [...snapshots.values()].map(latest => {
    const previous = baseline.get(latest.session_id);
    const delta = (current, old) => Number.isFinite(current) && Number.isFinite(old) && current >= old ? current - old : null;
    return { session_id: latest.session_id, reported_lifetime_cost_usd: latest.cost_usd ?? null,
      window_cost_delta_usd: delta(latest.cost_usd, previous?.cost_usd),
      reported_lifetime_tokens: latest.tokens,
      window_token_deltas: Object.fromEntries(['input', 'output', 'reasoning', 'cache_read', 'cache_write'].map(k => [k, delta(latest.tokens?.[k], previous?.tokens?.[k])])),
      coverage: previous ? 'boundary_snapshots_not_invoice' : 'baseline_missing',
      cost_source: 'client_reported_not_invoice' };
  });
  const reads = rows.filter(r => r.event_type === 'context.read');
  // Связываем только доказанный message ID внутри клиента/сессии.
  const modelStarts = new Map(), streams = new Map(), modelSteps = [], retryBackoff = [], stepUsage = [];
  const modelKey = row => JSON.stringify([row.client, row.session_id, row.message_id]);
  const eventTime = row => Date.parse(row.occurred_at || row.observed_at);
  for (const row of rows) {
    if (!row.message_id || !row.session_id) continue;
    const key = modelKey(row), at = eventTime(row);
    if (row.event_type === 'model.started') { modelStarts.set(key, row); streams.delete(key); }
    if (row.event_type === 'model.streamed' && !streams.has(key)) streams.set(key, at);
    if (['model.finished', 'model.failed'].includes(row.event_type)) {
      const start = modelStarts.get(key), from = start?.started_at ?? (start ? eventTime(start) : NaN);
      const elapsed = until => Number.isFinite(from) && Number.isFinite(until) && until >= from ? until - from : null;
      modelSteps.push({ event_id: row.event_id, session_id: row.session_id, message_id: row.message_id,
        interval_ms: elapsed(at), first_stream_ms: elapsed(streams.get(key)),
        semantics: 'model_step_includes_tools_and_retry_not_pure_inference', failed: row.event_type === 'model.failed' });
      stepUsage.push({ event_id: row.event_id, session_id: row.session_id, message_id: row.message_id,
        model_id: row.model_id ?? start?.model_id ?? null, provider_id: row.provider_id ?? start?.provider_id ?? null,
        cost_usd: row.cost_usd ?? null, tokens: row.tokens ?? null, additive_to_snapshot: false });
      modelStarts.delete(key); streams.delete(key);
    }
    if (row.event_type === 'retry.scheduled') retryBackoff.push({ event_id: row.event_id,
      attempt: row.attempt ?? null, scheduled_wait_ms: Number.isFinite(row.retry_at) && Number.isFinite(at) && row.retry_at >= at ? row.retry_at - at : null,
      semantics: 'scheduled_not_actual_wait' });
  }
  // Оба существующих писателя хэшируют один и тот же additionalContext.
  // Связь допустима только в пределах client/session/source_id, не по счётчикам.
  const recommendations = new Map();
  const recommendationKey = row => JSON.stringify([row.client, row.session_id, row.source_id]);
  for (const row of rows) if (row.event_type === 'router.emitted' && row.source_id) {
    const key = recommendationKey(row), skills = [...(row.skills || [])].sort();
    const previous = recommendations.get(key);
    recommendations.set(key, { skills, ambiguous: !!previous && (previous.ambiguous || JSON.stringify(previous.skills) !== JSON.stringify(skills)) });
  }
  const deliveries = rows.filter(r => r.event_type === 'router.delivered');
  const linkedDeliveries = deliveries.map(row => recommendations.get(recommendationKey(row))).filter(r => r && !r.ambiguous);
  const readGroups = new Map();
  for (const row of reads) {
    if (!row.source_id || !row.context_version) continue;
    const key = JSON.stringify([row.client, row.session_id, row.source_id, row.context_version, row.version_scope ?? null, row.offset ?? null, row.limit ?? null]);
    if (!readGroups.has(key)) readGroups.set(key, []);
    readGroups.get(key).push(row.event_id);
  }
  for (const ids of readGroups.values()) if (ids.length > 1) annotations.push({ classification: 'review_candidate',
    reason: 'repeated_observed_source_version_range_not_proven_waste', event_ids: ids.slice(0, 20), count: ids.length });
  const seenCapabilities = types => types.some(t => counts[t]) ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED';
  // Цепочки работ: задача сессии и последовательность промптов/навыков между сообщениями.
  // Имена — из реестров телеметрии; текст промптов и сообщений недоступен по построению.
  const bySession = new Map();
  for (const row of rows) {
    if (!row.session_id || row.event_type === 'qa.outcome') continue;
    if (!bySession.has(row.session_id)) bySession.set(row.session_id, []);
    bySession.get(row.session_id).push(row);
  }
  const chainSessions = [];
  for (const [session_id, sessionRows] of bySession) {
    // Исторический receipt не меняет задачу и вердикт последней привязки сессии.
    const active = sessionRows.findLast(row => row.event_type !== 'qa.receipt' && row.qa_run_hash);
    const items = sessionRows.filter(row => row.event_type !== 'qa.receipt' || !active ||
      (row.task_id === active.task_id && row.phase === active.phase && row.qa_run_hash === active.qa_run_hash));
    let explicit = null, branch = null, fallback = null, lastTitle = null, qaRun = null;
    let qaStatus = null, qaPhase = null, qaEvidenceRefCount = 0, qaActiveSkill = null, qaPromptRefs = [];
    for (const row of items) {
      if (row.session_title) lastTitle = row.session_title;
      if (row.qa_run_id) {
        qaRun = row.qa_run_id;
        // Verdict/fаза receipt-а связываются с той же попыткой (qa_run_id),
        // что и сама цепочка; без явного controller-receipt поля остаются null.
        if (row.qa_receipt_source === 'explicit_controller') {
          qaStatus = row.qa_status ?? null;
          qaPhase = row.phase ?? null;
          qaEvidenceRefCount = Array.isArray(row.qa_evidence_refs) ? row.qa_evidence_refs.length : 0;
          qaActiveSkill = row.qa_active_skill || qaActiveSkill;
          qaPromptRefs = Array.isArray(row.qa_prompt_refs) && row.qa_prompt_refs.length ? row.qa_prompt_refs : qaPromptRefs;
        }
      }
      if (!row.task_id) continue;
      if (row.binding_source === 'explicit_controller') explicit = row.task_id;
      else if (row.binding_source === 'branch_derived') branch = row.task_id;
      else if (row.binding_source === 'path_derived') fallback = row.task_id;
    }
    const task_id = explicit || branch || fallback;
    const task_source = explicit ? 'explicit_controller' : branch ? 'branch_derived' : fallback ? 'path_derived' : null;
    const segments = [];
    let current = null, activePrompt = null, activeSkill = null;
    for (const row of items) {
      if (row.event_type === 'user.message') {
        current = { started_at: row.observed_at, active_prompt: activePrompt, active_skill: activeSkill, prompt_refs: [],
          skills: [], tools: {}, results: { ok: 0, error: 0 }, handoffs: [] };
        segments.push(current);
      }
      if (!current) continue;
      if (row.prompt_ref) {
        if (!current.prompt_refs.includes(row.prompt_ref)) current.prompt_refs.push(row.prompt_ref);
        activePrompt = row.prompt_ref;
        current.active_prompt = activePrompt;
      }
      if (row.event_type === 'skill.loaded' && row.skill && !current.skills.includes(row.skill)) current.skills.push(row.skill);
      if (row.event_type === 'context.read' && row.skill_ref && !current.skills.includes(row.skill_ref)) current.skills.push(row.skill_ref);
      if (current.skills.length) activeSkill = current.skills.at(-1);
      if (current.skills.length) current.active_skill = activeSkill;
      if (row.qa_run_id && row.qa_receipt_source === 'explicit_controller') {
        if (row.qa_active_skill) {
          activeSkill = row.qa_active_skill;
          current.active_skill = activeSkill;
          if (!current.skills.includes(activeSkill)) current.skills.push(activeSkill);
        }
        for (const ref of row.qa_prompt_refs || []) if (!current.prompt_refs.includes(ref)) current.prompt_refs.push(ref);
        if (Array.isArray(row.qa_prompt_refs) && row.qa_prompt_refs.length) {
          activePrompt = row.qa_prompt_refs[0];
          current.active_prompt = activePrompt;
        }
      }
      if (row.event_type === 'tool.finished') {
        const tool = row.derived_tool || row.tool || 'unknown';
        current.tools[tool] = (current.tools[tool] || 0) + 1;
        if (row.status === 'error') current.results.error++; else current.results.ok++;
        if ((tool === 'task' || tool === 'subagent') && !current.handoffs.includes(tool)) current.handoffs.push(tool);
      }
    }
    chainSessions.push({ session_id, task_id, task_source, qa_run_id: qaRun, qa_status: qaStatus, qa_phase: qaPhase,
      qa_evidence_ref_count: qaEvidenceRefCount, qa_active_skill: qaActiveSkill, qa_prompt_refs: qaPromptRefs, title: lastTitle,
      segments: segments.slice(-segmentCap), segments_total: segments.length, last_activity: items.at(-1)?.observed_at || null });
  }
  chainSessions.sort((a, b) => (a.last_activity ?? '') < (b.last_activity ?? '') ? 1 : -1);
  return {
    completeness: truncated ? 'TRUNCATED' : 'NOT_VERIFIED', event_count: rows.length,
    window: { first: rows[0]?.observed_at || null, last: rows.at(-1)?.observed_at || null }, counts,
    integrity: { starts: counts['tool.started'] || 0, finishes: ends.length, matched_pairs: ends.length - orphanEnds,
      orphan_finishes: orphanEnds, name_conflicts: labelConflicts, derived_names: derivedNames,
      unnamed_skills: skills.filter(r => !r.skill).length,
      client_versions: [...new Set(rows.map(r => r.client_version).filter(Boolean))] },
    capabilities: { tools: seenCapabilities(['tool.started', 'tool.finished']), context: seenCapabilities(['context.read']),
      compaction: seenCapabilities(['session.compacted', 'compaction.started', 'compaction.failed']),
      usage: seenCapabilities(['usage.snapshot']), permissions: seenCapabilities(['permission.evaluated', 'permission.asked', 'permission.replied']),
      nested_mcp: 'NOT_VERIFIED', final_permission_deny: 'NOT_OBSERVABLE_BY_PERMISSION_HOOK',
      task_phase_binding: rows.some(r => r.task_id && r.binding_source === 'explicit_controller') ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
      qa_receipts: qaReceipts.length ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
      task_branch: rows.some(r => r.binding_source === 'branch_derived') ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
      prompt_refs: rows.some(r => r.prompt_ref) ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
      work_chains: seenCapabilities(['user.message', 'session.context']),
      context_versions: reads.some(r => r.context_version) ? 'OBSERVED_PARTIAL' : 'UNAVAILABLE' },
    goals: {
      qa_flow: qaFlow.summarizeFlow(rows, { truncated }),
      qa: { receipts: qaReceipts.map(row => ({ qa_run_id: row.qa_run_id, task_id: row.task_id, phase: row.phase, status: row.qa_status,
        candidate: row.qa_candidate || {}, environment: row.qa_environment || {}, coverage: row.qa_coverage || {}, findings: row.qa_findings || {},
        oracle_sources: row.qa_oracle_sources || [], developer_tests: row.qa_developer_tests || {}, interventions: row.qa_interventions || {},
        retries: row.qa_retries || {}, skill_effects: row.qa_skill_effects || [], evidence_ref_count: (row.qa_evidence_refs || []).length,
        active_skill: row.qa_active_skill || null, prompt_refs: row.qa_prompt_refs || [],
        started_at: row.qa_started_at || null, finished_at: row.qa_finished_at || null })),
        runs_total: qaReceipts.length, statuses: Object.fromEntries([...new Set(qaReceipts.map(row => row.qa_status).filter(Boolean))].map(status => [status, qaReceipts.filter(row => row.qa_status === status).length])),
        attribution: qaReceipts.length ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
        semantics: 'explicit_controller_receipts_only_not_inferred_from_tool_calls' },
      debugging: { error_calls: ends.filter(r => r.status === 'error').length,
        classified_errors: ends.filter(r => r.status === 'error' && r.error_category && r.error_category !== 'unknown').length,
        retries: counts['retry.scheduled'] || 0, review_candidates: annotations,
        hallucination_verdict: 'INDEPENDENT_REVIEW_REQUIRED', usefulness_verdict: 'INDEPENDENT_REVIEW_REQUIRED' },
      latency: { semantics: 'observer_intervals_not_execution_or_wasted_time',
        model_steps: modelSteps, retry_backoff: retryBackoff,
        reconstructed_interval_union_ms: intervals.length ? Math.round(occupied * 100) / 100 : null,
        critical_path_ms: null, tools: [...toolGroups.values()].map(g => {
          g.intervals.sort((a, b) => a - b);
          return { tool: g.tool, count: g.count, errors: g.errors, measured: g.intervals.length,
            median_ms: quantile(g.intervals, .5), p95_ms: quantile(g.intervals, .95), max_ms: g.intervals.at(-1) ?? null };
        }) },
      cost: { snapshots: usage, auxiliary_events_not_added: counts['usage.auxiliary'] || 0,
        step_events_not_added: (counts['model.finished'] || 0) + (counts['model.failed'] || 0),
        step_observations: stepUsage,
        token_total: null, billed_cost_usd: null, tariff_estimate_usd: null,
        caveat: 'latest_cumulative_snapshot_only_fields_not_additive_no_billing_evidence' },
      policy: analyzePolicy(rows, { truncated }),
    },
    recommendations: { delivered: deliveries.length, linked_by_source: linkedDeliveries.length,
      unmatched_or_ambiguous: deliveries.length - linkedDeliveries.length,
      linkage: 'client_session_source_hash_not_application' },
    skills: [...new Set([...skills.map(r => r.skill),
      ...rows.filter(r => r.skill_ref).map(r => r.skill_ref),
      ...rows.filter(r => r.event_type === 'router.emitted').flatMap(r => r.skills || [])].filter(Boolean))].map(skill => ({ skill,
      loaded: skills.filter(r => r.skill === skill).length + rows.filter(r => r.skill_ref === skill).length,
      emitted: rows.filter(r => r.event_type === 'router.emitted' && r.skills?.includes(skill)).length,
      delivered: linkedDeliveries.filter(r => r.skills.includes(skill)).length,
      applied: null })),
    metrics: buildMetrics(rows, { truncated }),
    chains: { sessions: chainSessions.slice(0, 20), sessions_total: chainSessions.length,
      task_precedence: 'explicit_controller_then_branch_derived_then_path_derived',
      semantics: 'prompt_and_skill_names_from_repo_registries_not_content' },
    calls: { items: ends.slice(-500).map(row => ({ at: row.observed_at, tool: row.derived_tool,
      ms: row.duration_ms ?? null, status: row.status ?? null })), total: ends.length, cap: 500,
      semantics: 'finished_tool_calls_with_observer_intervals_not_start_events' },
    limitations: ['PAIR_COUNTS_NOT_FULL_CLIENT_COVERAGE', 'NO_COMMANDS_OR_OUTPUTS_STORED',
      'ROUTER_SOURCE_LINK_NOT_PROOF_OF_SKILL_APPLICATION', 'SEVEN_ORIGINAL_QUESTIONS_NOT_AVAILABLE',
      'NO_HEARTBEAT_IDLE_IS_NOT_FAILURE', 'ANNOTATIONS_NOT_AUTOMATIC_VERDICT',
      'BRANCH_SNAPSHOT_ONCE_PER_SESSION', 'PROMPT_IDENTITY_FROM_REPO_ALLOWLIST_NOT_CONTENT',
      'PATH_TASK_FALLBACK_LOWER_CONFIDENCE_THAN_EXPLICIT_BIND', 'QA_OUTCOME_REQUIRES_EXPLICIT_RECEIPT',
      'SKILL_LOADED_IS_NOT_SKILL_EFFECT', 'QA_CANDIDATE_AND_ENVIRONMENT_ARE_RECEIPT_FIELDS'],
  };
}
