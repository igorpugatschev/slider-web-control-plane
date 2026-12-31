import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { execFileSync, spawnSync } from "node:child_process";
import test from "node:test";

const prepare = resolve("scripts/prepare-slider-autotests-task-branch.sh");
const oldCommand = resolve("scripts/prepare-slider-autotests-task-worktree.sh");
const git = (repo, ...args) => execFileSync("git", ["-C", repo, ...args], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] }).trim();

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "qa branch "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const repo = join(root, "slider-autotests");
  const remote = join(root, "origin.git");
  git(root, "init", "--bare", "-b", "main", remote);
  git(root, "clone", remote, repo);
  git(repo, "config", "user.name", "QA");
  git(repo, "config", "user.email", "qa@example.invalid");
  writeFileSync(join(repo, ".gitignore"), ".env\n");
  writeFileSync(join(repo, ".env"), "local fixture\n");
  git(repo, "add", ".gitignore");
  git(repo, "commit", "-m", "base");
  git(repo, "push", "-u", "origin", "main");
  const env = { ...process.env, SLIDER_AUTOTESTS_ROOT: repo };
  const run = (...args) => execFileSync(prepare, args, { encoding: "utf8", env, stdio: ["ignore", "pipe", "pipe"] });
  const reject = (...args) => spawnSync(prepare, args, { encoding: "utf8", env });
  return { root, repo, remote, env, run, reject };
}

test("одна папка: новая ветка, сохранение в GitLab, восстановление со свежим main и закрытие", (t) => {
  const { repo, remote, run } = fixture(t);
  const branch = "codex/qa-42";
  const author = join(repo, "..", "developer");
  git(repo, "clone", remote, author);
  const advanceMain = (name) => {
    writeFileSync(join(author, name), name);
    git(author, "add", name);
    git(author, "-c", "user.name=QA", "-c", "user.email=qa@example.invalid", "commit", "-m", name);
    git(author, "push", "origin", "main");
    return git(author, "rev-parse", "HEAD");
  };
  const fresh = advanceMain("before-start");
  assert.match(run("--dry-run", "42"), /status=WOULD_CREATE/);
  assert.equal(git(repo, "branch", "--show-current"), "main");
  run("42");
  assert.equal(git(repo, "branch", "--show-current"), branch);
  assert.equal(git(repo, "rev-parse", "HEAD"), fresh);
  assert.equal(git(repo, "for-each-ref", "--format=%(upstream)", `refs/heads/${branch}`), "");
  writeFileSync(join(repo, "task"), "проверка\n");
  git(repo, "add", "task");
  git(repo, "commit", "-m", "task");
  const saved = git(repo, "rev-parse", "HEAD");
  run("--park", "42");
  assert.equal(git(remote, "rev-parse", branch), saved);
  assert.equal(git(repo, "branch", "--show-current"), "main");
  assert.equal(git(repo, "rev-parse", "main"), fresh);
  git(repo, "branch", "-d", branch); // Возврат после потери локальной ветки.
  const upstream = advanceMain("during-rework");
  run("42");
  assert.equal(git(repo, "branch", "--show-current"), branch);
  assert.equal(git(repo, "merge-base", "HEAD", upstream), upstream);
  assert.equal(git(repo, "merge-base", "HEAD", saved), saved);
  assert.match(run("42"), /status=REUSED/);
  assert.equal(git(repo, "worktree", "list", "--porcelain").match(/^worktree /gm).length, 1);
  assert.equal(readFileSync(join(repo, ".env"), "utf8"), "local fixture\n");
  const accepted = git(repo, "rev-parse", "HEAD");
  git(repo, "switch", "main");
  git(repo, "merge", "--ff-only", branch);
  git(repo, "push", "origin", "main");
  assert.equal(git(remote, "rev-parse", "main"), accepted);
  git(repo, "push", "origin", "--delete", branch);
  git(repo, "branch", "-d", branch);
  assert.equal(git(remote, "branch", "--list", branch), "");
});

test("сохраняет незакоммиченное, не переключает чужую задачу и не публикует неполную ветку", (t) => {
  const { repo, remote, run, reject } = fixture(t);
  writeFileSync(join(repo, "draft"), "моё\n");
  assert.notEqual(reject("42").status, 0);
  assert.equal(git(repo, "branch", "--show-current"), "main");
  git(repo, "add", "draft");
  git(repo, "commit", "-m", "local");
  assert.notEqual(reject("42").status, 0);
  git(repo, "push", "origin", "main");
  run("42");
  writeFileSync(join(repo, "draft"), "продолжение\n");
  assert.notEqual(reject("43").status, 0);
  assert.notEqual(reject("--park", "42").status, 0);
  assert.equal(git(remote, "branch", "--list", "codex/qa-42"), "");
  assert.equal(git(repo, "branch", "--show-current"), "codex/qa-42");
  assert.equal(readFileSync(join(repo, "draft"), "utf8"), "продолжение\n");
  assert.equal(reject("qa-42").status, 2);
});

test("старый вызов продолжает уже зарегистрированное дерево на месте без копирования", (t) => {
  const { root, repo, env } = fixture(t);
  const legacy = join(root, "прежнее дерево");
  git(repo, "worktree", "add", "-b", "codex/qa-42", legacy);
  const result = execFileSync(oldCommand, ["42"], { encoding: "utf8", env });
  assert.match(result, /status=REUSED/);
  assert.equal(git(repo, "branch", "--show-current"), "main");
  assert.equal(git(legacy, "branch", "--show-current"), "codex/qa-42");
  assert.equal(git(repo, "worktree", "list", "--porcelain").match(/^worktree /gm).length, 2);
});
