// Оценка проверенного этапа, а не автоматическая оценка агента по счётчикам.
const axes = ['result', 'reliability', 'efficiency', 'constraints'];
const statuses = ['FULFILLED', 'DEFICIENCY', 'INSUFFICIENT_DATA', 'NOT_APPLICABLE'];
const text = value => typeof value === 'string' && value.trim().length > 0 && value.length <= 2000 ? value : null;

export function evaluate(analysis, review, evidence) {
  if (review.schema_version !== 1 || !text(review.task_id) || !text(review.stage)
    || !Array.isArray(review.criteria) || review.criteria.length > 100) throw new Error('INVALID_REVIEW');
  const refsValid = refs => Array.isArray(refs) && refs.length > 0 && refs.every(id => evidence[id]?.verified === true);
  const scope = review.scope;
  const attributable = scope?.association === 'VERIFIED_STAGE' && refsValid(scope.evidence)
    && /^[a-f0-9]{64}$/.test(scope.session_id || '') && analysis.session_id === scope.session_id
    && Number.isFinite(Date.parse(scope.from)) && Number.isFinite(Date.parse(scope.to))
    && Date.parse(scope.from) <= Date.parse(scope.to)
    && Date.parse(analysis.window?.first) <= Date.parse(analysis.window?.last)
    && Date.parse(scope.from) <= Date.parse(analysis.window?.first)
    && Date.parse(scope.to) >= Date.parse(analysis.window?.last);
  const seen = new Set();
  const criteria = review.criteria.map(c => {
    if (!text(c.id) || !axes.includes(c.axis) || !statuses.includes(c.status)
      || !text(c.expectation) || !text(c.fact) || !text(c.action)
      || seen.has(c.id) || !Array.isArray(c.evidence)
      || !['agent', 'tool', 'environment', 'request', 'observability', 'unknown'].includes(c.owner)) throw new Error('INVALID_CRITERION');
    seen.add(c.id);
    const supported = refsValid(c.evidence) && (attributable || c.owner === 'observability');
    return { id: c.id, axis: c.axis, question: ['rework', 'helped'].includes(c.question) ? c.question : null, expectation: c.expectation, fact: c.fact,
      status: supported ? c.status : 'INSUFFICIENT_DATA', owner: c.owner, action: c.action,
      evidence: (c.evidence || []).filter(id => evidence[id]),
      downgrade_reason: supported ? null : 'SCOPE_OR_EVIDENCE_NOT_VERIFIED' };
  });
  const result = Object.fromEntries(axes.map(axis => {
    const items = criteria.filter(c => c.axis === axis);
    const applicable = items.filter(c => c.status !== 'NOT_APPLICABLE');
    const status = !items.length ? 'INSUFFICIENT_DATA' : !applicable.length ? 'NOT_APPLICABLE'
      : applicable.some(c => c.status === 'DEFICIENCY') ? 'DEFICIENCY'
        : applicable.some(c => c.status === 'INSUFFICIENT_DATA') ? 'INSUFFICIENT_DATA' : 'FULFILLED';
    return [axis, { status, criteria: items }];
  }));
  return { schema_version: 1, task_id: review.task_id, stage: review.stage,
    method: 'DETERMINISTIC_EVIDENCE_GATE_PLUS_EXPLICIT_REVIEW_NOT_INDEPENDENT_JUDGE',
    scope_status: attributable ? 'VERIFIED_STAGE' : 'NOT_ATTRIBUTABLE', axes: result,
    telemetry_quality: { completeness: analysis.completeness, integrity: analysis.integrity },
    evidence: Object.entries(evidence).map(([id, e]) => ({ id, sha256: e.sha256, verified: e.verified })),
    answers: { goal: result.result.status,
      deficiencies: criteria.filter(c => c.status === 'DEFICIENCY'),
      preventable_rework: criteria.some(c => c.question === 'rework' && c.status !== 'INSUFFICIENT_DATA')
        ? criteria.filter(c => c.question === 'rework') : 'REQUIRES_CAUSAL_REVIEW_NOT_ERROR_OR_REPEAT_COUNT',
      helped: criteria.some(c => c.question === 'helped' && c.status !== 'INSUFFICIENT_DATA')
        ? criteria.filter(c => c.question === 'helped') : 'REQUIRES_REVIEWED_RESULT_LINK_NOT_SKILL_LOAD_COUNT',
      next_improvement: text(review.next_improvement) },
    limitations: ['HASH_VERIFIES_BYTES_NOT_TRUTH', 'PRODUCT_FAIL_NOT_AGENT_FAILURE',
      'NO_AUTOMATIC_POLICY_COMPLIANCE', 'NO_CAUSAL_SKILL_OR_MODEL_RANKING', 'NO_AGGREGATE_SCORE'] };
}
