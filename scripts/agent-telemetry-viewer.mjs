#!/usr/bin/env node
// Read-only веб-просмотрщик телеметрии: агрегаты и цепочки работ,
// без сырых payload, текстов и команд. Слушает только 127.0.0.1.
import fs from 'node:fs';
import path from 'node:path';
import http from 'node:http';
import { pathToFileURL } from 'node:url';
import core from './lib/agent-telemetry.cjs';
import { analyze } from './lib/agent-telemetry-analysis.mjs';

const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const short = value => typeof value === 'string' && value.length > 12 ? `${value.slice(0, 10)}…` : value;
const list = items => items.length ? items.map(esc).join(', ') : '—';

// Тот же срез и семантика окна, что scripts/agent-telemetry-analyze.mjs.
export function buildReport(stateDir = core.DEFAULT_STATE, days = 7, session = null) {
  const config = core.settings(stateDir);
  const filename = path.join(stateDir, 'events.sqlite3');
  const stat = fs.lstatSync(filename);
  if (!stat.isFile() || stat.isSymbolicLink() || (stat.mode & 0o077)) throw new Error('UNSAFE_STORAGE');
  const db = core.database(filename, true);
  try {
    db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=20; BEGIN');
    const cutoff = new Date(Date.now() - days * 86400000).toISOString();
    const raw = db.prepare(`SELECT payload,event_id,observed_at FROM events WHERE client='opencode'
      AND (? IS NULL OR session_id=?)
      AND COALESCE(json_extract(payload,'$.occurred_at'),observed_at)>=?
      ORDER BY COALESCE(json_extract(payload,'$.occurred_at'),observed_at), observed_at, rowid`).all(session, session, cutoff);
    const decode = r => ({ ...JSON.parse(r.payload), event_id: r.event_id, observed_at: r.observed_at });
    const baseline = db.prepare(`SELECT payload,event_id,observed_at FROM events WHERE client='opencode' AND event_type='usage.snapshot'
      AND (? IS NULL OR session_id=?)
      AND COALESCE(json_extract(payload,'$.occurred_at'),observed_at)<?
      ORDER BY COALESCE(json_extract(payload,'$.occurred_at'),observed_at),observed_at,rowid`).all(session, session, cutoff);
    const report = analyze(raw.map(decode), { baselines: baseline.map(decode) });
    const health = { enabled: config.enabled === true, storage_schema: db.prepare('PRAGMA user_version').get().user_version,
      observed_last_event: raw.at(-1)?.observed_at || null,
      next_failure_marker: fs.existsSync(path.join(stateDir, 'opencode-next-incomplete.json')),
      legacy_failure_marker: fs.existsSync(path.join(stateDir, 'opencode-incomplete.json')),
      absence_of_marker_proves_completeness: false };
    db.exec('ROLLBACK');
    return { report, health, days, snapshot_at: new Date().toISOString(), session };
  } finally { try { db.close(); } catch {} }
}

export function renderHtml(view) {
  const { report: r, health, days, snapshot_at, session } = view;
  // Времена событий хранятся в UTC; пользователю показываем локальное время ПК.
  const fmt = t => { const d = t ? new Date(t) : null; if (!d || isNaN(d)) return '—';
    const time = d.toLocaleTimeString('ru-RU', { hour12: false });
    return d.toDateString() === new Date().toDateString() ? time
      : `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')} ${time}`; };
  const toolCounts = t => t && typeof t === 'object' ? (Object.entries(t).map(([k, v]) => `${k}×${v}`).join(', ') || '—') : (t == null ? '—' : String(t));
  const chains = (r.chains?.sessions || []).map(s => `<tr>
      <td>${s.title ? `<div><b>${esc(s.title)}</b></div>` : ''}<a href="/?s=${esc(s.session_id)}">${esc(short(s.session_id))}</a></td>
      <td>${s.task_id ? esc(s.task_id) : '—'} <small>${esc(s.task_source ?? '')}</small></td>
      <td>${s.segments_total}</td>
      <td>${fmt(s.last_activity)}</td>
      <td>${s.segments.map(seg => `<div><small>${fmt(seg.started_at)}</small> — промпт: <b>${esc(seg.active_prompt ?? '—')}</b>${seg.prompt_refs?.length ? ` <small>[${esc(seg.prompt_refs.join(', '))}]</small>` : ''}; навыки: ${esc(seg.active_skill ?? '—')}${seg.skills?.length ? ` <small>[${esc(seg.skills.join(', '))}]</small>` : ''}; инструменты: ${toolCounts(seg.tools)}; результаты: ${seg.results ? `${seg.results.ok} ok / ${seg.results.error} err` : '—'}; передача: ${list(seg.handoffs)}</div>`).join('')}</td>
    </tr>`).join('');
  const chain0 = session ? (r.chains?.sessions || [])[0] : null;
  const okSum = chain0 ? chain0.segments.reduce((a, g) => a + (g.results?.ok || 0), 0) : 0;
  const errSum = chain0 ? chain0.segments.reduce((a, g) => a + (g.results?.error || 0), 0) : 0;
  const calls = (r.calls?.items || []).map(c => `<tr><td>${fmt(c.at)}</td><td>${esc(c.tool ?? '')}</td><td>${c.ms == null ? '—' : c.ms}</td><td class="${c.status === 'error' ? 'warn' : 'ok'}">${esc(c.status ?? '—')}</td></tr>`).join('');
  const counts = Object.entries(r.counts).sort((a, b) => b[1] - a[1]).map(([type, n]) => `<tr><td>${esc(type)}</td><td>${n}</td></tr>`).join('');
  const caps = Object.entries(r.capabilities || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(v)}</td></tr>`).join('');
  const metric = (title, m) => m ? `<tr><td>${esc(title)}</td><td class="${m.status === 'OK' ? 'ok' : 'warn'}">${esc(m.status)}</td>
<td>${m.tp}/${m.fp}/${m.tn}/${m.fn}</td><td>${m.precision?.value ?? '—'} <small>${m.precision?.lower ?? '—'}…${m.precision?.upper ?? '—'}</small></td>
<td>${m.recall?.value ?? esc(m.recall?.status ?? '—')}</td><td>${m.f1 ?? '—'}</td>
<td>${m.coverage ? `${m.coverage.labeled}/${m.coverage.candidates ?? m.coverage.errors ?? m.coverage.claimed ?? '?'}` : '—'}</td></tr>` : '';
  const metrics = r.metrics;
  const metricsHtml = metrics ? `<h2>Метрики качества решений</h2>
<p><small>Порог публикации: ${metrics.thresholds.min_runs} run и ${metrics.thresholds.min_tasks} задач; интервалы Wilson 95%. Нет метки ≠ отрицательная метка. Статус: ${esc(metrics.status)}; конфликтов меток: ${metrics.oracle.conflicts.count}.</small></p>
<table><tr><th>класс</th><th>статус</th><th>TP/FP/TN/FN</th><th>precision</th><th>recall</th><th>F1</th><th>coverage</th></tr>
${metric('verdict', metrics.classes?.verdict)}${metric('finding', metrics.classes?.finding)}${metric('tool_error', metrics.classes?.tool_error)}</table>
<h2>Траектория по фазам</h2>
${Object.entries(metrics.phase_statuses || {}).map(([phase, counts]) => `<p>${esc(phase)}: ${list(Object.entries(counts).map(([status, n]) => `${status}: ${n}`))}</p>`).join('')}
<p>Окно фазы включает ожидание и разбор результатов. Время прогона матрицы измеряется отдельно по wall_time_ms.</p>
<table><tr><th>фаза</th><th>run</th><th>события p50/p95</th><th>tool-вызовы p50</th><th>tool-ошибки p50</th><th>retries p50</th><th>model steps p50</th><th>окно, мс p50</th></tr>
${(metrics.process?.by_phase || []).map(p => `<tr><td>${esc(p.phase)}</td><td>${p.runs} <small class="${p.status === 'OK' ? 'ok' : 'warn'}">${esc(p.status)}</small></td><td>${p.events.p50 ?? '—'} / ${p.events.p95 ?? '—'}</td><td>${p.tool_calls.p50 ?? '—'}</td><td>${p.tool_errors.p50 ?? '—'}</td><td>${p.retries.p50 ?? '—'}</td><td>${p.model_steps.p50 ?? '—'}</td><td>${p.window_ms.p50 ?? '—'}</td></tr>`).join('')}</table>` : '';
  return `<!doctype html><html lang="ru"><meta charset="utf-8"><title>Телеметрия агентов</title>
<meta http-equiv="refresh" content="30">
<style>body{font:13px/1.5 system-ui,sans-serif;margin:16px;color:#d8d9da;background:#111217}table{border-collapse:collapse;margin:8px 0;width:100%}td,th{border:1px solid #2c3235;padding:4px 8px;text-align:left;vertical-align:top}h1{font-size:20px;color:#fff}h2{font-size:15px;margin-top:20px;color:#cccccc}small{color:#8e8e8e}.ok{color:#73bf69}.warn{color:#f2495c}b{color:#ffb357}th{background:#181b1f;color:#9aa0a6}</style>
<h1>${session ? `Сессия ${esc(chain0?.title || short(session))}` : 'Телеметрия агентов — цепочки работ'}</h1>
${session ? `<p><a href="/">← все сессии</a></p>` : ''}
<p>Снимок ${fmt(snapshot_at)} (время ПК), окно ${days} дн., событий ${r.event_count}, данные ${fmt(r.window.first)} … ${fmt(r.window.last)}.</p>
${session && chain0 ? `<h2>Сводка сессии</h2><table><tr><th>задача</th><td>${chain0.task_id ? esc(chain0.task_id) : '—'} <small>${esc(chain0.task_source ?? '')}</small></td>
<tr><th>период</th><td>${fmt(chain0.segments[0]?.started_at)} … ${fmt(chain0.last_activity)}</td></tr>
<tr><th>промпты</th><td>${esc([...new Set(chain0.segments.flatMap(g => g.prompt_refs || []))].join(', ') || '—')}</td></tr>
<tr><th>навыки</th><td>${esc([...new Set(chain0.segments.flatMap(g => g.skills || []))].join(', ') || '—')}</td></tr>
<tr><th>вызовы</th><td>${okSum} ok / ${errSum} err; передача: ${esc([...new Set(chain0.segments.flatMap(g => g.handoffs || []))].join(', ') || '—')}</td></tr></table>` : ''}
<h2>Состояние сбора</h2>
<table><tr><th>включён</th><td class="${health.enabled ? 'ok' : 'warn'}">${health.enabled}</td></tr>
<tr><th>последнее событие</th><td>${fmt(health.observed_last_event)}</td></tr>
<tr><th>схема хранилища</th><td>${health.storage_schema}</td></tr>
<tr><th>маркер неполноты (opencode-next)</th><td class="${health.next_failure_marker ? 'warn' : ''}">${health.next_failure_marker}</td></tr>
<tr><th>маркер неполноты (legacy)</th><td class="${health.legacy_failure_marker ? 'warn' : ''}">${health.legacy_failure_marker}</td></tr></table>
<p><small>Отсутствие маркера не доказывает полноту; пары инструментов — не полное покрытие клиента.</small></p>
<h2>Возможности</h2><table>${caps}</table>
${metricsHtml}
<h2>Цепочки работ (${r.chains?.sessions?.length ?? 0} из ${r.chains?.sessions_total ?? 0} сессий)</h2>
<p><small>Приоритет задачи: ${esc(r.chains?.task_precedence ?? '')}; ${esc(r.chains?.semantics ?? '')}</small></p>
<table><tr><th>сессия</th><th>задача</th><th>сегментов</th><th>активность</th><th>сегменты: промпт → навыки → инструменты → результаты → передача</th></tr>${chains}</table>
${session && r.calls?.items?.length ? `<h2>Хроника вызовов (${r.calls.items.length} из ${r.calls.total})</h2>
<table><tr><th>время</th><th>инструмент</th><th>длительность, мс</th><th>результат</th></tr>${calls}</table>` : ''}
<h2>События по типам</h2><table><tr><th>тип</th><th>событий</th></tr>${counts}</table>
<h2>Ограничения</h2><ul>${(r.limitations || []).map(l => `<li><small>${esc(l)}</small></li>`).join('')}</ul>
</html>`;
}

export function startServer({ stateDir = core.DEFAULT_STATE, port = 4867, days = 7 } = {}) {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://127.0.0.1');
    if (url.pathname !== '/') { res.writeHead(404); res.end('not found'); return; }
    try {
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
      res.end(renderHtml(buildReport(stateDir, days, url.searchParams.get('s'))));
    } catch {
      res.writeHead(503, { 'content-type': 'text/plain; charset=utf-8' });
      res.end('ANALYSIS_UNAVAILABLE');
    }
  });
  server.listen(port, '127.0.0.1');
  return server;
}

function main() {
  const args = process.argv.slice(2);
  const option = (name, fallback) => args.includes(name) ? args[args.indexOf(name) + 1] : fallback;
  const days = Number(option('--days', '7'));
  if (!Number.isInteger(days) || days < 1 || days > 30) { console.error(JSON.stringify({ status: 'FAILED', reason: 'DAYS_RANGE' })); process.exitCode = 1; return; }
  const server = startServer({ stateDir: option('--state-dir', core.DEFAULT_STATE), port: Number(option('--port', '4867')), days });
  server.on('listening', () => console.log(JSON.stringify({ status: 'LISTENING', port: server.address().port })));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
