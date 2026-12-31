#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { execFileSync, spawn } from "node:child_process";
import { playwrightCli } from "./playwright-mcp-runtime.mjs";

const launchers = {
  "slider-context": "run-slider-context-mcp.sh",
  "qa-knowledge": "run-qa-knowledge-mcp.sh",
  playwright: "run-opencode-playwright-mcp.sh",
};

// Нативный запуск без WSL для checkout на обычной Windows-ФС (например, qa-pc
// после отказа от WSL). Профильные script-оверрайды здесь не применяются: они
// задают POSIX-пути целевого окружения WSL/macOS.
const directLaunchers = {
  "slider-context": contextPlan,
  "qa-knowledge": pythonPlan("qa_knowledge_mcp.py"),
  playwright: playwrightPlan,
};

function pythonPlan(module) {
  return ({ root, platform }) => {
    const python = path.join(root, ".venv", ...(platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]));
    try { fs.accessSync(python, platform === "win32" ? fs.constants.F_OK : fs.constants.X_OK); }
    catch { throw new Error(`VENV BLOCKED: не найден или не исполняется ${python}`); }
    return { command: python, args: [path.join(root, "scripts", module)], cwd: root };
  };
}

function contextPlan(options) {
  return pythonPlan("launch_slider_context_mcp.py")(options);
}

function playwrightPlan({ root }) {
  return {
    command: process.execPath,
    // Только установленный CLI: запуск не вызывает npm и не скачивает пакеты.
    args: [playwrightCli(root), "--browser", "chromium", "--headless", "--isolated", "--no-sandbox", "--viewport-size", "1920x1080"],
    cwd: root,
  };
}

export function launchPlan({ platform, root, component, profile = {} }) {
  if (!Object.hasOwn(launchers, component)) throw new Error("Неизвестный проектный MCP");
  const unc = platform === "win32" && root.match(/^\\\\wsl(?:\.localhost|\$)\\([^\\]+)\\(.+)$/i);
  if (platform === "win32" && !unc) {
    const native = directLaunchers[component];
    if (!native) {
      throw new Error("Проектный MCP на нативной Windows не поддерживается: требуется WSL-путь или запуск из Ubuntu");
    }
    return native({ root, platform });
  }
  const project = unc ? `/${unc[2].replaceAll("\\", "/")}` : root;
  if (!unc && !profile[component]?.script) {
    return directLaunchers[component]({ root: project, platform });
  }
  const script = profile[component]?.script || `${project}/scripts/${launchers[component]}`;
  if (!script.startsWith("/") || script.startsWith("/Volumes/") && unc) {
    throw new Error("Локальный MCP-профиль должен содержать абсолютный путь целевого окружения");
  }
  return unc
    ? { command: "wsl.exe", args: ["--distribution", unc[1], "--cd", project, "--exec", "sh", script] }
    : { command: "sh", args: [script], cwd: project };
}

// Локальный ignored-профиль MCP. В linked worktree писателя overlay может
// отсутствовать (создан до обновления скрипта или скопирован не был) — тогда
// берём профиль основного checkout, которому принадлежит окружение.
export function resolveProfilePath(root) {
  const local = path.join(root, ".opencode/mcp-local.json");
  if (fs.existsSync(local)) return local;
  try {
    const common = execFileSync("git", ["-C", root, "rev-parse", "--path-format=absolute", "--git-common-dir"], {
      encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 2000, windowsHide: true,
    }).trim();
    const main = path.resolve(path.dirname(common));
    const shared = path.join(main, ".opencode/mcp-local.json");
    if (main !== path.resolve(root) && fs.existsSync(shared)) return shared;
  } catch {
    // не git-репозиторий или git недоступен — остаётся локальный путь
  }
  return local;
}

export function main(component, useProfile = true) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const profilePath = useProfile ? resolveProfilePath(root) : null;
  const profile = profilePath && fs.existsSync(profilePath) ? JSON.parse(fs.readFileSync(profilePath, "utf8")) : {};
  const plan = launchPlan({ platform: process.platform, root, component, profile });
  const child = spawn(plan.command, plan.args, { cwd: plan.cwd, stdio: "inherit", shell: plan.shell === true, windowsHide: true });
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => child.kill(signal));
  child.on("error", (error) => { console.error(`MCP launcher: ${error.message}`); process.exitCode = 78; });
  child.on("exit", (code, signal) => { process.exitCode = code ?? (signal === "SIGINT" ? 130 : signal === "SIGTERM" ? 143 : 1); });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  // Shell-entrypoint уже выбран: повторное применение profile.script создало бы цикл.
  try { main(process.argv[2], process.argv[3] !== "--default-launcher"); }
  catch (error) { console.error(`MCP launcher: ${error.message}`); process.exitCode = 78; }
}
