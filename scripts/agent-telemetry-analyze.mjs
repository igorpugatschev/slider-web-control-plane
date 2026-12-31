#!/usr/bin/env node
// CLI, MCP и панель используют один транзакционный срез.
import crypto from 'node:crypto';
import core from './lib/agent-telemetry.cjs';
import { buildReport } from './agent-telemetry-viewer.mjs';

const args = process.argv.slice(2);
const option = (name, fallback) => args.includes(name) ? args[args.indexOf(name) + 1] : fallback;
try {
  const stateDir = option('--state-dir', core.DEFAULT_STATE), days = Number(option('--days', '7'));
  if (!Number.isInteger(days) || days < 1 || days > 30) throw new Error('DAYS_RANGE');
  const session = option('--session', null);
  const id = session ? crypto.createHash('sha256').update(`opencode:${session}`).digest('hex') : null;
  const { report, snapshot_at, health: { enabled, storage_schema, ...health } } = buildReport(stateDir, days, id);
  console.log(JSON.stringify({ ...report, enabled, session_id: id, period_days: days, snapshot_at, storage_schema, health }, null, 2));
} catch (error) {
  console.error(JSON.stringify({ status: 'FAILED', reason: ['DAYS_RANGE', 'UNSAFE_STORAGE'].includes(error.message) ? error.message : 'ANALYSIS_UNAVAILABLE' }));
  process.exitCode = 1;
}
