#!/usr/bin/env node
// Управление журналом вне hooks; произвольный SQL не предоставляется.
import fs from 'node:fs';
import path from 'node:path';
import telemetry from './lib/agent-telemetry.cjs';
import reading from './lib/agent-telemetry-reading.cjs';

const args = process.argv.slice(2);
const operation = args[0] || 'status';
const index = args.indexOf('--state-dir');
const stateDir = index < 0 ? telemetry.DEFAULT_STATE : path.resolve(args[index + 1]);
let db;
try {
  if (operation === 'setup') {
    console.log(JSON.stringify(telemetry.setup(stateDir, path.resolve(import.meta.dirname, '..')), null, 2));
  } else {
    const config = telemetry.settings(stateDir);
    if (['enable', 'disable'].includes(operation)) {
      config.enabled = operation === 'enable';
      const temporary = path.join(stateDir, `config-${process.pid}.tmp`);
      try {
        fs.writeFileSync(temporary, JSON.stringify(config, null, 2) + '\n', { mode: 0o600, flag: 'wx' });
        fs.renameSync(temporary, path.join(stateDir, 'config.json'));
      } finally { if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
      console.log(JSON.stringify({ enabled: config.enabled, database_retained: true,
        attachment: config.enabled ? 'REQUIRES_CLIENT_HOOK_REGISTRATION' : 'LIVE_RECORDING_DISABLED' }));
    } else if (operation === 'maintain') {
      console.log(JSON.stringify(telemetry.maintain(stateDir)));
    } else if (['check', 'status', 'report', 'prune', 'alerts', 'trace'].includes(operation)) {
      const apply = operation === 'prune' && args.includes('--apply');
      db = telemetry.database(path.join(stateDir, 'events.sqlite3'), !apply);
      db.exec('PRAGMA busy_timeout = 20');
      if (db.prepare('PRAGMA user_version').get().user_version !== 1) throw new Error('SCHEMA_VERSION');
       const periodDays = operation === 'report' ? 7 : telemetry.LIMITS.retentionDays;
       const cutoff = new Date(Date.now() - periodDays * 86400000).toISOString();
      let output;
      if (operation === 'prune') {
        const count = db.prepare('SELECT COUNT(*) AS n FROM events WHERE observed_at < ?').get(cutoff).n;
        if (apply) {
          db.exec('BEGIN IMMEDIATE');
          db.prepare('DELETE FROM events WHERE event_id IN (SELECT event_id FROM events WHERE observed_at < ? LIMIT 1000)').run(cutoff);
          db.exec('DELETE FROM sessions WHERE session_id NOT IN (SELECT session_id FROM events WHERE session_id IS NOT NULL); COMMIT');
          db.exec('PRAGMA wal_checkpoint(PASSIVE)');
        }
        output = { operation, apply, eligible_events: count, batch_limit: 1000, cutoff };
      } else if (['check', 'status', 'report'].includes(operation)) {
         output = { enabled: config.enabled, collector_version: config.collector_version, period_days: periodDays, cutoff,
          completeness: 'NOT_VERIFIED',
           gaps: ['HISTORY_RECONCILIATION_EXPLICIT_SESSION_BOUNDED', 'CODEX_LIVE_DELIVERY_AWAITING_RECEIPT', 'NESTED_CALLS_NOT_OBSERVABLE',
              'CONTEXT_READ_VERSIONS_NOT_BOUND',
             'RETENTION_STARTUP_BOUNDED_NOT_CONTINUOUS',
            ...['codex', 'opencode'].filter((client) => fs.existsSync(path.join(stateDir, `${client}-incomplete.json`))).map((client) => `${client.toUpperCase()}_COLLECTION_INCOMPLETE`)],
           health: db.prepare('SELECT * FROM collector_health').all(),
           attachment: db.prepare("SELECT client, MAX(observed_at) AS last_attached FROM events WHERE event_type = 'collector.attached' GROUP BY client").all(),
           storage: { database_bytes: fs.statSync(path.join(stateDir, 'events.sqlite3')).size,
             wal_bytes: fs.existsSync(path.join(stateDir, 'events.sqlite3-wal')) ? fs.statSync(path.join(stateDir, 'events.sqlite3-wal')).size : 0 },
           retention: { eligible_events: db.prepare('SELECT COUNT(*) AS n FROM events WHERE observed_at < ?').get(new Date(Date.now() - telemetry.LIMITS.retentionDays * 86400000).toISOString()).n,
             automatic_trigger: 'OPENCODE_PLUGIN_SETUP', batch_limit: 1000 },
            events: db.prepare("SELECT client, event_type, COUNT(*) AS count FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? GROUP BY client, event_type").all(cutoff) };
         if (operation === 'report') {
           output.tools = db.prepare(`SELECT client, json_extract(payload, '$.tool') AS tool,
             json_extract(payload, '$.status') AS status, COUNT(*) AS count,
             COUNT(json_extract(payload, '$.duration_ms')) AS measured_intervals,
             AVG(json_extract(payload, '$.duration_ms')) AS mean_observer_interval_ms
              FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'tool.finished'
             GROUP BY client, tool, status`).all(cutoff);
           output.skills = db.prepare(`SELECT client, event_type,
             json_extract(payload, '$.skill') AS skill, COUNT(*) AS count
              FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'skill.loaded'
             GROUP BY client, event_type, skill`).all(cutoff);
           output.interpretation = 'Наблюдаемые факты; интервалы не равны рабочему времени, загрузки не доказывают полезность';
           // Методологические секции: узкие места, бюджет, безопасность, качество.
           const toolRows = db.prepare(`SELECT json_extract(payload, '$.client') AS client,
             json_extract(payload, '$.tool') AS tool,
             json_extract(payload, '$.status') AS status, json_extract(payload, '$.duration_ms') AS duration_ms
             FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'tool.finished'`).all(cutoff);
           output.bottlenecks = reading.bottlenecks(toolRows);
           output.bottlenecks.note = 'duration_ms = observer_hook_interval, не чистое время инструмента; p50/p95 по выборке';
           const costRows = db.prepare(`SELECT substr(COALESCE(json_extract(payload, '$.occurred_at'), observed_at), 1, 10) AS day,
             json_extract(payload, '$.message_id') AS message_id,
             json_extract(payload, '$.model_id') AS model_id, json_extract(payload, '$.cost_usd') AS cost_usd,
             json_extract(payload, '$.tokens') AS tokens
             FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'model.finished'`).all(cutoff);
           // model_id есть только в model.finished==null; склейка по message_id из model.started.
           const modelByMessage = new Map(db.prepare(`SELECT json_extract(payload, '$.message_id') AS message_id,
             json_extract(payload, '$.model_id') AS model_id
             FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'model.started'`).all(cutoff).map((r) => [r.message_id, r.model_id]));
           output.costs = reading.aggregateCosts(costRows.map((r) => ({ ...r, model_id: r.model_id || modelByMessage.get(r.message_id) || 'unknown' })));
           output.security = {
             permission: db.prepare(`SELECT json_extract(payload, '$.action_category') AS action_category,
               json_extract(payload, '$.observed_effect') AS observed_effect, COUNT(*) AS count
               FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'permission.evaluated'
               GROUP BY action_category, observed_effect`).all(cutoff),
             retries: db.prepare(`SELECT json_extract(payload, '$.error_category') AS error_category, COUNT(*) AS count
               FROM events WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'retry.scheduled'
               GROUP BY error_category`).all(cutoff),
           };
           const countsByType = Object.fromEntries(output.events.map((e) => [e.event_type, e.count]));
           const modelCounts = countsByType;
           output.quality = {
             model_failed_rate: countsByType['model.started'] ? Math.round(((countsByType['model.failed'] || 0) / countsByType['model.started']) * 1000) / 1000 : null,
             compactions: (countsByType['compaction.started'] || 0) + (countsByType['session.compacted'] || 0),
           };
         }
      } else if (operation === 'alerts') {
        const storage = { database_bytes: fs.statSync(path.join(stateDir, 'events.sqlite3')).size,
          wal_bytes: fs.existsSync(path.join(stateDir, 'events.sqlite3-wal')) ? fs.statSync(path.join(stateDir, 'events.sqlite3-wal')).size : 0 };
        const span = db.prepare('SELECT MIN(observed_at) AS first, MAX(observed_at) AS last FROM events').get();
        const dataSpanDays = span && span.first ? Math.max(1, (Date.parse(span.last) - Date.parse(span.first)) / 86400000) : 0;
        const dayCutoff = new Date(Date.now() - 86400000).toISOString();
        const rate = (rows) => (rows.length ? rows.filter((r) => reading.isErrorStatus(r.status)).length / rows.length : 0);
        const baseRows = db.prepare(`SELECT json_extract(payload, '$.status') AS status FROM events
          WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'tool.finished'`).all(cutoff);
        const dayRows = db.prepare(`SELECT json_extract(payload, '$.status') AS status FROM events
          WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'tool.finished'`).all(dayCutoff);
        const retryStorms = db.prepare(`SELECT session_id, COUNT(*) AS count FROM events
          WHERE COALESCE(json_extract(payload, '$.occurred_at'), observed_at) >= ? AND event_type = 'retry.scheduled' AND session_id IS NOT NULL
          GROUP BY session_id HAVING COUNT(*) >= 5`).all(dayCutoff);
        output = reading.evaluateAlerts({
          now: new Date().toISOString(),
          health: db.prepare('SELECT * FROM collector_health').all(),
          limits: telemetry.LIMITS,
          storage,
          data_span_days: dataSpanDays,
          error_rates: { base_calls: baseRows.length, base_rate: rate(baseRows), day_calls: dayRows.length, day_rate: rate(dayRows) },
          retry_storms: retryStorms,
          incomplete_clients: ['codex', 'opencode'].filter((client) => fs.existsSync(path.join(stateDir, `${client}-incomplete.json`))),
        });
        output.reading = 'метрика -> трейс: alerts дает компонент и session_id, drill_down через trace --session <id>';
      } else if (operation === 'trace') {
        const sessionIndex = args.indexOf('--session');
        let sessionId = sessionIndex >= 0 ? args[sessionIndex + 1] : null;
        if (!sessionId) {
          const last = db.prepare('SELECT session_id FROM events WHERE session_id IS NOT NULL ORDER BY observed_at DESC LIMIT 1').get();
          if (!last) throw new Error('NO_SESSIONS');
          sessionId = last.session_id;
        }
        const rows = db.prepare('SELECT observed_at, event_type, payload FROM events WHERE session_id = ? ORDER BY observed_at').all(sessionId);
        if (rows.length === 0) throw new Error('SESSION_NOT_FOUND');
        const parsed = rows.map((r) => ({ observed_at: r.observed_at, event_type: r.event_type, ...JSON.parse(r.payload) }));
        const { spans, unpaired_started, unpaired_finished } = reading.pairSpans(parsed);
        const timelineLimit = 500;
        output = {
          session_id: sessionId,
          window: { first: rows[0].observed_at, last: rows[rows.length - 1].observed_at },
          totals: {
            events: rows.length,
            tool_spans: spans.length,
            unpaired_started, unpaired_finished,
            model_calls: parsed.filter((e) => e.event_type === 'model.finished').length,
            cost_usd: Math.round(parsed.filter((e) => e.event_type === 'model.finished').reduce((s, e) => s + (Number(e.cost_usd) || 0), 0) * 1e6) / 1e6,
          },
          spans,
          timeline: parsed.slice(-timelineLimit).map((e) => ({
            observed_at: e.observed_at, event_type: e.event_type,
            tool: e.tool ?? null, status: e.status ?? null, model_id: e.model_id ?? null,
            skill: e.skill ?? null, error_category: e.error_category ?? null,
          })),
          timeline_truncated: rows.length > timelineLimit,
        };
      }
      console.log(JSON.stringify(output, null, 2));
    } else throw new Error('UNKNOWN_OPERATION');
  }
} catch {
  console.error('TELEMETRY_COMMAND_FAILED: проверь операцию, конфигурацию и доступ к локальному хранилищу');
  process.exitCode = 1;
} finally { db?.close(); }
