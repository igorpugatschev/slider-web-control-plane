#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const check = spawnSync(process.execPath, [path.join(root, 'scripts/setup-e2e.mjs')], { encoding: 'utf8' });
if (check.status !== 0) { console.error(check.stderr); process.exit(78); }
// На macOS фоновый экземпляр системного Chrome занимает значок приложения без окна.
const isolatedMac = process.platform === 'darwin' && process.env.SLIDER_E2E_HEADED !== '1' && !process.env.SLIDER_E2E_CHROME;
const candidates = isolatedMac ? [
  spawnSync(path.join(root, '.venv/bin/python'), ['-c',
    'from playwright.sync_api import sync_playwright\nwith sync_playwright() as p: print(p.chromium.executable_path)'],
    { encoding: 'utf8', timeout: 15000 }).stdout?.trim(),
] : [process.env.SLIDER_E2E_CHROME,
  ...(process.platform === 'darwin' ? ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'] :
    process.platform === 'win32' ? [path.join(process.env.PROGRAMFILES || '', 'Google/Chrome/Application/chrome.exe'),
      path.join(process.env.LOCALAPPDATA || '', 'Google/Chrome/Application/chrome.exe')] :
      ['/usr/bin/google-chrome', '/usr/bin/google-chrome-stable', '/usr/bin/chromium'])];
const executable = candidates.find(p => p && fs.existsSync(p));
if (isolatedMac && !executable) throw new Error('Нужен отдельный Chromium: ./.venv/bin/python -m playwright install chromium');
if (!executable) throw new Error('Chrome не найден: задайте SLIDER_E2E_CHROME абсолютным путём');
const profileRoot = path.join(root, '.reports/e2e/profiles');
fs.mkdirSync(profileRoot, { recursive: true, mode: 0o700 });
const profile = fs.mkdtempSync(path.join(profileRoot, 'session-'));
const chrome = spawn(executable, ['--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
  `--user-data-dir=${profile}`, '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
  ...(process.env.SLIDER_E2E_HEADED === '1' ? [] : ['--headless=new']), 'about:blank'], { stdio: 'ignore' });
let chromeError;
chrome.on('error', e => { chromeError = e; });
let child;
let stopping = false;
async function cleanup() {
  if (stopping) return;
  stopping = true;
  for (const proc of [child, chrome]) {
    if (!proc || proc.exitCode !== null || proc.signalCode !== null) continue;
    proc.kill('SIGTERM');
    for (let i = 0; i < 30 && proc.exitCode === null && proc.signalCode === null; i++) await delay(100);
    if (proc.exitCode === null && proc.signalCode === null) { proc.kill('SIGKILL'); await delay(100); }
  }
  fs.rmSync(profile, { recursive: true, force: true });
}
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, async () => { await cleanup(); process.exit(0); });
try {
  const portFile = path.join(profile, 'DevToolsActivePort');
  for (let i = 0; !fs.existsSync(portFile); i++) {
    if (chromeError || chrome.exitCode !== null || i >= 150) throw new Error('Chrome/CDP не запустился за 15 секунд');
    await delay(100);
  }
  const port = Number(fs.readFileSync(portFile, 'utf8').split('\n')[0]);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Некорректный порт CDP');
  const env = { ...process.env, E2E_TELEMETRY_DISABLED: '1',
    SLIDER_E2E_CDP_URL: `http://127.0.0.1:${port}` };
  // Ключи провайдеров инструменту не нужны; модель работает в Codex/OpenCode.
  for (const key of Object.keys(env)) if (/(OPENAI|ANTHROPIC|GEMINI|GOOGLE|LITELLM|ROUTERAI|OPENROUTER|AI_GATEWAY).*(_KEY|_TOKEN)$/.test(key)) delete env[key];
  child = spawn(process.execPath, [path.join(root, 'tools/e2e-runtime/node_modules/e2e/dist/cli/bin.js'),
    'mcp', '--config', path.join(root, 'e2e.config.mjs'), '--target', 'web', '--max-sessions', '1'],
    { cwd: root, env, stdio: 'inherit' });
  const code = await new Promise((resolve, reject) => { child.once('error', reject); child.once('exit', c => resolve(c ?? 1)); });
  process.exitCode = code;
} finally { await cleanup(); }
