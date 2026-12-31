#!/usr/bin/env node
// Проверяет реальный stdio контракт launcher, не читает окна и не меняет UI.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';
import { once } from 'node:events';
import os from 'node:os';
import path from 'node:path';
import { sharedHome } from '../lib/agent-desktop-runtime.mjs';

// Общая установка должна работать без cwd репозитория и его node_modules.
const proc = spawn(process.execPath, [path.join(sharedHome, 'run-agent-desktop.mjs'), 'mcp'],
  { cwd: os.homedir(), stdio: ['pipe', 'pipe', 'pipe'] });
const pending = new Map();
let counter = 0;
let errors = '';
proc.stderr.on('data', chunk => { errors += chunk; });
proc.on('error', error => { for (const item of pending.values()) item.reject(error); });
const lines = createInterface({ input: proc.stdout });
lines.on('line', line => {
  try {
    const reply = JSON.parse(line);
    const item = pending.get(reply.id);
    if (!item) return;
    pending.delete(reply.id);
    if (reply.error) item.reject(new Error(JSON.stringify(reply.error)));
    else item.resolve(reply.result);
  } catch (error) { for (const item of pending.values()) item.reject(error); }
});
function rpc(method, params) {
  const id = ++counter;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`TIMEOUT ${method}: ${errors}`)); }, 15000);
    pending.set(id, { resolve: value => { clearTimeout(timer); resolve(value); },
      reject: error => { clearTimeout(timer); reject(error); } });
    proc.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', id, method, params })}\n`);
  });
}
try {
  const hello = await rpc('initialize', { protocolVersion: '2024-11-05', capabilities: {},
    clientInfo: { name: 'control-plane-desktop-smoke', version: '1' } });
  assert.ok(hello.capabilities.tools, 'Сервер не объявил tools');
  proc.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', method: 'notifications/initialized' })}\n`);
  const { tools } = await rpc('tools/list', {});
  assert.ok(tools.some(tool => tool.name === 'desktop_snapshot'));
  assert.ok(tools.some(tool => tool.name === 'desktop_version'));
  const result = await rpc('tools/call', { name: 'desktop_version', arguments: {} });
  assert.ok(!result.isError, JSON.stringify(result));
  const envelope = JSON.parse(result.content.find(item => item.type === 'text').text);
  assert.equal(envelope.ok, true);
  assert.equal(envelope.data.version, '1.2.0');
  const exited = once(proc, 'exit');
  proc.stdin.end();
  const timeout = setTimeout(() => proc.kill('SIGTERM'), 5000);
  const [code, signal] = await exited;
  clearTimeout(timeout);
  assert.equal(signal, null, 'MCP не завершился по EOF');
  assert.equal(code, 0, errors);
  console.log('PASS: реальный MCP initialize → tools/list → version 1.2.0 → EOF; UI не затронут');
} finally {
  lines.close();
  for (const item of pending.values()) item.reject(new Error('Проверка завершена'));
  if (proc.exitCode === null && proc.signalCode === null) proc.kill('SIGTERM');
}
