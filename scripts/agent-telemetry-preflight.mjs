#!/usr/bin/env node
// Проверка окружения без включения сбора и создания рабочей БД.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const storage = path.join(os.homedir(), '.local/state/slider-agent-telemetry');
const result = { schema_version: 1, collection_enabled_by_preflight: false, checks: {}, gaps: [] };

function check(name, action) {
  try { result.checks[name] = { status: 'PASS', ...action() }; }
  catch (error) {
    // Сообщения исключений могут содержать команды, пути и секреты.
    result.checks[name] = { status: 'FAILED', code: error.code || 'CHECK_FAILED' };
  }
}

for (const executable of ['node', 'bun', 'codex', 'opencode']) {
  check(executable, () => {
    const output = execFileSync(executable, ['--version'], { encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'pipe'] });
    const version = output.match(/\d+\.\d+\.\d+(?:[-+][\w.]+)?/)?.[0];
    if (!version) throw new Error('VERSION_UNKNOWN');
    return { version };
  });
}

check('codex_hook_configuration', () => {
  const config = JSON.parse(fs.readFileSync(path.join(root, '.codex/hooks.json'), 'utf8'));
  const events = Object.keys(config.hooks || {}).sort();
  result.gaps.push('CODEX_HOOK_TRUST_AND_LIVE_DELIVERY_NOT_VERIFIED');
  return { configured_events: events, live_delivery: 'NOT_VERIFIED' };
});

check('sqlite', () => {
  const sqlite = require('node:sqlite');
  const Database = sqlite.Database || sqlite.DatabaseSync;
  // Проба только в собственной временной папке на том же разделе, что storage.
  let ancestor = storage;
  while (!fs.existsSync(ancestor)) ancestor = path.dirname(ancestor);
  const directory = fs.mkdtempSync(path.join(ancestor, '.slider-telemetry-probe-'));
  fs.chmodSync(directory, 0o700);
  const filename = path.join(directory, 'probe.sqlite3');
  let writer;
  let contender;
  try {
    writer = new Database(filename);
    fs.chmodSync(filename, 0o600);
    const mode = writer.prepare('PRAGMA journal_mode = WAL').get().journal_mode;
    if (mode !== 'wal') throw new Error('WAL_UNAVAILABLE');
    writer.exec('CREATE TABLE probe (id INTEGER PRIMARY KEY); INSERT INTO probe VALUES (1)');
    contender = new Database(filename);
    contender.exec('PRAGMA busy_timeout = 20');
    writer.exec('BEGIN IMMEDIATE');
    const visible = contender.prepare('SELECT COUNT(*) AS n FROM probe').get().n;
    const start = performance.now();
    let busy = false;
    try { contender.exec('INSERT INTO probe VALUES (2)'); }
    catch (error) { busy = error.errcode === 5 || error.code === 'SQLITE_BUSY' || /locked/.test(error.message); }
    const elapsed = performance.now() - start;
    writer.exec('ROLLBACK');
    if (!busy || visible !== 1 || elapsed > 250) throw new Error('LOCK_CONTRACT_FAILED');
    contender.exec('INSERT INTO probe VALUES (2)');
    const rows = writer.prepare('SELECT COUNT(*) AS n FROM probe').get().n;
    if (rows !== 2) throw new Error('RECOVERY_FAILED');
    result.gaps.push('FILESYSTEM_LOCALITY_REQUIRES_MOUNT_INSPECTION');
    return { driver: 'node:sqlite', wal: mode, reader_during_write: true, busy_timeout_ms: 20,
      observed_busy_ms: Math.round(elapsed * 100) / 100, recovery: true,
      probe_removed: true, storage_device: fs.statSync(ancestor).dev };
  } finally {
    contender?.close();
    writer?.close();
    // Удаляется только созданная этим запуском папка с пробной БД.
    fs.rmSync(directory, { recursive: true });
  }
});

check('bun_sqlite', () => {
  const output = execFileSync('bun', ['-e',
    'const {Database}=require("bun:sqlite"); const db=new Database(":memory:"); db.exec("CREATE TABLE probe(id INTEGER)"); db.prepare("INSERT INTO probe VALUES (?)").run(1); console.log(db.prepare("SELECT COUNT(*) AS n FROM probe").get().n); db.close();'],
  { encoding: 'utf8', timeout: 10000, stdio: ['ignore', 'pipe', 'pipe'] });
  if (output.trim() !== '1') throw new Error('BUN_SQLITE_FAILED');
  return { driver: 'bun:sqlite' };
});

result.gaps.push('OPENCODE_NATIVE_EVENT_IDENTIFIERS_AND_LIVE_DELIVERY_NOT_VERIFIED');
result.gaps.push('TELEMETRY_OVERHEAD_NOT_MEASURED');
result.status = Object.values(result.checks).every((check) => check.status === 'PASS') ? 'PASS_WITH_GAPS' : 'FAILED';
console.log(JSON.stringify(result, null, 2));
if (result.status === 'FAILED') process.exitCode = 1;
