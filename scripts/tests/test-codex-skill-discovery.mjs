import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import test from "node:test";
import { fileURLToPath } from "node:url";

const testFile = fileURLToPath(import.meta.url);
const repoRoot = path.resolve(path.dirname(testFile), "../..");
const syncScript = path.join(repoRoot, "scripts/sync-codex-skill-discovery.js");
const require = createRequire(import.meta.url);
const commonJsFs = require("node:fs");
const { writeDiscovery } = require(syncScript);

function writeFile(filePath, content) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, content, "utf8");
}

function createFixture(t) {
  const root = fs.mkdtempSync(
    path.join(os.tmpdir(), "codex-skill-discovery-"),
  );
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));

  const canonicalRoot = path.join(
    root,
    "agents/slider-ai-qa/skills",
  );
  const discoveryRoot = path.join(root, ".agents/skills");
  writeFile(
    path.join(canonicalRoot, "alpha/SKILL.md"),
    "---\nname: alpha\ndescription: Тестовый skill.\n---\n",
  );
  writeFile(
    path.join(canonicalRoot, "alpha/references/contract.md"),
    "# Контракт\n",
  );
  writeFile(
    path.join(canonicalRoot, "alpha/agents/openai.yaml"),
    "interface:\n  display_name: Alpha\n",
  );
  writeFile(path.join(discoveryRoot, "README.md"), "KEEP README\n");
  writeFile(
    path.join(discoveryRoot, "alpha"),
    "../../agents/slider-ai-qa/skills/alpha",
  );
  return { root, canonicalRoot, discoveryRoot };
}

function runCli(root, mode = "--check") {
  return spawnSync(process.execPath, [syncScript, mode], {
    cwd: root,
    encoding: "utf8",
  });
}

test("materialized symlink placeholder заменяется точным mirror", (t) => {
  const { root, discoveryRoot } = createFixture(t);

  assert.equal(runCli(root).status, 1);
  assert.equal(runCli(root, "--write").status, 0);
  assert.equal(
    fs.lstatSync(path.join(discoveryRoot, "alpha")).isDirectory(),
    true,
  );
  assert.equal(
    fs.readFileSync(path.join(discoveryRoot, "README.md"), "utf8"),
    "KEEP README\n",
  );
  assert.equal(runCli(root).status, 0);
});

test("content drift, missing и extra files дают drift", (t) => {
  const { root, discoveryRoot } = createFixture(t);
  assert.equal(runCli(root, "--write").status, 0);

  writeFile(path.join(discoveryRoot, "alpha/SKILL.md"), "drift\n");
  assert.equal(runCli(root).status, 1);

  assert.equal(runCli(root, "--write").status, 0);
  fs.unlinkSync(path.join(discoveryRoot, "alpha/references/contract.md"));
  assert.equal(runCli(root).status, 1);

  assert.equal(runCli(root, "--write").status, 0);
  writeFile(path.join(discoveryRoot, "alpha/extra.md"), "extra\n");
  assert.equal(runCli(root).status, 1);
});

test("stale skill удаляется только в write, README и outside остаются", (t) => {
  const { root, discoveryRoot } = createFixture(t);
  const outside = path.join(root, "outside.txt");
  writeFile(path.join(discoveryRoot, "stale/SKILL.md"), "stale\n");
  writeFile(outside, "outside\n");

  assert.equal(runCli(root).status, 1);
  assert.equal(fs.existsSync(path.join(discoveryRoot, "stale")), true);
  assert.equal(runCli(root, "--write").status, 0);
  assert.equal(fs.existsSync(path.join(discoveryRoot, "stale")), false);
  assert.equal(fs.readFileSync(outside, "utf8"), "outside\n");
  assert.equal(
    fs.readFileSync(path.join(discoveryRoot, "README.md"), "utf8"),
    "KEEP README\n",
  );
});

test("canonical symlink отклоняется без outside mutation", (t) => {
  const { root, canonicalRoot } = createFixture(t);
  const outside = path.join(root, "outside-source.txt");
  const virtualSymlink = path.join(
    canonicalRoot,
    "alpha/references/external.md",
  );
  writeFile(outside, "protected\n");
  writeFile(virtualSymlink, "virtual fixture\n");

  const originalLstatSync = commonJsFs.lstatSync;
  const virtualSymlinkRealPath = fs.realpathSync(virtualSymlink);
  commonJsFs.lstatSync = (targetPath, ...args) => {
    const stat = originalLstatSync(targetPath, ...args);
    if (path.resolve(targetPath) !== virtualSymlinkRealPath) {
      return stat;
    }
    return new Proxy(stat, {
      get(target, property) {
        if (property === "isSymbolicLink") {
          return () => true;
        }
        const value = Reflect.get(target, property, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    });
  };
  try {
    assert.throws(
      () => writeDiscovery({ repoRoot: root }),
      /canonical symlink запрещён/i,
    );
    assert.equal(fs.readFileSync(outside, "utf8"), "protected\n");
  } finally {
    commonJsFs.lstatSync = originalLstatSync;
  }
});

test("неизвестный режим возвращает usage error", (t) => {
  const { root } = createFixture(t);
  assert.equal(runCli(root, "--unknown").status, 2);
});
