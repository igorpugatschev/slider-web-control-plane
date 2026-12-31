#!/usr/bin/env node
// Изолированная доставка; общий checkout не используется как проверяемый candidate.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const GENERATED = ["QA-LAUNCH.md", "docs/codemap", "docs/agent-flow-codemap"];
const MIRROR_ROOT = ".agents/skills";
// README внутри generated-каталога — авторский документ: его не создаёт finalizer.
const AUTHORED_IN_GENERATED_DIRS = new Set(["docs/agent-flow-codemap/README.md"]);
const isGeneratedMirror = (relative) =>
  relative.startsWith(`${MIRROR_ROOT}/`) && relative !== `${MIRROR_ROOT}/README.md`;
const isGenerated = (relative) =>
  !AUTHORED_IN_GENERATED_DIRS.has(relative)
  && (isGeneratedMirror(relative) || GENERATED.some((item) => relative === item || relative.startsWith(`${item}/`)));
function git(root, args, env = {}, input) {
  return execFileSync("git", args, {
    cwd: root, env: { ...process.env, ...env }, input, maxBuffer: 64 * 1024 * 1024,
  }).toString("utf8").trimEnd();
}
function entries(root, args) {
  return git(root, [args[0], "-z", ...args.slice(1)]).split("\0").filter(Boolean);
}
function bytes(file) {
  try { return fs.readFileSync(file); } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}
function same(left, right) { return left === right || (left !== null && right !== null && left.equals(right)); }

function requireWritable(target, code) {
  try {
    fs.accessSync(target, fs.constants.W_OK);
  } catch (error) {
    throw new Error(`${code}: ${target} (${error.code})`, { cause: error });
  }
}

function writableGitIndex(root) {
  const commonDir = git(root, ["rev-parse", "--path-format=absolute", "--git-common-dir"]);
  const index = git(root, ["rev-parse", "--path-format=absolute", "--git-path", "index"]);
  requireWritable(commonDir, "DELIVERY_GIT_WRITE_BLOCKED");
  if (path.dirname(index) !== commonDir) requireWritable(path.dirname(index), "DELIVERY_GIT_WRITE_BLOCKED");
  return index;
}

export function prepareSnapshot(root, paths) {
  root = fs.realpathSync(root);
  if (!Array.isArray(paths) || !paths.length) throw new Error("PATHS: нужен непустой JSON-массив файлов");
  const tracked = new Set(entries(root, ["ls-files"]));
  for (const relative of paths) {
    if (typeof relative !== "string" || !relative || relative.includes("\\") ||
        relative.includes("\0") || relative.split("/").some((part) => !part || part === "." || part === ".." || part === ".git") ||
        path.isAbsolute(relative) || relative.startsWith("-") || relative.startsWith(":") ||
        isGenerated(relative)) {
      throw new Error("PATHS: требуется точный относительный authored-файл");
    }
    const absolute = path.join(root, relative);
    for (let current = absolute; current !== root; current = path.dirname(current)) {
      if (fs.existsSync(current) && fs.lstatSync(current).isSymbolicLink()) throw new Error("PATHS: symlink запрещён");
    }
    if (fs.existsSync(absolute)) {
      if (!fs.statSync(absolute).isFile()) throw new Error("PATHS: каталоги запрещены");
    } else if (!tracked.has(relative)) throw new Error("PATHS: отсутствующий файл не отслеживается");
    const ignored = spawnSync("git", ["check-ignore", "--no-index", "--", relative], { cwd: root });
    if (ignored.status === 0) throw new Error("PATHS: ignored-файл запрещён");
    if (ignored.status !== 1) throw new Error("PATHS: ошибка проверки ignore");
  }
  const base = git(root, ["rev-parse", "HEAD"]);
  const temporary = fs.existsSync(path.join(os.tmpdir(), "opencode")) ? path.join(os.tmpdir(), "opencode") : os.tmpdir();
  const directory = fs.mkdtempSync(path.join(temporary, "control-plane-delivery-"));
  const snapshot = path.join(directory, "snapshot");
  const index = path.join(directory, "capture.index");
  const env = { GIT_INDEX_FILE: index };
  const generatedBefore = Object.fromEntries(
    entries(root, ["ls-files", "--", ...GENERATED, MIRROR_ROOT])
      .filter(isGenerated)
      .map((relative) => [relative, bytes(path.join(root, relative))]),
  );
  try {
    git(root, ["read-tree", base], env);
    git(root, ["--literal-pathspecs", "add", "-A", "--", ...paths], env);
    const tree = git(root, ["write-tree"], env);
    // binary patch сохраняет удаления, executable bit и двоичные файлы.
    const patch = execFileSync("git", ["diff", "--binary", base, tree], { cwd: root, maxBuffer: 64 * 1024 * 1024 });
    git(root, ["worktree", "add", "--detach", snapshot, base]);
    if (patch.length) git(snapshot, ["apply", "--index", "--binary", "-"], {}, patch);
    fs.writeFileSync(path.join(directory, "receipt.json"), JSON.stringify({
      schema_version: 1, status: "PREPARED", root, base, snapshot, paths,
    }, null, 2), { mode: 0o600 });
    return { root, base, directory, snapshot, paths: [...new Set(paths)], generatedBefore };
  } catch (error) {
    error.message += `; материалы: ${directory}`;
    throw error;
  }
}

export function publishSnapshot(state) {
  const { root, snapshot, base, directory } = state;
  if (git(root, ["symbolic-ref", "--short", "HEAD"]) !== "main") throw new Error("SOURCE_BRANCH_CHANGED");
  const commit = git(snapshot, ["rev-parse", "HEAD"]);
  if (git(snapshot, ["rev-parse", "HEAD^"]) !== base) throw new Error("SNAPSHOT_PARENT_CHANGED");
  if (git(snapshot, ["status", "--porcelain"]) !== "") throw new Error("SNAPSHOT_DIRTY");
  const changed = entries(snapshot, ["diff", "--name-only", base, commit]);
  const allowed = (relative) => state.paths.includes(relative) || isGenerated(relative);
  if (changed.some((relative) => !allowed(relative))) throw new Error("SNAPSHOT_SCOPE_CHANGED");
  const index = writableGitIndex(root);
  // Проверяем права до продвижения main, но сверяем содержимое повторно при записи.
  const generated = new Set([
    ...Object.keys(state.generatedBefore).filter((relative) => !isGeneratedMirror(relative)),
    ...changed.filter(isGenerated),
  ]);
  const updates = [];
  for (const relative of generated) {
    const destination = path.join(root, relative);
    const before = state.generatedBefore[relative] ?? null;
    const updated = bytes(path.join(snapshot, relative));
    if (same(before, updated) || !same(bytes(destination), before)) continue;
    let parent = path.dirname(destination);
    while (!fs.existsSync(parent)) parent = path.dirname(parent);
    requireWritable(before !== null && updated !== null ? destination : parent, "DELIVERY_GENERATED_WRITE_BLOCKED");
    updates.push({ destination, before, updated });
  }
  const lock = `${index}.lock`;
  const descriptor = fs.openSync(lock, "wx", 0o600);
  const merged = path.join(directory, "merged.index");
  try {
    // Сохраняем staged-правки остальных файлов, не очищая общий index.
    fs.copyFileSync(index, merged);
    git(root, ["--literal-pathspecs", "restore", "--staged", `--source=${commit}`, "--", ...changed], { GIT_INDEX_FILE: merged });
    // Сначала готовый index; затем CAS не позволяет опубликовать поверх нового HEAD.
    fs.writeFileSync(descriptor, fs.readFileSync(merged));
    fs.fsyncSync(descriptor);
    git(root, ["update-ref", "-m", "изолированная доставка", "refs/heads/main", commit, base]);
    fs.renameSync(lock, index);
  } finally {
    fs.closeSync(descriptor);
    if (fs.existsSync(lock)) fs.unlinkSync(lock);
  }
  // Только generated-файлы, которые не менялись со времени capture.
  // Более свежие правки общего checkout остаются нетронутыми.
  for (const { destination, before, updated } of updates) {
    if (!same(bytes(destination), before)) continue;
    if (updated === null) fs.rmSync(destination, { force: true });
    else {
      fs.mkdirSync(path.dirname(destination), { recursive: true });
      fs.writeFileSync(destination, updated);
    }
  }
  return commit;
}

function main() {
  const args = process.argv.slice(2);
  if (args.length !== 4 || args[0] !== "--paths-file" || args[2] !== "--message" || !args[3].trim()) {
    throw new Error("Использование: node scripts/deliver-control-plane-change.mjs --paths-file <JSON> --message <commit>");
  }
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  if (process.env.GIT_INDEX_FILE || process.env.GIT_DIR || process.env.GIT_WORK_TREE) throw new Error("Запустите вне переопределённого Git-окружения");
  if (git(root, ["symbolic-ref", "--short", "HEAD"]) !== "main") throw new Error("Требуется main");
  writableGitIndex(root);
  execFileSync("sh", ["scripts/check-main-lease.sh"], { cwd: root, stdio: "inherit" });
  git(root, ["fetch", "origin", "main"]);
  if (git(root, ["rev-parse", "HEAD"]) !== git(root, ["rev-parse", "origin/main"])) throw new Error("REMOTE_DRIFT: нужна явная интеграция");
  const state = prepareSnapshot(root, JSON.parse(fs.readFileSync(args[1], "utf8")));
  console.log(`DELIVERY SNAPSHOT: ${state.snapshot}`);
  // Тесты launcher'ов используют и прямой <root>/.venv, не только resolver.
  // Это общее неизменяемое окружение инструментов, не Git-visible source.
  if (fs.existsSync(path.join(root, ".venv"))) {
    fs.symlinkSync(path.join(root, ".venv"), path.join(state.snapshot, ".venv"), process.platform === "win32" ? "junction" : "dir");
  }
  execFileSync(process.execPath, ["scripts/finalize-control-plane-change.mjs"], { cwd: state.snapshot, stdio: "inherit" });
  git(state.snapshot, ["add", "-A"]);
  execFileSync("git", ["commit", "-m", args[3]], { cwd: state.snapshot, stdio: "inherit" });
  const commit = git(state.snapshot, ["rev-parse", "HEAD"]);
  const record = (status) => fs.writeFileSync(path.join(state.directory, "receipt.json"), JSON.stringify({
    schema_version: 1, status, root, base: state.base, commit, snapshot: state.snapshot, paths: state.paths,
  }, null, 2), { mode: 0o600 });
  record("VALIDATED_COMMIT");
  execFileSync("sh", ["scripts/check-main-lease.sh"], { cwd: root, stdio: "inherit" });
  publishSnapshot(state);
  record("COMMITTED_PUSH_PENDING");
  // Не force: межмашинная гонка приводит к отклонённому push, candidate сохранён.
  git(root, ["push", "origin", "main"]);
  if (git(root, ["ls-remote", "origin", "refs/heads/main"]).split(/\s/)[0] !== commit) throw new Error("REMOTE_NOT_CONFIRMED");
  git(root, ["worktree", "remove", state.snapshot]);
  fs.rmSync(state.directory, { recursive: true });
  console.log(`DELIVERY PASS: ${commit}`);
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try { main(); } catch (error) {
    console.error(`DELIVERY FAILED: ${error.message}`);
    process.exitCode = 1;
  }
}
