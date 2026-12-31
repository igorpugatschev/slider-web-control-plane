#!/usr/bin/env node
// Read-only сверка метаданных клиента с фактически доставленными событиями.
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { createHash } from 'node:crypto';
import core from './lib/agent-telemetry.cjs';
const args = process.argv.slice(2), session = args[args.indexOf('--session') + 1];
let db;
try {
  if (!args.includes('--session') || !/^ses_[a-zA-Z0-9]+$/.test(session || '')) throw new Error('INVALID_SESSION');
  const id = createHash('sha256').update(`opencode:${session}`).digest('hex');
  const config = core.settings(core.DEFAULT_STATE);
  db = core.database(path.join(core.DEFAULT_STATE, 'events.sqlite3'), true); db.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=20');
  let match = false, latest, client;
  for (let n = 0; n < 3 && !match; n++) {
    client = JSON.parse(execFileSync('opencode', ['api', 'get', `/api/session/${session}`], { encoding: 'utf8', timeout: 10000, maxBuffer: 4 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] })).data;
    const row = db.prepare("SELECT payload, observed_at FROM events WHERE client='opencode' AND session_id=? AND event_type='usage.snapshot' ORDER BY observed_at DESC, rowid DESC LIMIT 1").get(id);
    latest = row && { ...JSON.parse(row.payload), observed_at: row.observed_at };
    match = !!latest && latest.cost_usd === client.cost
      && ['input', 'output', 'reasoning'].every(k => latest.tokens[k] === client.tokens[k])
      && latest.tokens.cache_read === client.tokens.cache.read && latest.tokens.cache_write === client.tokens.cache.write;
  }
  db.exec('BEGIN');
  const counts = db.prepare("SELECT event_type, COUNT(*) AS n FROM events WHERE client='opencode' AND session_id=? AND json_extract(payload,'$.collector_version')=2 GROUP BY event_type").all(id);
  const reads = db.prepare("SELECT COUNT(*) AS total, SUM(json_extract(payload,'$.context_version') IS NOT NULL) AS versioned FROM events WHERE client='opencode' AND session_id=? AND event_type='context.read'").get(id);
  const bound = db.prepare("SELECT COUNT(*) AS n FROM events WHERE client='opencode' AND session_id=? AND json_extract(payload,'$.binding_source')='explicit_controller'").get(id).n;
  db.exec('ROLLBACK');
  console.log(JSON.stringify({ checked_at: new Date().toISOString(), session_id: id, enabled: config.enabled,
    usage: { status: match ? 'MATCH' : 'NOT_VERIFIED_CONCURRENT_OR_MISSING', token_fields_compared: 5,
      cost_compared: true, invoice_verified: false, snapshot_observed_at: latest?.observed_at || null },
    events: counts, reads, bound_events: bound, phase: config.sessionBindings?.[id]?.phase || null,
    live_database_written: false, qa_session_modified: false }, null, 2));
  if (!match) process.exitCode = 1;
} catch {
  console.error(JSON.stringify({ status: 'NOT_VERIFIED', reason: 'CLIENT_OR_TELEMETRY_UNAVAILABLE', live_database_written: false })); process.exitCode = 1;
} finally { db?.close(); }
