import fs from "node:fs";
import path from "node:path";

// Единственная проверка установленного runtime для launcher и setup-диагностики.
export function playwrightCli(root) {
  const runtime = path.join(root, "tools/playwright-mcp-runtime");
  try {
    const manifest = JSON.parse(fs.readFileSync(path.join(runtime, "package.json"), "utf8"));
    const installed = path.join(runtime, "node_modules/@playwright/mcp");
    const pkg = JSON.parse(fs.readFileSync(path.join(installed, "package.json"), "utf8"));
    if (pkg.version !== manifest.dependencies["@playwright/mcp"]) throw new Error("версия не совпадает");
    const cli = path.join(installed, "cli.js");
    fs.accessSync(cli, fs.constants.R_OK);
    return cli;
  } catch (error) {
    throw new Error(`PLAYWRIGHT RUNTIME BLOCKED: ${error.message}; выполните node scripts/setup-playwright-mcp.mjs --apply`);
  }
}
