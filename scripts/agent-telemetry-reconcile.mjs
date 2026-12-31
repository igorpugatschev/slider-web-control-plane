#!/usr/bin/env node
// Только явный запуск; сетевой доступ через штатный CLI, никогда из hook.
import { spawn } from 'node:child_process';
import telemetry from './lib/agent-telemetry.cjs';
import { reconcileSession } from './lib/agent-telemetry-history.mjs';

const args = process.argv.slice(2);
const sessionID = args[args.indexOf('--session') + 1];
let collector;
try {
  if (!args.includes('--session') || !/^ses_[a-zA-Z0-9_-]{1,120}$/.test(sessionID)) throw new Error('SESSION_REQUIRED');
  const stateDir = args.includes('--state-dir') ? args[args.indexOf('--state-dir') + 1] : telemetry.DEFAULT_STATE;
  if (typeof stateDir !== 'string' || !stateDir || stateDir.startsWith('--')) throw new Error('STATE_REQUIRED');
  collector = telemetry.createCollector({ client: 'opencode', stateDir });
  const requestPage = ({ sessionID, cursor, limit }) => new Promise((resolve, reject) => {
    const query = new URLSearchParams({ limit: String(limit), type: 'assistant' });
    if (cursor) query.set('cursor', cursor); else query.set('order', 'desc');
    const child = spawn('opencode', ['api', 'get', `/api/session/${encodeURIComponent(sessionID)}/message?${query}`],
      { stdio: ['ignore', 'pipe', 'ignore'], timeout: 5000 });
    const chunks = []; let bytes = 0; let exceeded = false;
    child.stdout.on('data', (chunk) => {
      bytes += chunk.length;
      if (bytes > 4 * 1024 * 1024) { exceeded = true; child.kill(); } else chunks.push(chunk);
    });
    child.on('error', () => reject(new Error('HISTORY_TRANSPORT')));
    child.on('close', (code) => {
      if (code !== 0 || exceeded) return reject(new Error('HISTORY_TRANSPORT'));
      try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { reject(new Error('HISTORY_JSON')); }
    });
  });
  console.log(JSON.stringify(await reconcileSession({ sessionID, collector, requestPage }), null, 2));
} catch {
  console.error('HISTORY_RECONCILIATION_FAILED: частичные записи возможны; raw-данные не сохранены');
  process.exitCode = 1;
} finally { collector?.close(); }
