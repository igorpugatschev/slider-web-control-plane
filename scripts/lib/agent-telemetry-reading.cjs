'use strict';
// Методологическое чтение телеметрии: чистые функции без БД.
// Метрика -> трейс -> спан -> лог: alerts -> trace --session -> call_id -> payload.

// Статусы tool.finished: completed | error | unknown. Ошибкой считается только error.
function isErrorStatus(status) {
  return status === 'error';
}

function percentile(values, p) {
  if (!Array.isArray(values) || values.length === 0 || p < 0 || p > 100) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const rank = Math.ceil((p / 100) * sorted.length);
  return sorted[Math.max(0, Math.min(sorted.length - 1, rank - 1))];
}

// rows: [{event_type, observed_at, call_id, tool, status, duration_ms}] в порядке наблюдения.
// Возвращает спаны started->finished по call_id и счётчики непарных событий.
function pairSpans(rows) {
  const open = new Map();
  const spans = [];
  let unpaired_started = 0;
  let unpaired_finished = 0;
  for (const row of rows || []) {
    if (row.event_type === 'tool.started') {
      if (row.call_id) open.set(row.call_id, row);
      else unpaired_started += 1;
    } else if (row.event_type === 'tool.finished') {
      const started = row.call_id ? open.get(row.call_id) : null;
      if (started) {
        open.delete(row.call_id);
        spans.push({
          call_id: row.call_id,
          tool: row.tool ?? started.tool ?? null,
          status: row.status ?? null,
          duration_ms: typeof row.duration_ms === 'number' ? row.duration_ms : null,
          started_at: started.observed_at,
          finished_at: row.observed_at,
        });
      } else unpaired_finished += 1;
    }
  }
  unpaired_started += open.size;
  return { spans, unpaired_started, unpaired_finished };
}

// rows: [{day, model_id, cost_usd, tokens}] из model.finished; tokens — объект счётчиков.
function aggregateCosts(rows) {
  const byDay = new Map();
  const byModel = new Map();
  const addInto = (map, key, row) => {
    let entry = map.get(key);
    if (!entry) { entry = { key, calls: 0, cost_usd: 0, tokens: {} }; map.set(key, entry); }
    entry.calls += 1;
    entry.cost_usd += Number(row.cost_usd) || 0;
    // SQLite json_extract возвращает объект строкой; нормализуем к объекту.
    let tokens = row.tokens;
    if (typeof tokens === 'string') { try { tokens = JSON.parse(tokens); } catch { tokens = null; } }
    for (const [name, value] of Object.entries(tokens || {})) {
      if (typeof value === 'number') entry.tokens[name] = (entry.tokens[name] || 0) + value;
    }
  };
  for (const row of rows || []) addInto(byDay, row.day, row), addInto(byModel, row.model_id || 'unknown', row);
  const round = (entry) => ({ ...entry, cost_usd: Math.round(entry.cost_usd * 1e6) / 1e6 });
  return {
    by_day: [...byDay.values()].map(round).sort((a, b) => (a.key < b.key ? -1 : 1)),
    by_model: [...byModel.values()].map(round).sort((a, b) => b.cost_usd - a.cost_usd),
    cost_usd_total: Math.round([...byDay.values()].reduce((sum, e) => sum + e.cost_usd, 0) * 1e6) / 1e6,
  };
}

// Столп 2: узкие места. rows: [{client, tool, status, duration_ms}] из tool.finished.
function bottlenecks(rows, { top = 10 } = {}) {
  const groups = new Map();
  for (const row of rows || []) {
    const key = `${row.client}\u0000${row.tool ?? 'unknown'}`;
    let g = groups.get(key);
    if (!g) { g = { client: row.client, tool: row.tool ?? 'unknown', calls: 0, errors: 0, durations: [] }; groups.set(key, g); }
    g.calls += 1;
    if (isErrorStatus(row.status)) g.errors += 1;
    if (typeof row.duration_ms === 'number') g.durations.push(row.duration_ms);
  }
  const items = [...groups.values()].map((g) => ({
    client: g.client,
    tool: g.tool,
    calls: g.calls,
    errors: g.errors,
    error_rate: g.calls ? Math.round((g.errors / g.calls) * 1000) / 1000 : 0,
    p50_ms: percentile(g.durations, 50),
    p95_ms: percentile(g.durations, 95),
    max_ms: g.durations.length ? Math.max(...g.durations) : null,
  }));
  const byCost = (a, b) => (b.p95_ms ?? 0) - (a.p95_ms ?? 0) || b.errors - a.errors;
  return { slowest: [...items].sort(byCost).slice(0, top), most_errors: [...items].sort((a, b) => b.errors - a.errors).slice(0, top) };
}

// Столп 6: предиктивный мониторинг. Все пороги документированы в docs/agent-telemetry.md.
function evaluateAlerts(input) {
  const alerts = [];
  const push = (id, component, state, metric, value, threshold, detail, drill_down) =>
    alerts.push({ id, component, state, metric, value, threshold, detail, drill_down: drill_down || null });
  const now = Date.parse(input.now);

  // Staleness: клиент молчит дольше порога (инцидент 2026-11-09 был бы ALERT).
  for (const health of input.health || []) {
    if (!health.last_written) { push(`staleness.${health.client}`, health.client, 'WARN', 'last_written', null, '24h', 'нет ни одной записи клиента'); continue; }
    const ageH = (now - Date.parse(health.last_written)) / 3600000;
    const state = ageH >= 48 ? 'ALERT' : ageH >= 24 ? 'WARN' : 'OK';
    push(`staleness.${health.client}`, health.client, state, 'hours_since_last_written',
      Math.round(ageH * 10) / 10, { WARN: 24, ALERT: 48 }[state] ?? 0,
      state === 'OK' ? 'клиент пишет события' : 'клиент не пишет события; проверить плагин и маркеры *-incomplete.json');
  }

  // Давление хранилища и тренд: доля лимита и оценка дней до вытеснения.
  const limitBytes = input.limits?.maxBytes || 1;
  const usedRatio = input.storage?.database_bytes / limitBytes;
  if (usedRatio >= 0.9) push('storage.pressure', 'storage', 'ALERT', 'used_ratio', Math.round(usedRatio * 1000) / 1000, 0.9, 'вытеснение по давлению уже активно');
  else if (usedRatio >= 0.7) push('storage.pressure', 'storage', 'WARN', 'used_ratio', Math.round(usedRatio * 1000) / 1000, 0.7, 'хранилище прошло 70% лимита');
  const daysOfData = input.data_span_days || 0;
  if (daysOfData >= 1 && input.storage?.database_bytes > 0) {
    const bytesPerDay = input.storage.database_bytes / daysOfData;
    const daysLeft = (limitBytes - input.storage.database_bytes) / bytesPerDay;
    if (daysLeft < 7) push('storage.trend', 'storage', 'ALERT', 'days_to_pressure', Math.round(daysLeft * 10) / 10, 7, 'при текущем притоке лимит достигается меньше чем за неделю');
    else if (daysLeft < 14) push('storage.trend', 'storage', 'WARN', 'days_to_pressure', Math.round(daysLeft * 10) / 10, 14, 'при текущем притоке лимит достигается меньше чем за две недели');
  }

  // Спайк ошибок инструментов: провал за 24ч против базы 7 дней.
  if (input.error_rates && input.error_rates.base_calls >= 20) {
    const { base_rate, day_rate, day_calls } = input.error_rates;
    if (day_calls >= 10 && day_rate > 0.05 && day_rate > 2 * Math.max(base_rate, 0.01)) {
      push('tools.error_spike', 'tools', 'WARN', 'day_error_rate', day_rate, Math.max(2 * base_rate, 0.05),
        `ошибки за 24ч (${day_rate}) более чем вдвое выше базовой доли окна (${base_rate})`);
    }
  }

  // Буря повторов: >=5 retry.scheduled в одной сессии за 24ч.
  for (const storm of input.retry_storms || []) {
    push(`retry.storm.${storm.session_id.slice(0, 8)}`, 'reliability', 'WARN', 'retries_24h', storm.count, 5,
      `сессия ${storm.session_id} превысила 5 повторов за 24ч`, { command: 'trace', args: ['--session', storm.session_id] });
  }

  // Маркеры неполноты сбора — терминальный факт потерь.
  for (const client of input.incomplete_clients || []) {
    push(`collection.incomplete.${client}`, client, 'ALERT', 'marker_file', true, false, `${client}-incomplete.json: сбор прерывался, часть событий потеряна`);
  }

  const summary = { ok: 0, warn: 0, alert: 0 };
  for (const a of alerts) summary[a.state.toLowerCase()] += 1;
  return { generated_at: input.now, summary, alerts };
}

module.exports = { percentile, pairSpans, aggregateCosts, bottlenecks, evaluateAlerts, isErrorStatus };
