import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const repoRoot = path.resolve(fileURLToPath(new URL("../../", import.meta.url)));
const script = path.join(repoRoot, "scripts/check-codemap.js");

function runCodemap(cwd, args) {
  return spawnSync(process.execPath, [script, ...args], {
    cwd,
    env: { ...process.env, CODEMAP_ROOT: cwd },
    encoding: "utf8",
  });
}

function git(cwd, args) {
  const result = spawnSync("git", args, { cwd, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

function makeRepo() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "codemap-untracked-dir-"));
  git(dir, ["init", "-q"]);
  git(dir, ["config", "user.email", "qa@example.test"]);
  git(dir, ["config", "user.name", "QA"]);
  fs.writeFileSync(path.join(dir, "AGENTS.md"), "# правила\n");
  const mapDir = path.join(dir, "docs/codemap");
  fs.mkdirSync(mapDir, { recursive: true });
  const empty = {
    generated_at: "",
    generated_from_commit: "",
    nodes: [],
    edges: [],
    flows: [],
  };
  fs.writeFileSync(path.join(mapDir, "codemap.json"), `${JSON.stringify(empty, null, 2)}\n`);
  fs.writeFileSync(
    path.join(mapDir, "codemap.html"),
    `<div class="meta">fixture</div>\n<script id="codemap-data" type="application/json">${JSON.stringify(empty)}</script>\n`,
  );
  fs.writeFileSync(path.join(mapDir, "codemap.lock"), "{}\n");
  git(dir, ["add", "-A"]);
  git(dir, ["commit", "-qm", "init"]);
  return dir;
}

// Регрессия: git status схлопывает новый untracked-каталог в одну запись,
// поэтому lock получал путь каталога, а после `git add` staged gate видел
// отдельные файлы и падал с `CODEMAP STALE: dirty authored paths`.
test("карта, снятая при новом untracked-каталоге, проходит staged gate после git add", () => {
  const dir = makeRepo();
  try {
    fs.mkdirSync(path.join(dir, "skills/new/agents"), { recursive: true });
    fs.writeFileSync(
      path.join(dir, "skills/new/agents/openai.yaml"),
      "policy:\n  allow_implicit_invocation: false\n",
    );
    const write = runCodemap(dir, ["--write"]);
    assert.equal(write.status, 0, write.stderr || write.stdout);

    const lock = JSON.parse(fs.readFileSync(path.join(dir, "docs/codemap/codemap.lock"), "utf8"));
    assert.deepEqual(lock.dirty_authored_paths, ["skills/new/agents/openai.yaml"]);

    git(dir, ["add", "-A"]);
    const check = runCodemap(dir, []);
    assert.equal(check.status, 0, check.stderr || check.stdout);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

// Регрессия: HTML-карта может содержать дублирующийся устаревший блок.
// Генератор обязан обновить все блоки, иначе stale-данные остаются в репозитории.
test("--write обновляет все дублирующиеся блоки meta и codemap-data", () => {
  const dir = makeRepo();
  try {
    const htmlPath = path.join(dir, "docs/codemap/codemap.html");
    const stale = {generated_at: "", generated_from_commit: "", nodes: [], edges: [], flows: []};
    fs.writeFileSync(
      htmlPath,
      `<div class="meta">старый</div>\n<script id="codemap-data" type="application/json">${JSON.stringify(stale)}</script>\n` +
      `<div class="meta">устаревший дубль</div>\n<script id="codemap-data" type="application/json">${JSON.stringify(stale)}</script>\n`,
    );
    const write = runCodemap(dir, ["--write"]);
    assert.equal(write.status, 0, write.stderr || write.stdout);
    const html = fs.readFileSync(htmlPath, "utf8");
    const metas = html.match(/<div class="meta">[^<]*<\/div>/g) || [];
    const blocks = html.match(/<script id="codemap-data" type="application\/json">[\s\S]*?<\/script>/g) || [];
    assert.equal(metas.length, 2);
    assert.equal(blocks.length, 2);
    assert.equal(metas[0], metas[1]);
    assert.equal(blocks[0], blocks[1]);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
