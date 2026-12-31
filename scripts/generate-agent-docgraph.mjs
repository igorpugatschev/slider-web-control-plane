#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const OUT = path.join(ROOT, "docs", "agent-flow-codemap");
const JSON_PATH = path.join(OUT, "agent-docgraph.json");
const HTML_PATH = path.join(OUT, "agent-docgraph.html");
const LOCK_PATH = path.join(OUT, "agent-docgraph.lock");
const PROMPT_REGISTRY_PATH = path.join(ROOT, "configs", "prompt-flow-registry.json");
const SKIP_PREFIXES = ["docs/archive/", "docs/codemap/", "docs/agent-flow-codemap/"];

const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
const rel = (value) => value.split(path.sep).join("/");
const exists = (value) => fs.existsSync(path.join(ROOT, value));

function trackedMarkdown() {
  return [...new Set(execFileSync("git", ["ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", "*.md"], { cwd: ROOT, encoding: "utf8" })
    .split("\0").filter(Boolean))]
    .filter(exists)
    .filter((file) => !SKIP_PREFIXES.some((prefix) => file.startsWith(prefix)))
    .sort();
}

function knownSkills() {
  const root = path.join(ROOT, ".agents", "skills");
  if (!fs.existsSync(root)) return new Map();
  return new Map(fs.readdirSync(root, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && fs.existsSync(path.join(root, entry.name, "SKILL.md")))
    .map((entry) => [entry.name, `.agents/skills/${entry.name}/SKILL.md`]));
}

function resolveReference(source, raw) {
  const clean = raw.split("#", 1)[0].replace(/^<|>$/g, "");
  if (!clean || /^(?:[a-z]+:|#)/i.test(clean) || clean.includes("*")) return null;
  const candidates = [path.resolve(ROOT, path.dirname(source), clean), path.resolve(ROOT, clean)];
  for (const candidate of candidates) {
    const relative = rel(path.relative(ROOT, candidate));
    if (relative.startsWith(".reports/")) return null;
    if (!relative.startsWith("../") && exists(relative)) return relative;
  }
  return { broken: clean };
}

function addEdge(edges, seen, edge) {
  const key = `${edge.from}\0${edge.to}\0${edge.kind}\0${edge.line}`;
  if (!seen.has(key)) { seen.add(key); edges.push(edge); }
}

export function buildDocgraph() {
  const docs = trackedMarkdown();
  const skills = knownSkills();
  const promptRegistry = JSON.parse(fs.readFileSync(PROMPT_REGISTRY_PATH, "utf8"));
  const promptByPath = new Map(promptRegistry.prompts.map((entry) => [entry.path, entry]));
  const nodes = new Map(docs.map((file) => [file, {
    id: file,
    kind: promptByPath.has(file) ? "prompt" : "document",
    prompt_status: promptByPath.get(file)?.status || null,
    flow_id: promptByPath.get(file)?.flow_id || null,
    incoming: 0,
    outgoing: 0,
  }]));
  const edges = [], broken = [], seen = new Set(), fingerprints = {};
  const linkRe = /\[[^\]]*\]\(\s*<?([^)>\s]+)>?(?:\s+["'][^"']*["'])?\s*\)/g;
  const codeRe = /`([^`\n]+)`/g;
  for (const source of docs) {
    const text = fs.readFileSync(path.join(ROOT, source), "utf8");
    fingerprints[source] = sha256(text);
    let fenced = false;
    for (const [index, line] of text.split(/\r?\n/).entries()) {
      if (/^\s*```/.test(line)) { fenced = !fenced; continue; }
      if (fenced) continue;
      for (const match of line.matchAll(linkRe)) {
        const target = resolveReference(source, match[1]);
        if (target?.broken) broken.push({ from: source, target: target.broken, line: index + 1, kind: "link" });
        else if (target && target.endsWith(".md")) addEdge(edges, seen, { from: source, to: target, kind: "link", line: index + 1 });
      }
      for (const match of line.matchAll(codeRe)) {
        const token = match[1].trim();
        if ((!token.includes("/") && !token.endsWith(".md")) || /[\s*{}$|]/.test(token)) continue;
        const target = resolveReference(source, token);
        if (typeof target === "string" && target.endsWith(".md")) addEdge(edges, seen, { from: source, to: target, kind: "code-path", line: index + 1 });
      }
      for (const [name, target] of skills) {
        const pattern = new RegExp(`(?:\\$|\\x60)?${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:\\x60)?`);
        if (pattern.test(line) && source !== target) addEdge(edges, seen, { from: source, to: target, kind: "mentions-skill", line: index + 1 });
      }
    }
  }
  const promptPathById = new Map(promptRegistry.prompts.map((entry) => [entry.id, entry.path]));
  for (const entry of promptRegistry.prompts) {
    if (!entry.next_prompt) continue;
    const target = promptPathById.get(entry.next_prompt);
    if (target) addEdge(edges, seen, { from: entry.path, to: target, kind: "registry-next", line: 0 });
  }
  for (const edge of edges) {
    if (!nodes.has(edge.to)) nodes.set(edge.to, { id: edge.to, kind: edge.to.endsWith("SKILL.md") ? "skill" : "artifact", incoming: 0, outgoing: 0 });
    nodes.get(edge.from).outgoing += 1;
    nodes.get(edge.to).incoming += 1;
  }
  const unreachable = [...nodes.values()].filter((node) => ["document", "prompt"].includes(node.kind) && node.incoming === 0 && !["AGENTS.md", "README.md", "PROJECT_STATUS.md"].includes(node.id)).map((node) => node.id);
  const unreachableRequiredPrompts = [...nodes.values()].filter((node) => {
    const entry = promptByPath.get(node.id);
    return node.incoming === 0 && entry?.status === "auxiliary" && entry.invocation === "from-prompt";
  }).map((node) => node.id);
  const kinds = Object.fromEntries([...new Set(edges.map((edge) => edge.kind))].sort().map((kind) => [kind, edges.filter((edge) => edge.kind === kind).length]));
  return {
    schema_version: 1,
    title: "Slider QA control-plane documentation graph",
    rules: "tracked-markdown + markdown-link + code-path + skill-mention",
    generated_at: new Date().toISOString(),
    nodes: [...nodes.values()].sort((a, b) => a.id.localeCompare(b.id)),
    edges,
    broken,
    unreachable,
    prompt_registry: { path: rel(path.relative(ROOT, PROMPT_REGISTRY_PATH)), prompts: promptRegistry.prompts.length },
    unreachable_required_prompts: unreachableRequiredPrompts,
    stats: { documents: docs.length, nodes: nodes.size, edges: edges.length, broken: broken.length, unreachable: unreachable.length, unreachable_required_prompts: unreachableRequiredPrompts.length, kinds },
    fingerprints,
    source_digest: sha256(JSON.stringify(fingerprints)),
  };
}

const esc = (value) => String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);

export function renderDocgraph(map) {
  const rows = map.edges.map((edge) => `<tr><td><code>${esc(edge.from)}</code></td><td>${esc(edge.kind)}</td><td><code>${esc(edge.to)}</code></td><td>${edge.line}</td></tr>`).join("");
  const problems = map.broken.map((item) => `<li><code>${esc(item.from)}:${item.line}</code> → <code>${esc(item.target)}</code></li>`).join("") || "<li>нет</li>";
  return `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(map.title)}</title><style>body{font:14px system-ui;margin:0;padding:24px;background:#0f172a;color:#e2e8f0}section{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:14px;margin:14px 0}table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:6px;border-bottom:1px solid #334155}code{color:#fcd34d}.ok{color:#86efac}.bad{color:#fca5a5}</style></head><body><h1>${esc(map.title)}</h1><p>Документов ${map.stats.documents}, узлов ${map.stats.nodes}, связей ${map.stats.edges}, битых ${map.stats.broken}.</p><section><h2>Битые ссылки</h2><ul class="${map.broken.length ? "bad" : "ok"}">${problems}</ul></section><section><h2>Связи</h2><table><thead><tr><th>Источник</th><th>Тип</th><th>Цель</th><th>Строка</th></tr></thead><tbody>${rows}</tbody></table></section></body></html>`;
}

function comparable(map) { const { generated_at: _generatedAt, ...rest } = map; return rest; }

export function writeDocgraph(map) {
  const lockText = `${JSON.stringify({ schema_version: 1, source_digest: map.source_digest, stats: map.stats }, null, 2)}\n`;
  const html = renderDocgraph(map);
  if (fs.existsSync(JSON_PATH) && fs.existsSync(HTML_PATH) && fs.existsSync(LOCK_PATH)) {
    const current = JSON.parse(fs.readFileSync(JSON_PATH, "utf8"));
    const same = JSON.stringify(comparable(current)) === JSON.stringify(comparable(map))
      && fs.readFileSync(LOCK_PATH, "utf8") === lockText
      && fs.readFileSync(HTML_PATH, "utf8") === html;
    if (same) return false;
  }
  fs.mkdirSync(OUT, { recursive: true });
  fs.writeFileSync(JSON_PATH, `${JSON.stringify(map, null, 2)}\n`);
  fs.writeFileSync(HTML_PATH, html);
  fs.writeFileSync(LOCK_PATH, lockText);
  return true;
}

export function checkDocgraph(map) {
  if (map.broken.length) throw new Error(`AGENT DOCGRAPH BROKEN: ${map.broken.length}`);
  if (map.unreachable_required_prompts.length) throw new Error(`AGENT DOCGRAPH UNREACHABLE PROMPTS: ${map.unreachable_required_prompts.join(", ")}`);
  if (![JSON_PATH, HTML_PATH, LOCK_PATH].every(fs.existsSync)) throw new Error("AGENT DOCGRAPH MISSING");
  const current = JSON.parse(fs.readFileSync(JSON_PATH, "utf8"));
  if (JSON.stringify(comparable(current)) !== JSON.stringify(comparable(map))) throw new Error("AGENT DOCGRAPH STALE");
  if (fs.readFileSync(HTML_PATH, "utf8") !== renderDocgraph(current)) throw new Error("AGENT DOCGRAPH HTML DRIFT");
  const lock = JSON.parse(fs.readFileSync(LOCK_PATH, "utf8"));
  if (lock.source_digest !== map.source_digest) throw new Error("AGENT DOCGRAPH LOCK DRIFT");
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const map = buildDocgraph();
  if (process.argv.includes("--check")) {
    checkDocgraph(map);
    console.log(`AGENT DOCGRAPH CHECK: docs=${map.stats.documents} edges=${map.stats.edges} broken=${map.stats.broken}`);
  } else {
    const changed = writeDocgraph(map);
    console.log(`AGENT DOCGRAPH ${changed ? "UPDATED" : "UNCHANGED"}: docs=${map.stats.documents} edges=${map.stats.edges} broken=${map.stats.broken}`);
  }
}
