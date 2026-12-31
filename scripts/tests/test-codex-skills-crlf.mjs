import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawnSync } from "node:child_process";
import test from "node:test";
import { fileURLToPath } from "node:url";

const testFile = fileURLToPath(import.meta.url);
const repoRoot = path.resolve(path.dirname(testFile), "../..");

function copyTree(source, target) {
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.cpSync(source, target, { recursive: true });
}

function convertSkillFrontmatterToCrlf(skillsRoot) {
  for (const entry of fs.readdirSync(skillsRoot, { withFileTypes: true })) {
    if (!entry.isDirectory()) {
      continue;
    }
    const skillFile = path.join(skillsRoot, entry.name, "SKILL.md");
    const normalized = fs.readFileSync(skillFile, "utf8").replace(/\r\n?/g, "\n");
    const crlf = normalized.replace(/\n/g, "\r\n");
    fs.writeFileSync(skillFile, crlf, "utf8");
    assert.equal(fs.readFileSync(skillFile, "utf8").startsWith("---\r\n"), true);
  }
}

test("actual skill checker принимает exact CRLF canonical/discovery mirror", (t) => {
  const fixtureRoot = fs.mkdtempSync(
    path.join(os.tmpdir(), "codex-skills-crlf-"),
  );
  t.after(() => fs.rmSync(fixtureRoot, { recursive: true, force: true }));

  const canonicalRelative = "agents/slider-ai-qa/skills";
  const discoveryRelative = ".agents/skills";
  copyTree(
    path.join(repoRoot, canonicalRelative),
    path.join(fixtureRoot, canonicalRelative),
  );
  copyTree(
    path.join(repoRoot, discoveryRelative),
    path.join(fixtureRoot, discoveryRelative),
  );
  copyTree(
    path.join(repoRoot, "scripts/check-codex-skills.js"),
    path.join(fixtureRoot, "scripts/check-codex-skills.js"),
  );
  copyTree(
    path.join(repoRoot, "scripts/sync-codex-skill-discovery.js"),
    path.join(fixtureRoot, "scripts/sync-codex-skill-discovery.js"),
  );

  convertSkillFrontmatterToCrlf(
    path.join(fixtureRoot, canonicalRelative),
  );
  convertSkillFrontmatterToCrlf(
    path.join(fixtureRoot, discoveryRelative),
  );

  const result = spawnSync(
    process.execPath,
    ["scripts/check-codex-skills.js"],
    { cwd: fixtureRoot, encoding: "utf8" },
  );
  assert.equal(result.status, 0, result.stdout + result.stderr);
  const skillCount = fs
    .readdirSync(path.join(fixtureRoot, canonicalRelative), {
      withFileTypes: true,
    })
    .filter((entry) => entry.isDirectory()).length;
  assert.match(
    result.stdout,
    new RegExp(`OK: ${skillCount} Codex skills validated`),
  );
});
