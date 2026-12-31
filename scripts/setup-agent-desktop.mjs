#!/usr/bin/env node
import path from 'node:path';
import fs from 'node:fs';
import { spawnSync } from 'node:child_process';
import { installation, root, runtime, sharedHome, version } from './lib/agent-desktop-runtime.mjs';

const args = process.argv.slice(2);
if (args.some(arg => !['--apply', '--permissions'].includes(arg))) throw new Error('Допустимы --apply и --permissions');
if (Number(process.versions.node.split('.')[0]) < 18) throw new Error('Нужен Node 18+');
function run(command, argv, options = {}) {
  const result = spawnSync(command, argv, { stdio: 'inherit', timeout: 120000, ...options });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status || 1);
}
if (args.includes('--apply')) {
  fs.mkdirSync(runtime, { recursive: true, mode: 0o700 });
  for (const name of ['package.json', 'package-lock.json']) {
    fs.copyFileSync(path.join(root, 'tools/agent-desktop-runtime', name), path.join(runtime, name));
  }
  run(process.platform === 'win32' ? 'npm.cmd' : 'npm',
    ['ci', '--ignore-scripts', '--no-audit', '--no-fund'],
    { cwd: runtime, shell: process.platform === 'win32' });
  // Запускаем только проверенный postinstall закреплённого пакета, не всех зависимостей.
  installationManifestCheck();
  run(process.execPath, [path.join(runtime, 'node_modules/agent-desktop/scripts/postinstall.js')], { cwd: runtime });
}
function installationManifestCheck() {
  // installation() здесь неприменим: native binary ещё скачивается postinstall.
  const result = spawnSync(process.execPath, ['-p', 'require("./node_modules/agent-desktop/package.json").version'],
    { cwd: runtime, encoding: 'utf8' });
  if (result.status !== 0 || result.stdout.trim() !== version) throw new Error('INSTALL_BLOCKED: версия пакета не совпала');
}
try {
  const { binary, env } = installation();
  const probe = spawnSync(binary, ['version'], { env, encoding: 'utf8', timeout: 15000 });
  if (probe.error) throw probe.error;
  if (probe.status !== 0) throw new Error('INSTALL_BLOCKED: CLI version завершился с ошибкой');
  const envelope = JSON.parse(probe.stdout);
  if (envelope.ok !== true || envelope.data?.version !== version) {
    throw new Error('INSTALL_BLOCKED: версия native CLI не совпала');
  }
  console.log(probe.stdout.trim());
  if (args.includes('--apply')) {
    fs.mkdirSync(path.join(sharedHome, 'lib'), { recursive: true, mode: 0o700 });
    for (const name of ['run-agent-desktop.mjs', 'lib/agent-desktop-runtime.mjs']) {
      fs.copyFileSync(path.join(root, 'scripts', name), path.join(sharedHome, name));
    }
    console.log(`PASS: общий launcher ${path.join(sharedHome, 'run-agent-desktop.mjs')}`);
  }
  console.log(`PASS: установка ${version}, платформа ${process.platform}-${process.arch}; разрешения ещё не проверены`);
  if (args.includes('--permissions')) run(binary, ['permissions'], { env });
} catch (error) {
  console.error(error.message);
  process.exitCode = 78;
}
