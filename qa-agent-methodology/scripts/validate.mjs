#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const KNOWLEDGE = path.join(ROOT, "knowledge", "qa-methodology");
const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
const errors = [];
const readJson = (relative) => JSON.parse(fs.readFileSync(path.join(ROOT, relative), "utf8"));
const assert = (condition, message) => { if (!condition) errors.push(message); };

const plugin = readJson(".codex-plugin/plugin.json");
assert(plugin.name === "qa-agent-methodology", "plugin name invalid");
assert(plugin.skills === "./skills/", "plugin skills path invalid");
assert(plugin.license === "UNLICENSED", "private repository must be unlicensed");

const skillPath = path.join(ROOT, "skills", "qa-test-design", "SKILL.md");
const skill = fs.readFileSync(skillPath, "utf8");
assert(/^---\nname: qa-test-design\ndescription: /m.test(skill), "skill frontmatter invalid");
assert(skill.length < 12000, "skill is too large for progressive disclosure");
assert(skill.includes("references/qa-methodology/cards/"), "installed knowledge bundle path missing");
assert(skill.includes("references/codex-installation-and-usage.md"), "installed runbook path missing");

const taxonomy = readJson("knowledge/qa-methodology/taxonomy.json");
const sources = readJson("knowledge/qa-methodology/sources.json");
const conflicts = readJson("knowledge/qa-methodology/conflicts.json");
const corpus = readJson("knowledge/qa-methodology/evaluation-corpus.json");
const manifest = readJson("knowledge/qa-methodology/source-manifest.json");
const cardsDir = path.join(KNOWLEDGE, "cards");
const cardNames = fs.readdirSync(cardsDir).filter((name) => name.endsWith(".json")).sort();
const cards = cardNames.map((name) => JSON.parse(fs.readFileSync(path.join(cardsDir, name), "utf8")));

assert(cards.length === 62, `expected 62 cards, got ${cards.length}`);
assert(new Set(cards.map((card) => card.knowledge_id)).size === cards.length, "duplicate knowledge_id");
const sourceIds = new Set(sources.sources.map((source) => source.source_id));
const risks = new Set(taxonomy.risk_categories.map((entry) => entry.id));
const techniques = new Set(taxonomy.techniques.map((entry) => entry.id));
const criteria = new Set(taxonomy.coverage_criteria.map((entry) => entry.id));
const conflictIds = new Set(conflicts.conflicts.map((entry) => entry.conflict_id));
for (const card of cards) {
  assert(card.schema_version === 1, `${card.knowledge_id}: schema_version`);
  assert(Array.isArray(card.example_ids) && card.example_ids.length === 0, `${card.knowledge_id}: examples must be empty`);
  assert(!("slider_example_ids" in card), `${card.knowledge_id}: project field leaked`);
  for (const ref of card.source_refs) assert(sourceIds.has(ref.source_id), `${card.knowledge_id}: unknown source`);
  for (const id of card.risk_tags) assert(risks.has(id), `${card.knowledge_id}: unknown risk ${id}`);
  for (const id of card.technique_ids) assert(techniques.has(id), `${card.knowledge_id}: unknown technique ${id}`);
  for (const id of card.coverage_criteria) assert(criteria.has(id), `${card.knowledge_id}: unknown criterion ${id}`);
  for (const id of card.conflict_ids) assert(conflictIds.has(id), `${card.knowledge_id}: unknown conflict ${id}`);
  assert(card.copyright.form === "own-paraphrase", `${card.knowledge_id}: copyright form`);
  assert(card.copyright.verbatim_quote === false, `${card.knowledge_id}: verbatim quote forbidden`);
}

const forbidden = [
  /Slider AI/i,
  /slider-autotests/i,
  /olddev/i,
  /gitlab\.example\.internal/i,
  /\/Users\//,
  /\/Volumes\//,
  /formacepht/i,
];
const scanRoots = ["skills", "knowledge", "templates", "README.md", "AGENTS.md"];
const scan = (target) => {
  const stat = fs.statSync(target);
  if (stat.isDirectory()) {
    for (const name of fs.readdirSync(target)) scan(path.join(target, name));
    return;
  }
  const text = fs.readFileSync(target, "utf8");
  for (const pattern of forbidden) assert(!pattern.test(text), `project leakage ${pattern} in ${path.relative(ROOT, target)}`);
};
for (const relative of scanRoots) scan(path.join(ROOT, relative));

assert(fs.existsSync(path.join(ROOT, "docs/codex-installation-and-usage.md")), "Codex runbook missing");

assert(manifest.sync_direction === "codexcli-to-portable-only", "sync direction invalid");
assert(manifest.files.length === 66, `source manifest expected 66, got ${manifest.files.length}`);
for (const entry of manifest.files) {
  assert(!("source_path" in entry), `absolute/project source path leaked for ${entry.portable_path}`);
  assert(typeof entry.source_relative_path === "string" && !entry.source_relative_path.includes(".."), `invalid source relative path ${entry.portable_path}`);
  const portable = path.join(ROOT, entry.portable_path);
  assert(fs.existsSync(portable), `missing portable file ${entry.portable_path}`);
  if (fs.existsSync(portable)) assert(sha256(fs.readFileSync(portable)) === entry.portable_sha256, `portable hash drift ${entry.portable_path}`);
}

for (const item of corpus.cases) {
  for (const id of item.required_knowledge_ids) assert(cards.some((card) => card.knowledge_id === id), `${item.evaluation_id}: missing card ${id}`);
  for (const id of item.expected_technique_ids) assert(techniques.has(id), `${item.evaluation_id}: unknown technique ${id}`);
}

const codemap = readJson("docs/codemap/codemap.json");
const lock = readJson("docs/codemap/codemap.lock");
assert(codemap.nodes.length <= 20, "codemap exceeds 20 nodes");
const nodeIds = new Set(codemap.nodes.map((node) => node.id));
for (const edge of codemap.edges) assert(nodeIds.has(edge.from) && nodeIds.has(edge.to), `invalid edge ${edge.from}->${edge.to}`);
for (const flow of codemap.flows) for (const step of flow.steps) assert(nodeIds.has(step), `invalid flow step ${step}`);
assert(lock.fingerprint_algorithm === "sha256-path-content-v1", "codemap algorithm invalid");

if (errors.length) {
  console.error(errors.map((error) => `- ${error}`).join("\n"));
  process.exit(1);
}
console.log(`VALIDATION PASS: cards=${cards.length}, sources=${sourceIds.size}, evals=${corpus.cases.length}`);
