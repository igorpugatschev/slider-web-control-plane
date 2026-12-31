// Наблюдение permission-протокола, не автоматический аудит правил агента.
export function analyzePolicy(rows, { truncated = false } = {}) {
  const groups = new Map();
  const candidates = [];
  let requests = 0, replies = 0, missingIdentity = 0;
  const evaluations = { allow: 0, ask: 0, unknown: 0 };
  for (const row of rows) {
    if (row.event_type === 'permission.evaluated') {
      evaluations[Object.hasOwn(evaluations, row.observed_effect) ? row.observed_effect : 'unknown']++; continue;
    }
    if (!['permission.asked', 'permission.replied'].includes(row.event_type)) continue;
    if (row.event_type === 'permission.asked') requests++; else replies++;
    if (!row.client || !row.session_id || !row.request_id) {
      missingIdentity++; candidates.push({ reason: 'MISSING_IDENTITY', event_ids: [row.event_id || null] }); continue;
    }
    const key = JSON.stringify([row.client, row.session_id, row.request_id]);
    if (!groups.has(key)) groups.set(key, { client: row.client, session_id: row.session_id, request_id: row.request_id, asked: [], replied: [] });
    groups.get(key)[row.event_type === 'permission.asked' ? 'asked' : 'replied'].push(row);
  }
  const pairs = [], decisions = { once: 0, always: 0, reject: 0, unknown: 0 };
  let pending = 0, unmatched = 0, ambiguous = 0, invalidTiming = 0;
  for (const group of groups.values()) {
    const candidate = reason => candidates.push({ reason, client: group.client, session_id: group.session_id,
      request_id: group.request_id, event_ids: [...group.asked, ...group.replied].map(r => r.event_id || null) });
    if (group.asked.length > 1 || group.replied.length > 1) { ambiguous++; candidate('AMBIGUOUS_REQUEST'); continue; }
    if (!group.asked.length) { unmatched++; candidate('REQUEST_NOT_OBSERVED'); continue; }
    if (!group.replied.length) { pending++; candidate('REPLY_NOT_OBSERVED'); continue; }
    const ask = group.asked[0], reply = group.replied[0];
    const a = Date.parse(ask.occurred_at), b = Date.parse(reply.occurred_at);
    const wait = Number.isFinite(a) && Number.isFinite(b) && b >= a ? b - a : null;
    if (wait === null) { invalidTiming++; candidate('INVALID_TIMING'); }
    const decision = Object.hasOwn(decisions, reply.reply) ? reply.reply : 'unknown';
    decisions[decision]++;
    if (decision === 'unknown') candidate('UNKNOWN_REPLY');
    pairs.push({ client: group.client, session_id: group.session_id, request_id: group.request_id,
      action_category: ask.action_category || 'unknown', reply: decision, wait_ms: wait,
      asked_event_id: ask.event_id || null, replied_event_id: reply.event_id || null });
  }
  return { requests, replies, evaluated_snapshots: evaluations, final_denials: null,
    resource_identity: null, rule_version: null, matched_pairs: pairs.length, decisions, pairs, review_candidates: candidates,
    gaps: { missing_identity: missingIdentity, requests_without_observed_reply: pending,
      replies_without_observed_request: unmatched, ambiguous_requests: ambiguous, invalid_timing: invalidTiming },
    coverage: truncated ? 'TRUNCATED' : requests + replies + Object.values(evaluations).reduce((a, b) => a + b, 0) ? 'OBSERVED_PARTIAL' : 'NOT_OBSERVED',
    confirmed_violations: null, verdict: 'INDEPENDENT_RULE_ACTION_EFFECT_REVIEW_REQUIRED',
    semantics: 'request_reply_observation_not_final_decision_or_agent_compliance',
    limitations: ['EXPLICIT_DENY_BYPASSES_HOOK', 'HOOK_SNAPSHOT_NOT_FINAL_DECISION', 'RESOURCES_INTENTIONALLY_NOT_COLLECTED', 'NO_RULE_VERSION_OR_ACTION_EFFECT_EVIDENCE',
      'MISSING_SIDE_MAY_BE_OUTSIDE_WINDOW', 'WAIT_NOT_WASTED_TIME', 'REPLY_NOT_PROOF_OF_TOOL_EXECUTION'] };
}
