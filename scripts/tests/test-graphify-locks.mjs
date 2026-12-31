import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import test from "node:test";
import { acquireFileLock, lockIsStale, withFileLock } from "../graphify-workspace.mjs";

const moduleURL = new URL("../graphify-workspace.mjs", import.meta.url).href;
function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "graphify-locks-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  return root;
}
function child(t, script) {
  const process = spawn(globalThis.process.execPath, ["--input-type=module", "-e", script], {
    stdio: ["ignore", "pipe", "pipe", "ipc"], windowsHide: true,
  });
  t.after(() => { if (process.exitCode === null) process.kill(); });
  let stderr = "";
  process.stderr.on("data", data => { stderr += data; });
  const ready = once(process, "message");
  const done = once(process, "exit").then(([code]) => ({ code, stderr }));
  return { process, ready, done };
}

test("второй процесс не получает lock одного графа и не меняет владельца", async t => {
  const file = path.join(fixture(t), ".refresh.lock");
  const holder = child(t, `import { acquireFileLock } from ${JSON.stringify(moduleURL)};
    const release=acquireFileLock(${JSON.stringify(file)});
    process.on('message',()=>{ release(); process.disconnect(); }); process.send('held');`);
  await holder.ready;
  const owner = fs.readFileSync(file, "utf8");
  const contender = spawnSync(process.execPath, ["--input-type=module", "-e",
    `import { acquireFileLock } from ${JSON.stringify(moduleURL)}; acquireFileLock(${JSON.stringify(file)});`], { encoding: "utf8", windowsHide: true });
  assert.equal(contender.status, 1);
  assert.match(contender.stderr, /GRAPHIFY LOCKED/);
  assert.equal(fs.readFileSync(file, "utf8"), owner);
  holder.process.send("release");
  assert.equal((await holder.done).code, 0);
  assert.equal(fs.existsSync(file), false);
  acquireFileLock(file)();
});

test("ошибка операции освобождает свой lock; чужой lock не удаляется", t => {
  const file = path.join(fixture(t), ".refresh.lock");
  assert.throws(() => withFileLock(file, () => { throw new Error("ошибка extractor"); }), /ошибка extractor/);
  const release = acquireFileLock(file);
  fs.writeFileSync(file, "чужой владелец");
  assert.throws(release, /OWNER CHANGED/);
  assert.equal(fs.readFileSync(file, "utf8"), "чужой владелец");
});

test("исчезновение lock между захватом и проверкой не разрешает удалять нового владельца", t => {
  const file = path.join(fixture(t), "registry.json.lock");
  const release = acquireFileLock(file);
  release();
  assert.equal(lockIsStale(file), false);
});

test("registry сохраняет записи двух процессов, ожидающих один общий lock", async t => {
  const file = path.join(fixture(t), "registry.json");
  fs.writeFileSync(file, JSON.stringify({ schema_version: 1, repositories: [{ name: "existing", status: "READY" }] }));
  const release = acquireFileLock(`${file}.lock`);
  t.after(() => { if (fs.existsSync(`${file}.lock`)) release(); });
  const writers = ["first", "second"].map(name => child(t, `
    import { updateRegistryEntry } from ${JSON.stringify(moduleURL)};
    process.send('ready');
    updateRegistryEntry(${JSON.stringify(file)}, ${JSON.stringify({ name, status: "READY" })});
    process.disconnect();`));
  await Promise.all(writers.map(writer => writer.ready));
  release();
  for (const writer of writers) {
    const result = await writer.done;
    assert.equal(result.code, 0, result.stderr);
  }
  const registry = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.deepEqual(registry.repositories.map(entry => entry.name).sort(), ["existing", "first", "second"]);
  assert.equal(fs.existsSync(`${file}.lock`), false);
  assert.ok(!fs.readdirSync(path.dirname(file)).some(name => name.endsWith(".tmp")));
});

test("registry-lock имеет ограниченное ожидание и не крадёт аварийный lock", t => {
  const file = path.join(fixture(t), "registry.json.lock");
  fs.writeFileSync(file, JSON.stringify({ pid: 0, host: "fixture" }));
  assert.throws(() => acquireFileLock(file, { timeoutMs: 25 }), /GRAPHIFY LOCKED/);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).pid, 0);
});

test("мёртвый lock того же host крадётся после grace: сессия не блокирует работу", async t => {
  const file = path.join(fixture(t), ".refresh.lock");
  const dead = child(t, `process.send('ready'); process.disconnect();`);
  await dead.ready;
  await dead.done; // владелец гарантированно завершился
  const started = new Date(Date.now() - 6 * 60_000).toISOString();
  fs.writeFileSync(file, JSON.stringify({ pid: dead.process.pid, host: os.hostname(), started_at: started }));
  const release = acquireFileLock(file);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).pid, process.pid);
  release();
  assert.equal(fs.existsSync(file), false);
});

test("свежий lock живого pid и чужого host не крадётся", t => {
  const file = path.join(fixture(t), ".refresh.lock");
  fs.writeFileSync(file, JSON.stringify({ pid: process.pid, host: "чужой-хост", started_at: new Date().toISOString() }));
  assert.throws(() => acquireFileLock(file, { timeoutMs: 25 }), /GRAPHIFY LOCKED/);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).host, "чужой-хост");
});

test("суточный lock чужого host крадётся: параллельные ПК не блокируются навсегда", t => {
  const file = path.join(fixture(t), ".refresh.lock");
  fs.writeFileSync(file, JSON.stringify({
    pid: 1, host: "чужой-хост",
    started_at: new Date(Date.now() - 25 * 60 * 60_000).toISOString()}));
  const release = acquireFileLock(file);
  release();
  assert.equal(fs.existsSync(file), false);
});
