#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const ROOT = path.resolve(import.meta.dirname, "..");
const MAP_DIR = path.join(ROOT, "docs", "codemap");
const write = process.argv.includes("--write");
const excluded = new Set([".git", "node_modules", ".reports"]);
const sha256 = (bytes) => crypto.createHash("sha256").update(bytes).digest("hex");
const deepSort = (value) => Array.isArray(value)
  ? value.map(deepSort)
  : value && typeof value === "object"
    ? Object.fromEntries(Object.keys(value).sort().map((key) => [key, deepSort(value[key])]))
    : value;
const encode = (value) => `${JSON.stringify(deepSort(value), null, 2)}\n`;

function walk(directory, relative = "") {
  const files = [];
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    if (excluded.has(entry.name)) continue;
    const childRelative = relative ? `${relative}/${entry.name}` : entry.name;
    if (childRelative.startsWith("docs/codemap/")) continue;
    const child = path.join(directory, entry.name);
    if (entry.isDirectory()) files.push(...walk(child, childRelative));
    else if (entry.isFile()) files.push(childRelative);
  }
  return files.sort();
}

const nodes = [
  ["plugin", ".codex-plugin/plugin.json", "Codex plugin entry", ["plugin.json::skills"], ["scripts/validate.mjs"]],
  ["skill", "skills/qa-test-design/SKILL.md", "test design workflow", ["SKILL.md::Обязательный порядок"], ["scripts/validate.mjs"]],
  ["knowledge", "knowledge/qa-methodology", "methodology cards and taxonomy", ["taxonomy.json", "cards/*.json"], ["scripts/validate.mjs", "scripts/test-retrieval.mjs"]],
  ["exporter", "scripts/export-from-codexcli.mjs", "one-way sanitized export", ["main"], ["scripts/validate.mjs"]],
  ["validator", "scripts/validate.mjs", "portability and integrity gate", ["main"], ["npm test"]],
  ["retrieval", "scripts/test-retrieval.mjs", "evaluation corpus gate", ["main"], ["npm test"]],
  ["installer", "scripts/install.mjs", "atomic autonomous Codex skill bundle install", ["main"], ["npm run install:dry", "scripts/test-install.mjs"]],
  ["adapter", "templates/project-adapter/project-profile.yaml", "project-specific boundary", ["project-profile.yaml"], ["scripts/validate.mjs"]],
  ["runbook", "docs/codex-installation-and-usage.md", "Codex install and recurring QA operation", ["Установка на чистом ПК", "Регулярный цикл тестирования"], ["scripts/validate.mjs"]],
].map(([id, sourcePath, role, entrypoints, tests]) => ({ id, path: sourcePath, role, entrypoints, tests, evidence: [`${sourcePath}::${entrypoints[0]}`] }));

const codemap = {
  schema_version: 1,
  nodes,
  edges: [
    { from: "plugin", to: "skill", type: "reads", evidence: [".codex-plugin/plugin.json::skills"] },
    { from: "skill", to: "knowledge", type: "reads", evidence: ["skills/qa-test-design/SKILL.md::cards"] },
    { from: "exporter", to: "knowledge", type: "writes", evidence: ["scripts/export-from-codexcli.mjs::DEST"] },
    { from: "validator", to: "knowledge", type: "reads", evidence: ["scripts/validate.mjs::KNOWLEDGE"] },
    { from: "retrieval", to: "knowledge", type: "reads", evidence: ["scripts/test-retrieval.mjs::cards"] },
    { from: "installer", to: "skill", type: "writes", evidence: ["scripts/install.mjs::target"] },
    { from: "installer", to: "knowledge", type: "reads", evidence: ["scripts/install.mjs::knowledgeSource"] },
    { from: "adapter", to: "skill", type: "reads", evidence: ["README.md::Подключение к проекту"] },
    { from: "runbook", to: "installer", type: "calls", evidence: ["docs/codex-installation-and-usage.md::Установка на чистом ПК"] },
    { from: "runbook", to: "adapter", type: "reads", evidence: ["docs/codex-installation-and-usage.md::Настройка проекта"] },
    { from: "runbook", to: "skill", type: "reads", evidence: ["docs/codex-installation-and-usage.md::Регулярный цикл тестирования"] },
  ],
  flows: [
    { trigger: "methodology update", steps: ["exporter", "knowledge", "validator", "retrieval"], outcome: "portable validated projection" },
    { trigger: "clean PC install", steps: ["runbook", "installer", "skill", "knowledge"], outcome: "discoverable QA methodology" },
    { trigger: "project test design", steps: ["adapter", "skill", "knowledge"], outcome: "project-bound design without methodology fork" },
  ],
};

const files = walk(ROOT);
const modulePrefixes = {
  plugin: [".codex-plugin/"], skill: ["skills/"], knowledge: ["knowledge/"],
  scripts: ["scripts/"], adapter: ["templates/"], docs: ["docs/", "README.md", "AGENTS.md"],
};
const moduleFingerprints = {};
for (const [moduleId, prefixes] of Object.entries(modulePrefixes)) {
  const selected = files.filter((file) => prefixes.some((prefix) => file === prefix || file.startsWith(prefix)));
  const content = selected.map((file) => `${file}\0${sha256(fs.readFileSync(path.join(ROOT, file)))}\n`).join("");
  moduleFingerprints[moduleId] = { paths: selected, sha256: sha256(content) };
}
let commit = "NO_HEAD";
const lockPath = path.join(MAP_DIR, "codemap.lock");
if (!write && fs.existsSync(lockPath)) {
  try { commit = JSON.parse(fs.readFileSync(lockPath, "utf8")).generated_from || commit; } catch {}
} else {
  try { commit = execFileSync("git", ["rev-parse", "HEAD"], { cwd: ROOT, encoding: "utf8" }).trim(); } catch {}
}
const lock = {
  schema_version: 1, generated_from: commit, working_snapshot: true,
  included_path_count: files.length, included_paths_sha256: sha256(files.join("\n") + "\n"),
  excluded_directories: [".git", "node_modules", ".reports", "docs/codemap"],
  fingerprint_algorithm: "sha256-path-content-v1", module_fingerprints: moduleFingerprints,
};
const embedded = encode(codemap).trimEnd();
const html = `<!doctype html>\n<html lang="ru"><head><meta charset="utf-8"><title>QA Agent Methodology Codemap</title><style>body{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem}code,pre{background:#f3f4f6;padding:.2rem .4rem}pre{overflow:auto}</style></head><body><h1>QA Agent Methodology Codemap</h1><p>Самодостаточная карта: nodes, edges и flows встроены ниже.</p><div id="summary"></div><pre id="map"></pre><script id="codemap-data" type="application/json">${embedded}</script><script>const m=JSON.parse(document.getElementById('codemap-data').textContent);document.getElementById('summary').textContent='Nodes '+m.nodes.length+' · Edges '+m.edges.length+' · Flows '+m.flows.length;document.getElementById('map').textContent=JSON.stringify(m,null,2);</script></body></html>\n`;

if (write) {
  fs.mkdirSync(MAP_DIR, { recursive: true });
  fs.writeFileSync(path.join(MAP_DIR, "codemap.json"), encode(codemap));
  fs.writeFileSync(path.join(MAP_DIR, "codemap.lock"), encode(lock));
  fs.writeFileSync(path.join(MAP_DIR, "codemap.html"), html);
  console.log(`CODEMAP WRITTEN: paths=${files.length}, nodes=${nodes.length}`);
  process.exit(0);
}
const expected = new Map([["codemap.json", encode(codemap)], ["codemap.lock", encode(lock)], ["codemap.html", html]]);
const drift = [...expected].filter(([name, bytes]) => !fs.existsSync(path.join(MAP_DIR, name)) || fs.readFileSync(path.join(MAP_DIR, name), "utf8") !== bytes).map(([name]) => name);
if (drift.length) {
  console.error(`CODEMAP DRIFT: ${drift.join(", ")}. Run npm run codemap:write`);
  process.exit(1);
}
console.log(`CODEMAP PASS: paths=${files.length}, nodes=${nodes.length}, edges=${codemap.edges.length}, flows=${codemap.flows.length}`);
