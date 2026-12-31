import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { prepareSnapshot, publishSnapshot } from "../deliver-control-plane-change.mjs";

function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "delivery-test-"));
  const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8" }).trim();
  git("init", "-b", "main");
  git("config", "user.email", "fixture@example.invalid");
  git("config", "user.name", "Проверка");
  git("config", "core.hooksPath", ".disabled-hooks");
  for (const [name, text] of Object.entries({ "own.txt": "base", "other.sh": "#!/bin/sh\nexit 0\n", ".gitignore": "ignored\n", "deleted.txt": "delete" })) fs.writeFileSync(path.join(root, name), text);
  fs.chmodSync(path.join(root, "other.sh"), 0o755);
  git("add", ".");
  git("commit", "-m", "base");
  const snapshots = [];
  t.after(() => {
    for (const state of snapshots) {
      git("worktree", "remove", "--force", state.snapshot);
      fs.rmSync(state.directory, { recursive: true, force: true });
    }
    fs.rmSync(root, { recursive: true, force: true });
  });
  const snapshot = (paths) => {
    const state = prepareSnapshot(root, paths);
    snapshots.push(state);
    return state;
  };
  return { root, git, snapshot, write: (name, text) => fs.writeFileSync(path.join(root, name), text) };
}

test("снимок исключает незавершённый скрипт и сохраняет чужой index и новые правки", (t) => {
  const f = fixture(t);
  f.write("own.txt", "candidate");
  f.write("other.sh", "broken staged");
  f.git("add", "other.sh");
  f.write("other.sh", "unfinished current");
  fs.chmodSync(path.join(f.root, "other.sh"), 0o600);
  f.write("чужой файл.txt", "untracked");
  const state = f.snapshot(["own.txt"]);
  assert.equal(fs.readFileSync(path.join(state.snapshot, "other.sh"), "utf8"), "#!/bin/sh\nexit 0\n");
  execFileSync(path.join(state.snapshot, "other.sh"));
  assert.equal(fs.existsSync(path.join(state.snapshot, "чужой файл.txt")), false);
  assert.equal(f.git("show", ":other.sh"), "broken staged");
  f.write("own.txt", "new edit after capture");
  f.write("other.sh", "new staged after capture");
  f.git("add", "other.sh");
  f.write("other.sh", "unfinished current");
  execFileSync("git", ["commit", "-m", "candidate"], { cwd: state.snapshot });
  const commit = publishSnapshot(state);
  assert.equal(f.git("rev-parse", "HEAD"), commit);
  assert.equal(f.git("show", "HEAD:own.txt"), "candidate");
  assert.equal(f.git("show", ":other.sh"), "new staged after capture");
  assert.equal(fs.readFileSync(path.join(f.root, "other.sh"), "utf8"), "unfinished current");
  assert.equal(fs.readFileSync(path.join(f.root, "own.txt"), "utf8"), "new edit after capture");
  assert.equal(f.git("diff", "--cached", "--name-only"), "other.sh");
});

test("двоичные добавления, удаления и executable bit проходят через снимок", (t) => {
  const f = fixture(t);
  const data = Buffer.from([0, 255, 13, 10, 17]);
  f.write("новый файл.bin", data);
  fs.unlinkSync(path.join(f.root, "deleted.txt"));
  fs.chmodSync(path.join(f.root, "own.txt"), 0o755);
  const state = f.snapshot(["новый файл.bin", "deleted.txt", "own.txt"]);
  assert.deepEqual(fs.readFileSync(path.join(state.snapshot, "новый файл.bin")), data);
  assert.equal(fs.existsSync(path.join(state.snapshot, "deleted.txt")), false);
  assert.ok(fs.statSync(path.join(state.snapshot, "own.txt")).mode & 0o100);
});

test("новый HEAD блокирует публикацию, не трогая общий index и файлы", (t) => {
  const f = fixture(t);
  f.write("own.txt", "candidate");
  const state = f.snapshot(["own.txt"]);
  execFileSync("git", ["commit", "-m", "candidate"], { cwd: state.snapshot });
  f.git("commit", "--allow-empty", "-m", "parallel delivery");
  const before = f.git("status", "--porcelain");
  const head = f.git("rev-parse", "HEAD");
  assert.throws(() => publishSnapshot(state));
  assert.equal(f.git("rev-parse", "HEAD"), head);
  assert.equal(f.git("status", "--porcelain"), before);
  assert.equal(fs.existsSync(path.join(f.root, ".git/index.lock")), false);
});

test("scope не допускает traversal, directories, ignored, symlink и pathspec injection", (t) => {
  const f = fixture(t);
  f.write("ignored", "local secret");
  fs.symlinkSync(path.join(f.root, "own.txt"), path.join(f.root, "link"));
  for (const paths of [[], ["../outside"], ["."], [".git/config"], [":(glob)*"], ["ignored"], ["link"], ["missing"], ["docs/codemap/codemap.json"]]) {
    assert.throws(() => prepareSnapshot(f.root, paths), /PATHS/);
  }
});

test("занятый общий index не допускает частичного продвижения HEAD", (t) => {
  const f = fixture(t);
  f.write("own.txt", "candidate");
  const state = f.snapshot(["own.txt"]);
  execFileSync("git", ["commit", "-m", "candidate"], { cwd: state.snapshot });
  const head = f.git("rev-parse", "HEAD");
  f.write(".git/index.lock", "другая Git-операция");
  assert.throws(() => publishSnapshot(state), /EEXIST/);
  assert.equal(f.git("rev-parse", "HEAD"), head);
  assert.equal(fs.readFileSync(path.join(f.root, ".git/index.lock"), "utf8"), "другая Git-операция");
  fs.unlinkSync(path.join(f.root, ".git/index.lock"));
});

test("generated-файлы доставляются, но более свежая общая версия сохраняется", (t) => {
  const f = fixture(t);
  fs.mkdirSync(path.join(f.root, "docs/codemap"), { recursive: true });
  f.write("docs/codemap/codemap.json", "base map");
   f.write("docs/codemap/codemap.html", "base html");
  f.write("docs/codemap/codemap.lock", "base lock");
  f.git("add", ".");
  f.git("commit", "-m", "map");
   f.write("own.txt", "candidate");
  f.write("docs/codemap/codemap.lock", "stale local lock");
  const state = f.snapshot(["own.txt"]);
  fs.writeFileSync(path.join(state.snapshot, "docs/codemap/codemap.json"), "candidate map");
  fs.writeFileSync(path.join(state.snapshot, "docs/codemap/codemap.html"), "candidate html");
  execFileSync("git", ["add", "-A"], { cwd: state.snapshot });
  execFileSync("git", ["commit", "-m", "candidate"], { cwd: state.snapshot });
  f.write("docs/codemap/codemap.json", "parallel map");
  publishSnapshot(state);
  assert.equal(f.git("show", "HEAD:docs/codemap/codemap.json"), "candidate map");
  assert.equal(fs.readFileSync(path.join(f.root, "docs/codemap/codemap.json"), "utf8"), "parallel map");
   assert.equal(fs.readFileSync(path.join(f.root, "docs/codemap/codemap.html"), "utf8"), "candidate html");
  assert.equal(fs.readFileSync(path.join(f.root, "docs/codemap/codemap.lock"), "utf8"), "base lock");
});

test("снимок публикует сгенерированное зеркало навыка вместе с каноном", (t) => {
  const f = fixture(t);
  const mirror = ".agents/skills/example/SKILL.md";
  fs.mkdirSync(path.dirname(path.join(f.root, mirror)), { recursive: true });
  f.write(mirror, "base");
  f.git("add", ".");
  f.git("commit", "-m", "Зеркало");
  assert.throws(() => f.snapshot([mirror]), /PATHS/);
  f.write("own.txt", "candidate");
  const state = f.snapshot(["own.txt"]);
  fs.writeFileSync(path.join(state.snapshot, mirror), "candidate");
  execFileSync("git", ["add", "-A"], { cwd: state.snapshot });
  execFileSync("git", ["commit", "-m", "Обновление навыка"], { cwd: state.snapshot });
  if (process.platform !== "win32" && process.getuid?.() !== 0) {
    const target = path.join(f.root, mirror);
    const head = f.git("rev-parse", "HEAD");
    const index = fs.readFileSync(path.join(f.root, ".git/index"));
    fs.chmodSync(target, 0o444);
    try {
      assert.throws(() => publishSnapshot(state), /DELIVERY_GENERATED_WRITE_BLOCKED/);
      assert.equal(f.git("rev-parse", "HEAD"), head);
      assert.deepEqual(fs.readFileSync(path.join(f.root, ".git/index")), index);
      assert.equal(fs.readFileSync(target, "utf8"), "base");
    } finally {
      fs.chmodSync(target, 0o644);
    }
  }
  publishSnapshot(state);
  assert.equal(f.git("show", `HEAD:${mirror}`), "candidate");
  assert.equal(fs.readFileSync(path.join(f.root, mirror), "utf8"), "candidate");
});

test("авторский README в generated-каталоге допускается, генерируемые JSON — нет", (t) => {
  const f = fixture(t);
  for (const name of ["docs/agent-flow-codemap/README.md", "docs/agent-flow-codemap/agent-flow-codemap.json"]) {
    const absolute = path.join(f.root, name);
    fs.mkdirSync(path.dirname(absolute), { recursive: true });
    fs.writeFileSync(absolute, "fixture\n");
  }
  f.snapshot(["docs/agent-flow-codemap/README.md"]);
  assert.throws(() => prepareSnapshot(f.root, ["docs/agent-flow-codemap/agent-flow-codemap.json"]), /PATHS/);
});
