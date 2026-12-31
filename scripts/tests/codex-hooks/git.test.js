const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const {
  getGitStatus,
  parseGitStatusBranchLine,
  parseGitStatusChanges,
  parseStagedFiles,
} = require("../../codex-hooks/lib/git.js");

test("парсит обычную и detached branch строку", () => {
  assert.equal(
    parseGitStatusBranchLine("## feature/x...origin/feature/x"),
    "feature/x",
  );
  assert.equal(parseGitStatusBranchLine("## HEAD (no branch)"), "HEAD");
});

test("ветка читается при русской локали окружения", (t) => {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), "codex-hook-git-"));
  t.after(() => fs.rmSync(repo, { recursive: true, force: true }));
  const init = spawnSync("git", ["init", "-q", "-b", "main-charts"], {
    cwd: repo,
    encoding: "utf8",
  });
  assert.equal(init.status, 0, init.stderr);

  const previous = {};
  for (const key of ["LANG", "LC_ALL", "LANGUAGE"]) {
    previous[key] = process.env[key];
    process.env[key] = key === "LANGUAGE" ? "ru_RU:ru" : "ru_RU.UTF-8";
  }
  try {
    assert.equal(getGitStatus(repo).branch, "main-charts");
  } finally {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});

test("парсит изменённые и переименованные paths", () => {
  assert.deepEqual(
    parseGitStatusChanges([" M a.js", "R  old.js -> new.js"]),
    ["a.js", "new.js"],
  );
});

test("парсит staged filenames без пустых строк", () => {
  assert.deepEqual(parseStagedFiles("a.js\nnested/b.js\n\n"), [
    "a.js",
    "nested/b.js",
  ]);
});
