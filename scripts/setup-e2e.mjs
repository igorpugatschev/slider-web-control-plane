#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const runtime = path.join(root, 'tools/e2e-runtime');
const [major, minor, patch] = process.versions.node.split('.').map(Number);
if (!(major === 22 && (minor > 22 || minor === 22 && patch >= 3) || major === 24 && minor >= 8 || major > 24)) {
  throw new Error('Нужен Node 22.22.3+ (ветка 22) либо 24.8+');
}
if (process.argv.includes('--apply')) {
  const result = spawnSync(process.platform === 'win32' ? 'npm.cmd' : 'npm',
    ['ci', '--ignore-scripts', '--no-audit', '--no-fund'],
    { cwd: runtime, stdio: 'inherit', shell: process.platform === 'win32' });
  if (result.status !== 0) process.exit(result.status || 1);
}
const manifest = JSON.parse(fs.readFileSync(path.join(runtime, 'package.json')));
for (const [name, version] of Object.entries(manifest.dependencies)) {
  const installed = path.join(runtime, 'node_modules', name, 'package.json');
  if (!fs.existsSync(installed) || JSON.parse(fs.readFileSync(installed)).version !== version) {
    throw new Error(`${name}: требуется ${version}; выполните node scripts/setup-e2e.mjs --apply`);
  }
}
console.log('PASS: Node и закреплённые зависимости e2e; Chrome проверяется при запуске MCP');
