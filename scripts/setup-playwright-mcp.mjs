#!/usr/bin/env node
// Диагностика: node scripts/setup-playwright-mcp.mjs
// Установка по lockfile: node scripts/setup-playwright-mcp.mjs --apply
// Браузеры не устанавливаются; setup не меняет клиентские MCP-конфиги.
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
import { playwrightCli } from "./playwright-mcp-runtime.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
try {
  if (Number(process.versions.node.split(".")[0]) < 20) throw new Error("Нужен Node 20+");
  if (process.argv.slice(2).some(arg => arg !== "--apply")) throw new Error("Использование: node scripts/setup-playwright-mcp.mjs [--apply]");
  if (process.argv.includes("--apply")) {
    const result = spawnSync(process.platform === "win32" ? "npm.cmd" : "npm",
      ["ci", "--ignore-scripts", "--no-audit", "--no-fund"],
      { cwd: path.join(root, "tools/playwright-mcp-runtime"), stdio: "inherit", shell: process.platform === "win32" });
    if (result.error) throw result.error;
    if (result.status !== 0) process.exit(result.status || 1);
  }
  playwrightCli(root);
  console.log("PASS: закреплённый Playwright MCP установлен; браузер не проверялся");
} catch (error) {
  console.error(error.message);
  process.exitCode = 78;
}
