#!/usr/bin/env node
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const source = path.join(ROOT, "skills", "qa-test-design");
const knowledgeSource = path.join(ROOT, "knowledge", "qa-methodology");
const runbookSource = path.join(ROOT, "docs", "codex-installation-and-usage.md");
const codexHome = path.resolve(process.env.CODEX_HOME || path.join(os.homedir(), ".codex"));
const target = path.join(codexHome, "skills", "qa-test-design");
const dryRun = process.argv.includes("--dry-run");
const replace = process.argv.includes("--replace");

if (!fs.existsSync(path.join(source, "SKILL.md"))) throw new Error("SKILL.md не найден");
if (!fs.existsSync(path.join(knowledgeSource, "cards"))) throw new Error("Knowledge cards не найдены");
if (!fs.existsSync(runbookSource)) throw new Error("Codex runbook не найден");
if (dryRun) {
  console.log(`DRY RUN: autonomous qa-test-design bundle -> ${target}`);
  process.exit(0);
}
if (fs.existsSync(target) && !replace) {
  throw new Error(`Skill уже существует: ${target}. Для проверяемого обновления используйте --replace.`);
}
if (fs.existsSync(target) && replace) {
  const installedManifest = path.join(target, ".qa-agent-methodology-install.json");
  if (!fs.existsSync(installedManifest)) {
    throw new Error(`Отказано в замене каталога без install marker: ${target}`);
  }
}

const cards = fs.readdirSync(path.join(knowledgeSource, "cards")).filter((name) => name.endsWith(".json"));
const sources = JSON.parse(fs.readFileSync(path.join(knowledgeSource, "sources.json"), "utf8")).sources;
const evaluations = JSON.parse(fs.readFileSync(path.join(knowledgeSource, "evaluation-corpus.json"), "utf8")).cases;
const parent = path.dirname(target);
const staging = `${target}.installing-${process.pid}`;
const backup = `${target}.backup-${process.pid}`;
fs.mkdirSync(parent, { recursive: true });
fs.rmSync(staging, { recursive: true, force: true });
fs.cpSync(source, staging, { recursive: true, errorOnExist: true });
fs.cpSync(knowledgeSource, path.join(staging, "references", "qa-methodology"), { recursive: true, errorOnExist: true });
fs.copyFileSync(runbookSource, path.join(staging, "references", "codex-installation-and-usage.md"));
fs.writeFileSync(path.join(staging, ".qa-agent-methodology-install.json"), `${JSON.stringify({
  schema_version: 2,
  source: "qa-agent-methodology",
  bundle: { cards: cards.length, sources: sources.length, evaluations: evaluations.length, runbook: true },
}, null, 2)}\n`);

let backedUp = false;
try {
  if (fs.existsSync(target)) {
    fs.rmSync(backup, { recursive: true, force: true });
    fs.renameSync(target, backup);
    backedUp = true;
  }
  fs.renameSync(staging, target);
  if (backedUp) fs.rmSync(backup, { recursive: true });
} catch (error) {
  if (!fs.existsSync(target) && backedUp && fs.existsSync(backup)) fs.renameSync(backup, target);
  fs.rmSync(staging, { recursive: true, force: true });
  throw error;
}
console.log(`INSTALLED: ${target}`);
