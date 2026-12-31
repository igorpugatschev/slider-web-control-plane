import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { configureText, launchPlan, resolveExecutable, validateGraph } from "../run-graphify-mcp.mjs";

test("проектная настройка идемпотентна и сохраняет соседние MCP и параметры", () => {
  const original = 'model = "fixture"\n\n[mcp_servers.other]\ncommand = "other"\n';
  const root = "C:\\рабочая папка\\control";
  const configured = configureText(original, root, "C:\\Program Files\\node.exe");
  assert.ok(configured.startsWith(original));
  assert.equal(configureText(configured, root, "C:\\Program Files\\node.exe"), configured);
  const withNext = configured + 'custom = "keep"\n\n[mcp_servers.next]\nurl = "https://example.test"\n';
  const changed = configureText(withNext, "/new/root", "/bin/node");
  assert.ok(changed.endsWith('[mcp_servers.next]\nurl = "https://example.test"\n'));
  assert.equal((changed.match(/\[mcp_servers.graphify\]/g) ?? []).length, 1);
  assert.ok(changed.includes(JSON.stringify(path.join("/new/root", "scripts/run-graphify-mcp.mjs"))));
  assert.ok(changed.includes('custom = "keep"'));
});

test("launcher использует локальный executable с пробелами и сохраняет протокол stdio", t => {
  const root = mkdtempSync(path.join(os.tmpdir(), "graphify mcp-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const bin = path.join(root, ".venv", "Scripts");
  mkdirSync(bin, { recursive: true });
  const executable = path.join(bin, "python.exe");
  writeFileSync(executable, "fixture");
  const plan = launchPlan({ root, home: root, platform: "win32", env: { PATH: "", KEEP: "fixture" } });
  assert.equal(plan.command, executable);
  assert.equal(plan.cwd, root);
  assert.deepEqual(plan.args, [path.join(root, "scripts/graphify_mcp.py"), plan.graph]);
  assert.throws(() => launchPlan({ root, env: { GRAPHIFY_MCP_EXECUTABLE: "custom" } }), /обходит проектный адаптер/);
  assert.equal(plan.env.GRAPHIFY_QUERY_LOG_DISABLE, "1");
  assert.equal(plan.env.KEEP, "fixture");
  assert.equal(plan.shell, undefined);
  assert.throws(() => resolveExecutable("graphify-mcp", { root, home: root, platform: "win32", env: { GRAPHIFY_MCP_EXECUTABLE: path.join(root, "missing.exe") } }), /GRAPHIFY BLOCKED/);
});

test("отсутствующий, пустой и повреждённый граф не объявляется готовым", t => {
  const root = mkdtempSync(path.join(os.tmpdir(), "graphify graph-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const file = path.join(root, "graph.json");
  assert.throws(() => validateGraph(file), /--refresh/);
  writeFileSync(file, JSON.stringify({ nodes: [], links: [] }));
  assert.throws(() => validateGraph(file), /граф пуст/);
  writeFileSync(file, "{");
  assert.throws(() => validateGraph(file));
  writeFileSync(file, JSON.stringify({ nodes: [{ id: "fixture" }], links: [] }));
  assert.equal(validateGraph(file), 1);
});
