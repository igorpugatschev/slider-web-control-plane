#!/usr/bin/env node
import { spawn } from 'node:child_process';
import { installation } from './lib/agent-desktop-runtime.mjs';

// Без установки на лету; stdout принадлежит CLI JSON / stdio MCP.
try {
  const { binary, env } = installation();
  const args = process.argv.slice(2);
  if (!args.length) throw new Error('Укажите команду: version, permissions, mcp или другую команду CLI');
  const child = spawn(binary, args, { env, stdio: 'inherit' });
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
  child.once('error', error => { console.error(error.message); process.exitCode = 1; });
  child.once('exit', (code, signal) => { process.exitCode = code ?? (signal ? 1 : 0); });
} catch (error) {
  console.error(error.message);
  process.exitCode = 78;
}
