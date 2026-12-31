import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createHash } from 'node:crypto';
import { analyze } from '../lib/agent-telemetry-analysis.mjs';
import next from '../lib/agent-telemetry-next.cjs';

const event = (type, extra = {}) => ({ client: 'opencode', session_id: 's', request_id: 'r',
  event_type: `permission.${type}`, occurred_at: type === 'asked' ? '2026-11-05T00:00:00Z' : '2026-11-05T00:00:01Z', ...extra });

test('policy связывает только однозначные запросы одного клиента и сессии, не объявляет compliance', () => {
  const rows = [event('replied', { reply: 'reject', event_id: 'reply' }), event('asked', { action_category: 'read', event_id: 'ask' })];
  const policy = analyze(rows).goals.policy;
  assert.equal(policy.matched_pairs, 1);
  assert.equal(policy.decisions.reject, 1);
  assert.equal(policy.pairs[0].wait_ms, 1000);
  assert.equal(policy.pairs[0].asked_event_id, 'ask');
  assert.equal(policy.confirmed_violations, null);
  assert.equal(policy.coverage, 'OBSERVED_PARTIAL');
  const evaluated = analyze([event('evaluated', { observed_effect: 'allow' }), event('evaluated', { observed_effect: 'ask' })]).goals.policy;
  assert.deepEqual(evaluated.evaluated_snapshots, { allow: 1, ask: 1, unknown: 0 });
  assert.equal(evaluated.final_denials, null);
  for (const other of [{ session_id: 'other' }, { client: 'codex' }]) {
    const separated = analyze([event('asked'), event('replied', other)]).goals.policy;
    assert.equal(separated.matched_pairs, 0);
    assert.equal(separated.gaps.requests_without_observed_reply, 1);
    assert.equal(separated.gaps.replies_without_observed_request, 1);
  }
});

test('policy сохраняет неизвестность пустого, усечённого, противоречивого и повреждённого среза', () => {
  assert.equal(analyze([]).goals.policy.coverage, 'NOT_OBSERVED');
  assert.equal(analyze([]).goals.policy.confirmed_violations, null);
  assert.equal(analyze([], { truncated: true }).goals.policy.coverage, 'TRUNCATED');
  const ambiguous = analyze([event('asked'), event('replied', { reply: 'once' }), event('replied', { reply: 'reject' })]).goals.policy;
  assert.equal(ambiguous.matched_pairs, 0);
  assert.equal(ambiguous.gaps.ambiguous_requests, 1);
  const broken = analyze([event('asked'), event('replied', { reply: 'future', occurred_at: '2026-11-04T00:00:00Z' }), event('asked', { request_id: null })]).goals.policy;
  assert.equal(broken.decisions.unknown, 1);
  assert.equal(broken.gaps.invalid_timing, 1);
  assert.equal(broken.pairs[0].wait_ms, null);
  assert.equal(broken.gaps.missing_identity, 1);
});

test('permission allowlist не сохраняет ресурсы, команды, metadata и их хэши', () => {
  const raw = { sessionID: 's', requestID: 'r', action: 'read', reply: 'once',
    resources: ['private-resource'], save: ['private-resource'], metadata: { command: 'private-command' }, message: 'private-message' };
  for (const type of ['permission.asked', 'permission.replied', 'permission.evaluated']) {
    const value = next.normalize({ ...raw, type, effect: 'allow' }, { skills: [] }, '/fixture');
    assert.equal(value.request_id.length, 64);
    assert.equal(value.decision_scope, type === 'permission.evaluated' ? 'hook_snapshot_not_final_decision' : type === 'permission.asked' ? 'request_not_final_decision' : 'user_reply_not_final_decision');
    assert.doesNotMatch(JSON.stringify(value), /private-|resources|metadata|command|message|save/);
    for (const text of ['private-resource', 'private-command', 'private-message']) {
      assert.ok(!JSON.stringify(value).includes(createHash('sha256').update(text).digest('hex')));
    }
  }
});
