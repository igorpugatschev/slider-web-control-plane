#!/usr/bin/env node
// Проектный запуск штатного Graphify MCP; stdout зарезервирован под JSON-RPC.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { graphifyRepositoryPaths } from "./lib/graphify-paths.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const declaration = JSON.parse(fs.readFileSync(path.join(ROOT, "configs/mcp/graphify.json"), "utf8"));

export function resolveExecutable(name, { root = ROOT, home = os.homedir(), platform = process.platform, env = process.env } = {}) {
  const executable = platform === "win32" ? `${name}.exe` : name;
  const override = env[name === "graphify-mcp" ? "GRAPHIFY_MCP_EXECUTABLE" : "GRAPHIFY_EXECUTABLE"];
  const candidates = override ? [override] : [
    path.join(root, ".venv", platform === "win32" ? "Scripts" : "bin", executable),
    path.join(home, ".local", "bin", executable),
    ...(env.PATH ?? "").split(platform === "win32" ? ";" : ":").filter(Boolean).map(dir => path.join(dir, executable)),
  ];
  const found = candidates.find(candidate => fs.existsSync(candidate) && fs.statSync(candidate).isFile());
  if (!found) throw new Error(`GRAPHIFY BLOCKED: не найден ${name}; установка описана в docs/graphify-mcp.md`);
  return path.resolve(found);
}

export function launchPlan(options = {}) {
  const root = options.root ?? ROOT;
  const env = options.env ?? process.env;
  if (env.GRAPHIFY_MCP_EXECUTABLE) throw new Error("GRAPHIFY BLOCKED: GRAPHIFY_MCP_EXECUTABLE обходит проектный адаптер; удалите override");
  const command = path.join(root, ".venv", (options.platform ?? process.platform) === "win32" ? "Scripts/python.exe" : "bin/python");
  if (!fs.existsSync(command)) throw new Error("VENV BLOCKED: отсутствует проектный Python");
  const graph = graphifyRepositoryPaths("slider-web-control-plane", root, declaration).graph;
  return {
    command, graph,
    args: [path.join(root, "scripts/graphify_mcp.py"), graph],
    cwd: root,
    env: { ...env, GRAPHIFY_OUT: declaration.project_graph_directory, GRAPHIFY_QUERY_LOG_DISABLE: "1", GRAPHIFY_MAX_CONTEXTS: "2", GRAPHIFY_MAX_WORKERS: "2" },
  };
}

function configurationBlock(root, node) {
  const quote = value => JSON.stringify(value);
  return `[mcp_servers.graphify]\ncommand = ${quote(node)}\nargs = [${quote(path.join(root, declaration.launcher))}]\ncwd = ${quote(root)}\nenabled = true\nstartup_timeout_sec = 30\ntool_timeout_sec = 60\n`;
}

function tomlWriter(request) {
  const python = path.join(ROOT, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  if (!fs.existsSync(python)) throw new Error("VENV BLOCKED: отсутствует проектный Python");
  const result = spawnSync(python, [path.join(ROOT, "scripts/codex_toml_writer.py")], {
    input: JSON.stringify(request), encoding: "utf8", windowsHide: true,
  });
  if (result.error) throw result.error;
  if (result.status !== 0) throw new Error(`GRAPHIFY CONFIG BLOCKED: ${result.stderr}`);
  return result.stdout;
}

export function configureText(original, root = ROOT, node = process.execPath) {
  return tomlWriter({ mode: "text", original, header: "[mcp_servers.graphify]", block: configurationBlock(root, node) });
}

export function validateGraph(file) {
  if (!fs.existsSync(file)) throw new Error("GRAPHIFY BLOCKED: граф отсутствует; выполните node scripts/run-graphify-mcp.mjs --refresh");
  const graph = JSON.parse(fs.readFileSync(file, "utf8"));
  if (!Array.isArray(graph.nodes) || graph.nodes.length === 0 || !Array.isArray(graph.links ?? graph.edges)) {
    throw new Error("GRAPHIFY BLOCKED: граф пуст или имеет неподдерживаемую структуру");
  }
  return graph.nodes.length;
}

export function main(args = process.argv.slice(2)) {
  if (args.length > 1 || args.some(arg => !["--check", "--configure", "--refresh"].includes(arg))) {
    throw new Error("Использование: node scripts/run-graphify-mcp.mjs [--check|--configure|--refresh]");
  }
  const plan = launchPlan();
  if (args[0] === "--refresh") {
    const result = spawnSync(process.execPath, [path.join(ROOT, "scripts/graphify-workspace.mjs"), "--refresh", "slider-web-control-plane"], {
      cwd: ROOT, stdio: ["ignore", "inherit", "inherit"], windowsHide: true,
    });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`GRAPHIFY UPDATE BLOCKED: код ${result.status}`);
    validateGraph(plan.graph);
    return;
  }
  const nodes = validateGraph(plan.graph);
  if (args[0] === "--check") {
    console.log(JSON.stringify({ status: "PASS", command: plan.command, graph: plan.graph, nodes }));
    return;
  }
  if (args[0] === "--configure") {
    const file = path.join(ROOT, ".codex", "config.toml");
    tomlWriter({ mode: "write", config_path: file, header: "[mcp_servers.graphify]", block: configurationBlock(ROOT, process.execPath) });
    console.log("GRAPHIFY MCP: проектное подключение Codex настроено");
    return;
  }
  const child = spawn(plan.command, plan.args, { cwd: plan.cwd, env: plan.env, stdio: "inherit", windowsHide: true });
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
  child.on("error", error => { console.error(`GRAPHIFY MCP: ${error.message}`); process.exitCode = 78; });
  child.on("exit", code => { process.exitCode = code ?? 1; });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(); }
  catch (error) { console.error(error.message); process.exitCode = 78; }
}
