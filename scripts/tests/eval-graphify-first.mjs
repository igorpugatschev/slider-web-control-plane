#!/usr/bin/env node
// Tool-evals навыка через настоящий stdio MCP; модель и платный API не вызываются.
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { spawn } from "node:child_process";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const suite = JSON.parse(fs.readFileSync(path.join(root, "agents/slider-ai-qa/skills/graphify-first/evals/evals.json"), "utf8"));
const registry = JSON.parse(fs.readFileSync(path.join(root, ".reports/graphify/workspace/registry.json"), "utf8"));
const entry = registry.repositories.find(item => item.name === "slider-web-control-plane");
assert.equal(entry?.status, "READY", "Нужен READY граф control-plane");
const child = spawn(process.execPath, [path.join(root, "scripts/run-graphify-mcp.mjs")], {
  cwd: root, stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
});
const pending = new Map();
let nextID = 0;
let stderr = "";
child.stderr.on("data", data => { stderr = (stderr + data.toString()).slice(-3000); });
const lines = readline.createInterface({ input: child.stdout });
lines.on("line", line => {
  let result;
  try { result = JSON.parse(line); } catch { return; }
  const call = pending.get(result.id);
  if (!call) return;
  clearTimeout(call.timer);
  pending.delete(result.id);
  if (result.error) call.reject(new Error(JSON.stringify(result.error)));
  else call.resolve(result.result);
});
function request(method, params) {
  const id = ++nextID;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => { pending.delete(id); reject(new Error(`MCP timeout: ${method}; ${stderr}`)); }, 60000);
    pending.set(id, { resolve, reject, timer });
    child.stdin.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }) + "\n");
  });
}
child.on("error", error => {
  for (const call of pending.values()) { clearTimeout(call.timer); call.reject(error); }
  pending.clear();
});
const report = { suite: suite.skill_name, type: suite.eval_type, project_path: entry.project_path, results: [] };
try {
  await request("initialize", { protocolVersion: "2024-11-05", capabilities: {}, clientInfo: { name: "graphify-first-evals", version: "1" } });
  child.stdin.write(JSON.stringify({ jsonrpc: "2.0", method: "notifications/initialized" }) + "\n");
  const inventory = await request("tools/list", {});
  const available = new Set(inventory.tools.map(tool => tool.name));
  assert.ok(available.has("graph_stats"));
  const stats = await request("tools/call", { name: "graph_stats", arguments: { project_path: entry.project_path } });
  assert.ok(!stats.isError, JSON.stringify(stats));
  assert.match(JSON.stringify(stats), /Nodes: [1-9]/);
  for (const item of suite.evals) {
    try {
      assert.ok(available.has(item.tool), item.tool);
      const result = await request("tools/call", { name: item.tool, arguments: { ...item.arguments, project_path: entry.project_path } });
      assert.ok(!result.isError, JSON.stringify(result));
      const text = (result.content ?? []).filter(block => block.type === "text").map(block => block.text).join("\n");
      for (const token of item.must_contain ?? []) assert.ok(text.includes(token), `Нет ${token}: ${text}`);
      if (item.must_match) assert.match(text, new RegExp(item.must_match, "i"));
      if (item.source_file) {
        const source = fs.readFileSync(path.join(root, item.source_file), "utf8");
        assert.ok(source.includes(item.source_contains), item.source_file);
      }
      report.results.push({ id: item.id, status: "PASS", tool: item.tool, fallback_reason: item.fallback_reason ?? null, evidence: text.slice(0, 2200) });
      console.log(`EVAL ${item.id}: PASS — ${item.tool}`);
    } catch (error) {
      report.results.push({ id: item.id, status: "FAIL", error: error.message });
      console.error(`EVAL ${item.id}: FAIL — ${error.message}`);
    }
  }
  process.exitCode = report.results.every(item => item.status === "PASS") ? 0 : 1;
} finally {
  for (const call of pending.values()) clearTimeout(call.timer);
  lines.close();
  child.stdin.end();
  child.kill();
  const destination = path.join(root, ".reports/graphify/skill-evals.json");
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  fs.writeFileSync(destination, JSON.stringify(report, null, 2) + "\n");
}
