import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import path from "node:path";
import { test } from "node:test";
import { launchPlan, resolveProfilePath } from "../run-opencode-project-mcp.mjs";

const repository = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const tempRoot = path.join(repository, ".reports/interface-unification/test-tmp");
mkdirSync(tempRoot, { recursive: true });

test("Windows UNC запускает sh внутри правильного WSL без CMD", () => {
  for (const hostname of ["wsl.localhost", "wsl$"]) {
    assert.deepEqual(launchPlan({ platform: "win32", root: `\\\\${hostname}\\Ubuntu\\home\\unix\\control`, component: "slider-context" }), {
      command: "wsl.exe", args: ["--distribution", "Ubuntu", "--cd", "/home/unix/control", "--exec", "sh", "/home/unix/control/scripts/run-slider-context-mcp.sh"],
    });
  }
});

test("Playwright использует launcher внутри Ubuntu, а не Windows CMD из UNC", () => {
  const plan = launchPlan({ platform: "win32", root: "\\\\wsl.localhost\\Ubuntu\\home\\unix\\control", component: "playwright" });
  assert.equal(plan.command, "wsl.exe");
  assert.equal(plan.args.at(-1), "/home/unix/control/scripts/run-opencode-playwright-mcp.sh");
});

test("нативная Windows запускает slider-context из локального .venv без WSL", () => {
  const root = mkdtempSync(path.join(tempRoot, "project-mcp-native-"));
  try {
    mkdirSync(path.join(root, ".venv", "Scripts"), { recursive: true });
    writeFileSync(path.join(root, ".venv", "Scripts", "python.exe"), "");
    assert.deepEqual(
      launchPlan({ platform: "win32", root, component: "slider-context" }),
      {
        command: path.join(root, ".venv", "Scripts", "python.exe"),
        args: [path.join(root, "scripts", "launch_slider_context_mcp.py")],
        cwd: root,
      },
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("нативная Windows запускает qa-knowledge из локального .venv", () => {
  const root = mkdtempSync(path.join(tempRoot, "qa-knowledge-native-"));
  try {
    mkdirSync(path.join(root, ".venv", "Scripts"), { recursive: true });
    writeFileSync(path.join(root, ".venv", "Scripts", "python.exe"), "");
    assert.deepEqual(
      launchPlan({ platform: "win32", root, component: "qa-knowledge" }),
      {
        command: path.join(root, ".venv", "Scripts", "python.exe"),
        args: [path.join(root, "scripts", "qa_knowledge_mcp.py")],
        cwd: root,
      },
    );
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("Windows UNC запускает qa-knowledge через POSIX-лончер", () => {
  const plan = launchPlan({ platform: "win32", root: "\\\\wsl.localhost\\Ubuntu\\home\\unix\\control", component: "qa-knowledge" });
  assert.equal(plan.command, "wsl.exe");
  assert.equal(plan.args.at(-1), "/home/unix/control/scripts/run-qa-knowledge-mcp.sh");
});

test("нативная Windows запускает локальный CLI через Node без shell", (t) => {
  const root = launcherFixture(t);
  const cli = runtimeFixture(root, "");
  const plan = launchPlan({ platform: "win32", root, component: "playwright" });
  assert.equal(plan.command, process.execPath);
  assert.equal(plan.shell, undefined);
  assert.deepEqual(plan.args, [cli, "--browser", "chromium", "--headless", "--isolated", "--no-sandbox", "--viewport-size", "1920x1080"]);
  assert.equal(plan.cwd, root);
});

test("нативная Windows без .venv даёт VENV BLOCKED, а не попытку WSL", () => {
  const root = mkdtempSync(path.join(tempRoot, "project-mcp-novenv-"));
  try {
    assert.throws(() => launchPlan({ platform: "win32", root, component: "slider-context" }), /VENV BLOCKED/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("неизвестный MCP, чужой Windows checkout и некорректный локальный профиль отклоняются", () => {
  assert.throws(() => launchPlan({ platform: "linux", root: "/tmp/project", component: "other" }));
});

test("linked worktree без overlay использует профиль основного checkout", (t) => {
  const root = mkdtempSync(path.join(tempRoot, "project-mcp-profile-"));
  const worktree = `${root}-writer`;
  writeFileSync(path.join(root, "README.md"), "fixture\n");
  execFileSync("git", ["-C", root, "init", "-q"]);
  execFileSync("git", ["-C", root, "-c", "user.name=QA", "-c", "user.email=qa@example.test", "add", "-A"]);
  execFileSync("git", ["-C", root, "-c", "user.name=QA", "-c", "user.email=qa@example.test", "commit", "-qm", "fixture"]);
  // Overlay остаётся незатреканным и не попадает в worktree автоматически.
  mkdirSync(path.join(root, ".opencode"), { recursive: true });
  writeFileSync(path.join(root, ".opencode/mcp-local.json"), JSON.stringify({ "slider-context": { script: "/tmp/launch.sh" } }));
  execFileSync("git", ["-C", root, "worktree", "add", "--detach", "-q", worktree, "HEAD"]);
  t.after(() => {
    try {
      execFileSync("git", ["-C", root, "worktree", "remove", "--force", worktree], { stdio: "ignore" });
    } catch {
      // каталог мог быть уже удалён
    }
    rmSync(worktree, { recursive: true, force: true });
    rmSync(root, { recursive: true, force: true });
  });

  assert.equal(resolveProfilePath(worktree), path.join(root, ".opencode/mcp-local.json"));

  mkdirSync(path.join(worktree, ".opencode"), { recursive: true });
  writeFileSync(path.join(worktree, ".opencode/mcp-local.json"), "{}");
  assert.equal(resolveProfilePath(worktree), path.join(worktree, ".opencode/mcp-local.json"));
});

test("вне git используется локальный путь профиля", () => {
  const plain = mkdtempSync(path.join(tempRoot, "project-mcp-plain-"));
  try {
    assert.equal(resolveProfilePath(plain), path.join(plain, ".opencode/mcp-local.json"));
  } finally {
    rmSync(plain, { recursive: true, force: true });
  }
});

function launcherFixture(t) {
  const root = mkdtempSync(path.join(tempRoot, "launcher with spaces-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(path.join(root, "scripts"));
  for (const name of ["run-opencode-project-mcp.mjs", "playwright-mcp-runtime.mjs", "setup-playwright-mcp.mjs", "run-slider-context-mcp.sh", "run-qa-knowledge-mcp.sh", "run-opencode-playwright-mcp.sh", "launch_slider_context_mcp.py"]) {
    copyFileSync(path.join(repository, "scripts", name), path.join(root, "scripts", name));
  }
  return root;
}

function runtimeFixture(root, source, version = "0.0.83") {
  const runtime = path.join(root, "tools/playwright-mcp-runtime");
  const installed = path.join(runtime, "node_modules/@playwright/mcp");
  mkdirSync(installed, { recursive: true });
  copyFileSync(path.join(repository, "tools/playwright-mcp-runtime/package.json"), path.join(runtime, "package.json"));
  writeFileSync(path.join(installed, "package.json"), JSON.stringify({ version }));
  const cli = path.join(installed, "cli.js");
  writeFileSync(cli, source);
  return cli;
}

test("POSIX Node и shell передают одинаковые CA/stdin/stdout/stderr и exit code сервера", { skip: process.platform === "win32" }, (t) => {
  const root = launcherFixture(t);
  mkdirSync(path.join(root, ".venv/bin"), { recursive: true });
  symlinkSync(path.join(repository, ".venv/bin/python"), path.join(root, ".venv/bin/python"));
  writeFileSync(path.join(root, "scripts/slider_context_mcp.py"), `import json, os, sys
print(json.dumps([os.environ.get("SSL_CERT_FILE"), os.environ.get("REQUESTS_CA_BUNDLE"), sys.stdin.read()]))
print("server diagnostic", file=sys.stderr)
sys.exit(23)
`);
  const plan = launchPlan({ platform: process.platform, root, component: "slider-context" });
  assert.equal(plan.command, path.join(root, ".venv/bin/python"));
  for (const requests of ["", "/custom/requests.pem"]) {
    for (const [command, args] of [
      [process.execPath, [path.join(root, "scripts/run-opencode-project-mcp.mjs"), "slider-context"]],
      ["sh", [path.join(root, "scripts/run-slider-context-mcp.sh")]],
    ]) {
      const result = spawnSync(command, args, { encoding: "utf8", input: "stdio payload", env: { ...process.env, SSL_CERT_FILE: "/custom/ssl.pem", REQUESTS_CA_BUNDLE: requests } });
      assert.equal(result.status, 23, result.stderr);
      assert.deepEqual(JSON.parse(result.stdout), ["/custom/ssl.pem", requests || "/custom/ssl.pem", "stdio payload"]);
      assert.equal(result.stderr.trim(), "server diagnostic");
    }
  }
  const result = spawnSync(plan.command, plan.args, { encoding: "utf8", input: "auto CA", env: { ...process.env, SSL_CERT_FILE: "", REQUESTS_CA_BUNDLE: "" } });
  const bundle = ["/etc/ssl/cert.pem", "/opt/homebrew/etc/ca-certificates/cert.pem", "/etc/ssl/certs/ca-certificates.crt"].find(existsSync) || "";
  assert.equal(result.status, 23, result.stderr);
  assert.deepEqual(JSON.parse(result.stdout), [bundle, bundle, "auto CA"]);
  assert.deepEqual(launchPlan({ platform: "darwin", root, component: "slider-context", profile: { "slider-context": { script: "/custom/context.sh" } } }), { command: "sh", args: ["/custom/context.sh"], cwd: root });
});

test("Playwright shell и Node используют закреплённые аргументы и обходят повторное применение профиля", { skip: process.platform === "win32" }, (t) => {
  const root = launcherFixture(t);
  runtimeFixture(root, `console.log(JSON.stringify(process.argv.slice(2))); process.exit(19);\n`);
  mkdirSync(path.join(root, ".opencode"));
  writeFileSync(path.join(root, ".opencode/mcp-local.json"), JSON.stringify({ playwright: { script: path.join(root, "scripts/run-opencode-playwright-mcp.sh") } }));
  for (const [command, args] of [
    [process.execPath, [path.join(root, "scripts/run-opencode-project-mcp.mjs"), "playwright"]],
    ["sh", [path.join(root, "scripts/run-opencode-playwright-mcp.sh")]],
  ]) {
    const result = spawnSync(command, args, { encoding: "utf8", timeout: 5000, env: { ...process.env, OPENCODE_NPX: "/must-not-be-used" } });
    assert.equal(result.status, 19, result.stderr);
    assert.deepEqual(JSON.parse(result.stdout), ["--browser", "chromium", "--headless", "--isolated", "--no-sandbox", "--viewport-size", "1920x1080"]);
  }
});

test("Node передаёт SIGTERM серверу и возвращает его код", { skip: process.platform === "win32", timeout: 10000 }, async (t) => {
  const root = launcherFixture(t);
  runtimeFixture(root, `process.on("SIGTERM", () => process.exit(42)); setInterval(() => {}, 1000); console.log("ready");\n`);
  const child = spawn(process.execPath, [path.join(root, "scripts/run-opencode-project-mcp.mjs"), "playwright"], { stdio: ["ignore", "pipe", "pipe"] });
  t.after(() => child.kill("SIGTERM"));
  const exited = once(child, "exit");
  await once(child.stdout, "data");
  child.kill("SIGTERM");
  assert.deepEqual(await exited, [42, null]);
});

test("отсутствующий или неверный runtime блокирует запуск без скачивания и stdout", (t) => {
  const root = launcherFixture(t);
  for (const state of ["missing", "wrong-version", "missing-cli"]) {
    if (state === "wrong-version") runtimeFixture(root, "", "0.0.1");
    if (state === "missing-cli") rmSync(runtimeFixture(root, ""));
    for (const args of [
      [path.join(root, "scripts/run-opencode-project-mcp.mjs"), "playwright"],
      [path.join(root, "scripts/setup-playwright-mcp.mjs")],
    ]) {
      const result = spawnSync(process.execPath, args, { encoding: "utf8", env: { ...process.env, PATH: "" } });
      assert.equal(result.status, 78, result.stderr);
      assert.equal(result.stdout, "");
      assert.match(result.stderr, /PLAYWRIGHT RUNTIME BLOCKED:.*setup-playwright-mcp.mjs --apply/);
    }
  }
});
