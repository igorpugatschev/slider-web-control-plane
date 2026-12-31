import { test } from 'node:test';
import assert from 'node:assert/strict';
import reading from '../lib/agent-telemetry-reading.cjs';

test('percentile: пустой массив и границы', () => {
  assert.equal(reading.percentile([], 50), null);
  assert.equal(reading.percentile([5], 50), 5);
  assert.equal(reading.percentile([1, 2, 3, 4], 0), 1);
  assert.equal(reading.percentile([1, 2, 3, 4], 100), 4);
});

test('percentile: nearest-rank на известных данных', () => {
  const values = Array.from({ length: 100 }, (_, i) => i + 1); // 1..100
  assert.equal(reading.percentile(values, 50), 50);
  assert.equal(reading.percentile(values, 95), 95);
  assert.equal(reading.percentile([10, 20, 30, 40], 50), 20); // rank=ceil(0.5*4)=2
});

test('isErrorStatus: словарь completed/error/unknown', () => {
  assert.equal(reading.isErrorStatus('error'), true);
  assert.equal(reading.isErrorStatus('completed'), false);
  assert.equal(reading.isErrorStatus('unknown'), false);
  assert.equal(reading.isErrorStatus(null), false);
});

test('pairSpans: парная сборка started/finished по call_id', () => {
  const rows = [
    { event_type: 'tool.started', observed_at: '2026-11-09T10:00:00Z', call_id: 'a', tool: 'shell' },
    { event_type: 'tool.finished', observed_at: '2026-11-09T10:00:02Z', call_id: 'a', tool: 'shell', status: 'ok', duration_ms: 2000 },
    { event_type: 'tool.started', observed_at: '2026-11-09T10:00:03Z', call_id: 'b', tool: 'read' },
    { event_type: 'tool.finished', observed_at: '2026-11-09T10:00:05Z', call_id: 'b', tool: 'read', status: 'error', duration_ms: 1500 },
  ];
  const { spans, unpaired_started, unpaired_finished } = reading.pairSpans(rows);
  assert.equal(spans.length, 2);
  assert.equal(unpaired_started, 0);
  assert.equal(unpaired_finished, 0);
  assert.equal(spans[0].status, 'ok');
  assert.equal(spans[1].duration_ms, 1500);
});

test('pairSpans: непарные события считаются, спаны не теряются', () => {
  const rows = [
    { event_type: 'tool.started', observed_at: '2026-11-09T10:00:00Z', call_id: 'x', tool: 'grep' },
    { event_type: 'tool.finished', observed_at: '2026-11-09T10:00:01Z', call_id: 'orphan', tool: 'shell', status: 'ok', duration_ms: 100 },
    { event_type: 'tool.started', observed_at: '2026-11-09T10:00:02Z' }, // без call_id
  ];
  const { spans, unpaired_started, unpaired_finished } = reading.pairSpans(rows);
  assert.equal(spans.length, 0);
  assert.equal(unpaired_started, 2);
  assert.equal(unpaired_finished, 1);
});

test('aggregateCosts: суммы по дням и моделям, толерантность к мусору', () => {
  const rows = [
    { day: '2026-11-08', model_id: 'm1', cost_usd: 0.5, tokens: { input: 100, output: 50 } },
    { day: '2026-11-08', model_id: 'm1', cost_usd: 0.25, tokens: { input: 10, cache_read: 5 } },
    { day: '2026-11-09', model_id: 'm2', cost_usd: 'bad', tokens: { input: 7 } },
  ];
  const result = reading.aggregateCosts(rows);
  assert.equal(result.by_day.length, 2);
  const d8 = result.by_day.find((e) => e.key === '2026-11-08');
  assert.equal(d8.calls, 2);
  assert.equal(d8.cost_usd, 0.75);
  assert.equal(d8.tokens.input, 110);
  assert.equal(result.by_model[0].key, 'm1');
  assert.equal(result.cost_usd_total, 0.75);
});

test('bottlenecks: error_rate и перцентили по группам', () => {
  const rows = [
    ...Array.from({ length: 8 }, () => ({ client: 'opencode', tool: 'shell', status: 'ok', duration_ms: 100 })),
    { client: 'opencode', tool: 'shell', status: 'error', duration_ms: 900 },
    { client: 'opencode', tool: 'shell', status: 'error', duration_ms: 1000 },
    { client: 'codex', tool: 'read', status: 'ok', duration_ms: 300 },
  ];
  const { slowest, most_errors } = reading.bottlenecks(rows);
  const shell = slowest.find((e) => e.tool === 'shell');
  assert.equal(shell.calls, 10);
  assert.equal(shell.errors, 2);
  assert.equal(shell.error_rate, 0.2);
  assert.equal(shell.max_ms, 1000);
  assert.equal(most_errors[0].tool, 'shell');
});

test('evaluateAlerts: тишину 3 суток ловит как ALERT (инцидент 2026-11-09)', () => {
  const now = '2026-11-09T12:00:00Z';
  const result = reading.evaluateAlerts({
    now,
    health: [{ client: 'opencode', last_written: '2026-11-06T06:56:37Z' }],
    limits: { maxBytes: 512 * 1024 * 1024 },
    storage: { database_bytes: 50 * 1024 * 1024 },
    data_span_days: 5,
    error_rates: { base_calls: 100, base_rate: 0.01, day_calls: 20, day_rate: 0.02 },
  });
  const stale = result.alerts.find((a) => a.id === 'staleness.opencode');
  assert.equal(stale.state, 'ALERT');
  assert.ok(stale.value >= 77 && stale.value <= 78);
});

test('evaluateAlerts: давление хранилища и тренд до вытеснения', () => {
  const result = reading.evaluateAlerts({
    now: '2026-11-09T12:00:00Z',
    health: [{ client: 'opencode', last_written: '2026-11-09T11:00:00Z' }],
    limits: { maxBytes: 100 },
    storage: { database_bytes: 95 },
    data_span_days: 10,
  });
  assert.equal(result.alerts.find((a) => a.id === 'storage.pressure').state, 'ALERT');
  // 95 байт при 9.5 байт/день -> 0.5 дня до лимита -> ALERT тренда.
  assert.equal(result.alerts.find((a) => a.id === 'storage.trend').state, 'ALERT');
});

test('evaluateAlerts: спайк ошибок требует минимум 10 вызовов и 5% доли', () => {
  const base = { base_calls: 200, base_rate: 0.02, day_calls: 12, day_rate: 0.06 };
  const hit = reading.evaluateAlerts({ now: '2026-11-09T12:00:00Z', health: [], error_rates: base });
  assert.ok(hit.alerts.some((a) => a.id === 'tools.error_spike'));
  const tooFew = reading.evaluateAlerts({ now: '2026-11-09T12:00:00Z', health: [], error_rates: { ...base, day_calls: 5 } });
  assert.ok(!tooFew.alerts.some((a) => a.id === 'tools.error_spike'));
});

test('evaluateAlerts: буря повторов даёт drill_down на трейс сессии', () => {
  const result = reading.evaluateAlerts({
    now: '2026-11-09T12:00:00Z', health: [],
    retry_storms: [{ session_id: 'a'.repeat(64), count: 6 }],
  });
  const storm = result.alerts.find((a) => a.id.startsWith('retry.storm.'));
  assert.equal(storm.state, 'WARN');
  assert.deepEqual(storm.drill_down, { command: 'trace', args: ['--session', 'a'.repeat(64)] });
});

test('evaluateAlerts: маркер неполноты и здоровый итог', () => {
  const bad = reading.evaluateAlerts({ now: '2026-11-09T12:00:00Z', health: [], incomplete_clients: ['codex'] });
  assert.equal(bad.alerts.find((a) => a.id === 'collection.incomplete.codex').state, 'ALERT');
  assert.equal(bad.summary.alert, 1);
  const ok = reading.evaluateAlerts({
    now: '2026-11-09T12:00:00Z',
    health: [{ client: 'opencode', last_written: '2026-11-09T11:30:00Z' }],
    limits: { maxBytes: 512 * 1024 * 1024 },
    storage: { database_bytes: 1024 * 1024 },
    data_span_days: 1,
  });
  assert.deepEqual(ok.summary, { ok: 1, warn: 0, alert: 0 });
});
