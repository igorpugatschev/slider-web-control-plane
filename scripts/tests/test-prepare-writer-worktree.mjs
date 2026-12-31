import assert from "node:assert/strict";
import { copyFileSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";

const sourceScript = new URL("../prepare-writer-worktree.sh", import.meta.url);
const sourceGitignore = new URL("../../.gitignore", import.meta.url);
const runtimePaths = [
  ".opencode/llm",
  ".opencode/node_modules",
  "tools/playwright-mcp-runtime/node_modules",
  "tools/e2e-runtime/node_modules",
  "tools/agent-desktop-runtime/node_modules",
];

function run(command, args, options = {}) {
  const result = spawnSync(command, args, { encoding: "utf8", ...options });
  assert.equal(result.status, 0, `${command} ${args.join(" ")}\n${result.stderr}`);
  return result.stdout;
}

function fixture() {
  const root = mkdtempSync(join(tmpdir(), "writer-worktree-test-"));
  const repo = join(root, "slider-web-control-plane");
  const worktrees = join(root, ".worktrees");
  mkdirSync(join(repo, "scripts"), { recursive: true });
  copyFileSync(sourceScript, join(repo, "scripts/prepare-writer-worktree.sh"));
  run("git", ["init", "-b", "main"], { cwd: repo });
  run("git", ["config", "user.name", "QA Test"], { cwd: repo });
  run("git", ["config", "user.email", "qa@example.invalid"], { cwd: repo });
  writeFileSync(join(repo, "README.md"), "fixture\n");
  copyFileSync(sourceGitignore, join(repo, ".gitignore"));
  run("git", ["add", "README.md", ".gitignore"], { cwd: repo });
  run("git", ["commit", "-m", "fixture"], { cwd: repo });
  const head = run("git", ["rev-parse", "HEAD"], { cwd: repo }).trim();
  run("git", ["update-ref", "refs/remotes/origin/main", head], { cwd: repo });

  mkdirSync(join(repo, ".venv/bin"), { recursive: true });
  writeFileSync(join(repo, ".venv/bin/python"), "#!/bin/sh\nexit 0\n");
  writeFileSync(join(repo, ".env"), "SAMPLE_VALUE=1\n");
  mkdirSync(join(repo, ".opencode"), { recursive: true });
  writeFileSync(join(repo, ".opencode/gitlab-token"), "fixture-token\n");
  writeFileSync(join(repo, ".opencode/mcp-local.json"), '{"slider-context":{"script":"/tmp/connect.sh"}}\n');
  writeFileSync(join(repo, "opencode.jsonc"), '{"autoupdate":true}\n');
  for (const runtime of runtimePaths) {
    mkdirSync(join(repo, runtime), { recursive: true });
    writeFileSync(join(repo, runtime, "marker"), "runtime\n");
  }

  return { root, repo, worktrees, script: join(repo, "scripts/prepare-writer-worktree.sh") };
}

function envFor(worktrees) {
  return { ...process.env, SLIDER_CONTROL_WORKTREES_ROOT: worktrees };
}

test("dry-run показывает создание и не создаёт worktree", () => {
  const { repo, worktrees, script } = fixture();
  const output = run("sh", [script, "--dry-run", "codex"], { cwd: repo, env: envFor(worktrees) });
  assert.match(output, /status=WOULD_CREATE/);
  assert.match(output, /branch=writers\/codex/);
  assert.equal(existsSync(join(worktrees, "slider-web-control-plane-codex")), false);
});

test("создаёт worktree с runtime-файлами и повторно использует его", () => {
  const { repo, worktrees, script } = fixture();
  const target = join(worktrees, "slider-web-control-plane-codex");
  const first = run("sh", [script, "codex"], { cwd: repo, env: envFor(worktrees) });
  assert.match(first, /status=CREATED/);
  assert.equal(run("git", ["branch", "--show-current"], { cwd: target }).trim(), "writers/codex");
  const upstream = spawnSync("git", ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], {
    cwd: target,
    encoding: "utf8",
  });
  assert.notEqual(upstream.status, 0, "writer-ветка не должна пушить в origin/main по upstream");

  for (const name of [".env", ".venv", ".opencode/gitlab-token"]) {
    assert.equal(lstatSync(join(target, name)).isSymbolicLink(), true, `${name} должен быть симлинком`);
  }
  for (const name of runtimePaths) {
    assert.equal(lstatSync(join(target, name)).isSymbolicLink(), true, `${name} должен быть симлинком`);
  }
  assert.equal(
    run("git", ["status", "--porcelain", "--", "tools", ".opencode"], { cwd: target }).trim(),
    "",
    "runtime-симлинки не должны попадать в git status",
  );
  assert.deepEqual(JSON.parse(readFileSync(join(target, "opencode.jsonc"), "utf8")), { autoupdate: true });
  // Локальный MCP-профиль не tracked, но нужен писателю для запуска MCP.
  assert.deepEqual(
    JSON.parse(readFileSync(join(target, ".opencode/mcp-local.json"), "utf8")),
    { "slider-context": { script: "/tmp/connect.sh" } },
  );
  assert.equal(existsSync(join(target, ".reports")), true);

  // Повторный запуск возвращает отсутствующий overlay, не создавая дубликат worktree.
  rmSync(join(target, ".opencode/mcp-local.json"));
  const second = run("sh", [script, "codex"], { cwd: repo, env: envFor(worktrees) });
  assert.match(second, /status=REUSED/);
  assert.ok(second.includes("worktree=") && second.includes("slider-web-control-plane-codex"));
  assert.equal(existsSync(join(target, ".opencode/mcp-local.json")), true);
});

test("отклоняет недопустимое имя писателя", () => {
  const { repo, worktrees, script } = fixture();
  const result = spawnSync("sh", [script, "Codex"], { cwd: repo, env: envFor(worktrees), encoding: "utf8" });
  assert.equal(result.status, 2);
  assert.match(result.stderr, /writer/);
});

test("готовит свежий task-worktree без смены ветки и сохраняет существующий overlay", () => {
  const { repo, root, script } = fixture();
  const target = join(root, "task");
  run("git", ["worktree", "add", "-b", "codex/task", target, "main"], { cwd: repo });
  const planned = run("sh", [script, "--dry-run", "--prepare-existing", target]);
  assert.match(planned, /^status=WOULD_PREPARE\n/);
  assert.doesNotMatch(planned, /status=PREPARED_EXISTING/);
  assert.equal(existsSync(join(target, ".venv")), false);
  assert.equal(existsSync(join(target, ".reports")), false);
  for (const parent of [repo, target]) {
    const subdir = join(parent, "docs");
    mkdirSync(subdir);
    for (const flags of [[], ["--dry-run"]]) {
      const rejected = spawnSync("sh", [script, ...flags, "--prepare-existing", subdir], { encoding: "utf8" });
      assert.notEqual(rejected.status, 0);
      for (const file of [".env", ".venv", ".opencode", "opencode.jsonc", ".reports"]) {
        assert.equal(existsSync(join(subdir, file)), false, `не создавать ${file} в подкаталоге`);
      }
    }
  }
  run("sh", [script, "--prepare-existing", target]);
  assert.equal(lstatSync(join(target, ".venv")).isSymbolicLink(), true);
  assert.equal(readFileSync(join(target, ".venv/bin/python"), "utf8"), "#!/bin/sh\nexit 0\n");
  writeFileSync(join(target, "opencode.jsonc"), '{"owned":true}\n');
  run("sh", [script, "--prepare-existing", target]);
  assert.equal(readFileSync(join(target, "opencode.jsonc"), "utf8"), '{"owned":true}\n');
  assert.equal(run("git", ["branch", "--show-current"], { cwd: target }).trim(), "codex/task");
  const other = fixture();
  const denied = spawnSync("sh", [script, "--prepare-existing", other.repo], { encoding: "utf8" });
  assert.notEqual(denied.status, 0);
  assert.equal(existsSync(join(other.repo, ".reports")), false);
});

test("не переиспользует незарегистрированный каталог", () => {
  const { repo, worktrees, script } = fixture();
  const target = join(worktrees, "slider-web-control-plane-codex");
  mkdirSync(target, { recursive: true });
  const result = spawnSync("sh", [script, "codex"], { cwd: repo, env: envFor(worktrees), encoding: "utf8" });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /не зарегистрирован/);
});
