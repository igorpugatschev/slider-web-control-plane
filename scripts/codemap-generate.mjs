#!/usr/bin/env node
/**
 * Генерирует docs/codemap/{codemap.html,codemap.json,codemap.lock} для QA-control
 * репозитория без собственного специализированного генератора. Контракт совпадает с картой slider-web-control-plane:
 * те же поля, тот же алгоритм fingerprints, HTML встраивает JSON без изменений.
 *
 * Использование: node scripts/codemap-generate.mjs --root /путь/к/репозиторию
 *
 * Связи строятся только по доказанным литералам импортов; непроверяемое не
 * реконструируется, а отсутствует. Flows не выдумываются: они остаются пустыми,
 * пока не появятся доказанные шаги.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const args = process.argv.slice(2);
const rootIndex = args.indexOf("--root");
if (rootIndex === -1 || !args[rootIndex + 1]) {
  console.error("ERROR: --root <path> обязателен");
  process.exit(2);
}
const ROOT = path.resolve(args[rootIndex + 1]);
const specializedGenerators = new Map([
  ["slider-web-control-plane", "node scripts/update-codexcli-codemap.mjs"],
  ["slider-autotests", "node scripts/codemap-generate.mjs --root ."],
]);
const specializedCommand = specializedGenerators.get(path.basename(ROOT));
if (specializedCommand) {
  console.error(
    `ERROR: для ${path.basename(ROOT)} используйте ${specializedCommand} (специализированная карта)`,
  );
  process.exit(2);
}
const MAP_DIR = path.join(ROOT, "docs", "codemap");
const excluded = [".git", ".venv", "node_modules", "vendor", "build", "dist", "cache", ".cache", ".reports", "docs/codemap"];
const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
const posix = (value) => value.replaceAll("\\", "/");
const ignored = (file) => excluded.some((entry) => file === entry || file.startsWith(`${entry}/`));

const exec = (command, commandArgs) =>
  execFileSync(command, commandArgs, { cwd: ROOT, encoding: "utf8" });

const files = exec("git", ["ls-files", "--cached", "--others", "--exclude-standard", "-z"])
  .split("\0")
  .filter(Boolean)
  .map(posix)
  .filter((file) => !ignored(file))
  .filter((file) => {
    const absolute = path.join(ROOT, file);
    return fs.existsSync(absolute) && fs.statSync(absolute).isFile();
  })
  .sort();

const commit = exec("git", ["rev-parse", "HEAD"]).trim();
const dirty = exec("git", ["status", "--porcelain", "--untracked-files=normal"]).trim().length > 0;
const generatedAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
const repoName = path.basename(ROOT);

// --- модули -------------------------------------------------------------------
// docs-профиль (slider-qa-docs или --docs): узлы на уровень глубже, чтобы
// документация была связана, а не свалена в один узел; при переполнении
// (> MODULE_LIMIT) возвращаемся к верхнему уровню.
const docsProfile = args.includes("--docs") || repoName === "slider-qa-docs";
const MODULE_LIMIT = 20;
const topModuleOf = (file) => {
  const parts = file.split("/");
  return parts.length === 1 ? "(root)" : parts[0];
};
const nestedModuleOf = (file) => {
  const parts = file.split("/");
  if (parts.length === 1) return "(root)";
  return parts.length > 2 ? `${parts[0]}/${parts[1]}` : parts[0];
};
const buildModuleFiles = (moduleOfFn) => {
  const result = new Map();
  for (const file of files) {
    const moduleId = moduleOfFn(file);
    if (!result.has(moduleId)) result.set(moduleId, []);
    result.get(moduleId).push(file);
  }
  return result;
};
let moduleOf = docsProfile ? nestedModuleOf : topModuleOf;
let moduleFiles = buildModuleFiles(moduleOf);
if (moduleFiles.size > MODULE_LIMIT) {
  moduleOf = topModuleOf;
  moduleFiles = buildModuleFiles(moduleOf);
}

const slug = (value) =>
  value.replace(/[^a-zA-Z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "root";

const TEST_PATTERN = /(^|\/)(tests?|__tests__)\//;
const TEST_FILE_PATTERN = /(^|\/)(test[_-][^/]*|[^/]*[._-]test|test_[^/]*)\.(js|mjs|cjs|ts|py)$/;
const ENTRY_MARKERS = [
  { pattern: /^#!.*\b(node|python3?|sh|bash)\b/, symbol: "shebang" },
  { pattern: /if __name__ == ["']__main__["']/, symbol: 'if __name__ == "__main__"' },
  { pattern: /def main\s*\(/, symbol: "def main" },
  { pattern: /function main\s*\(/, symbol: "function main" },
  { pattern: /export const main\s*=/, symbol: "export const main" },
];

const nodes = [];
const evidenceByPath = new Map();
for (const [moduleId, moduleFilesList] of [...moduleFiles.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
  const id = slug(moduleId);
  const entrypoints = [];
  const tests = [];
  const evidence = [];
  for (const file of moduleFilesList) {
    const isTest = TEST_PATTERN.test(file) || TEST_FILE_PATTERN.test(file);
    if (isTest) {
      tests.push(file);
      continue;
    }
    const absolute = path.join(ROOT, file);
    const text = fs.readFileSync(absolute, "utf8");
    const marker = ENTRY_MARKERS.find((candidate) => candidate.pattern.test(text));
    if (marker) {
      entrypoints.push(file);
      evidence.push({ path: file, symbol: marker.symbol });
    }
    evidenceByPath.set(file, text);
  }
  nodes.push({
    id,
    path: moduleId === "(root)" ? "." : moduleId,
    role: `Каталог ${moduleId}: ${moduleFilesList.length} файлов в scope`,
    entrypoints: entrypoints.slice(0, 8),
    tests: tests.slice(0, 12),
    constraints: [],
    evidence: evidence.slice(0, 6),
    files: moduleFilesList.length,
  });
}

// --- связи --------------------------------------------------------------------
// Обычный профиль: разрешённые импорты внутрь другого модуля.
// docs-профиль: только доказуемые связи документации — markdown-ссылки,
// PlantUML include и общие ID-токены (requirement / test-case / automation),
// встречающиеся в файлах разных модулей. Недоказуемое не реконструируется.
const fileSet = new Set(files);
const nodeByModule = new Map(nodes.map((node) => [node.path, node]));
const edges = [];
const edgeIndex = new Map();
const EDGE_LIMIT = 300;
const EDGE_EVIDENCE_LIMIT = 8;

const pushEdge = (fromModule, toModule, type, file, symbol) => {
  if (!fromModule || !toModule || fromModule === toModule) return;
  const key = `${fromModule}->${toModule}:${type}`;
  let edge = edgeIndex.get(key);
  if (!edge) {
    if (edgeIndex.size >= EDGE_LIMIT) return;
    edge = { from: slug(fromModule), to: slug(toModule), type, evidence: [] };
    edgeIndex.set(key, edge);
    edges.push(edge);
  }
  if (edge.evidence.length >= EDGE_EVIDENCE_LIMIT) return;
  if (edge.evidence.some((item) => item.path === file && item.symbol === symbol)) return;
  edge.evidence.push({ path: file, symbol });
};

const resolveDocTarget = (file, literal) => {
  const clean = literal.split("#")[0].trim();
  if (!clean || /^[a-z][a-z0-9+.-]*:/i.test(clean) || clean.startsWith("/")) return null;
  const candidate = path.posix.normalize(path.posix.join(path.posix.dirname(file), clean));
  return fileSet.has(candidate) ? candidate : null;
};

if (docsProfile) {
  const MD_LINK = /\]\(([^)\s]+)\)/g;
  const PUML_INCLUDE = /^\s*!include(?:url|sub)?\s+(\S+)/gm;
  const ID_TOKEN = /\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}\b/g;
  const tokenModules = new Map();
  for (const file of files) {
    const text = evidenceByPath.get(file) || "";
    const fromModule = moduleOf(file);
    if (/\.(md|markdown)$/i.test(file)) {
      for (const match of text.matchAll(MD_LINK)) {
        const target = resolveDocTarget(file, match[1]);
        if (target) pushEdge(fromModule, moduleOf(target), "links", file, match[1]);
      }
    }
    if (/\.puml$/i.test(file)) {
      for (const match of text.matchAll(PUML_INCLUDE)) {
        const target = resolveDocTarget(file, match[1]);
        if (target) pushEdge(fromModule, moduleOf(target), "includes", file, match[1]);
      }
    }
    if (/\.(md|markdown|puml)$/i.test(file)) {
      for (const token of new Set(text.match(ID_TOKEN) || [])) {
        if (token.length > 40) continue;
        if (!tokenModules.has(token)) tokenModules.set(token, new Map());
        const modules = tokenModules.get(token);
        if (!modules.has(fromModule)) modules.set(fromModule, file);
      }
    }
  }
  for (const [token, modules] of tokenModules) {
    if (modules.size < 2 || modules.size > 6) continue;
    const entries = [...modules.entries()];
    for (const [fromModule, file] of entries) {
      for (const [toModule] of entries) {
        pushEdge(fromModule, toModule, "references", file, token);
      }
    }
  }
} else {
  const importPatterns = [
    /(?:import|export)[^'"\n]*from\s+['"]([^'"]+)['"]/g,
    /require\(\s*['"]([^'"]+)['"]\s*\)/g,
    /import\(\s*['"]([^'"]+)['"]\s*\)/g,
    /^\s*from\s+([\w.]+)\s+import\s/gm,
    /^\s*import\s+([\w.]+)\s*$/gm,
  ];

  const resolveImport = (file, literal) => {
    const dir = path.posix.dirname(file);
    const candidates = [];
    if (literal.startsWith(".")) {
      const base = path.posix.normalize(path.posix.join(dir, literal));
      candidates.push(base, `${base}.js`, `${base}.mjs`, `${base}.ts`, `${base}.tsx`, `${base}.py`, `${base}/index.ts`, `${base}/index.js`);
    } else if (/^[\w.]+$/.test(literal) && file.endsWith(".py")) {
      const base = literal.replaceAll(".", "/");
      candidates.push(`${base}.py`, `${base}/__init__.py`);
    }
    return candidates.find((candidate) => fileSet.has(candidate));
  };

  for (const file of files) {
    const text = evidenceByPath.get(file);
    if (!text) continue;
    const fromModule = moduleOf(file);
    const literals = new Set();
    for (const pattern of importPatterns) {
      for (const match of text.matchAll(pattern)) {
        literals.add(match[1]);
      }
    }
    for (const literal of literals) {
      const resolved = resolveImport(file, literal);
      if (!resolved) continue;
      pushEdge(fromModule, moduleOf(resolved), "imports", file, literal);
    }
  }
}

// --- fingerprints: тот же алгоритм, что в карте control-plane -----------------
// В fingerprints входят код и конфигурация; документация и изображения
// исключены: правка .md не должна делать карту stale.
const DOC_PATTERN = /\.(md|markdown|txt|rst|png|jpe?g|gif|svg|pdf|ico)$/i;
const fingerprints = {};
for (const node of nodes) {
  const selected = (moduleFiles.get(node.path === "." ? "(root)" : node.path) || [])
    .filter((file) => docsProfile || !DOC_PATTERN.test(file));
  const bytes = selected.map((file) =>
    Buffer.concat([Buffer.from(file), Buffer.from([0]), fs.readFileSync(path.join(ROOT, file)), Buffer.from([0])]),
  );
  fingerprints[node.id] = sha256(Buffer.concat(bytes));
}

const map = {
  generated_at: generatedAt,
  generated_from_commit: commit,
  scope: nodes.map((node) => (node.path === "." ? "(root)" : `${node.path}/`)),
  nodes: nodes.map(({ files: _files, ...rest }) => rest),
  edges,
  flows: [],
};

const lock = {
  current_commit: commit,
  working_tree_dirty: dirty,
  generated_at: generatedAt,
  scanned_scope: map.scope,
  excluded_directories: excluded,
  fingerprint_algorithm:
    "sha256(path UTF-8 + NUL + current file bytes + NUL), files sorted lexicographically",
  fingerprint_scope: docsProfile
    ? "весь scope, включая документацию (*.md, *.markdown, *.txt, *.rst, *.puml) и изображения"
    : "код и конфигурация; документация (*.md, *.markdown, *.txt, *.rst) и изображения (*.png, *.jpg, *.jpeg, *.gif, *.svg, *.pdf, *.ico) исключены",
  module_fingerprints: fingerprints,
};

const jsonText = JSON.stringify(map, null, 2);
const html = renderHtml(repoName, jsonText, sha256(`${jsonText}\n`));

const nodeIds = new Set(map.nodes.map((node) => node.id));
if (map.edges.some((edge) => !nodeIds.has(edge.from) || !nodeIds.has(edge.to))) {
  throw new Error("edge ссылается на отсутствующий node");
}

if (args.includes("--check")) {
  const lockPath = path.join(MAP_DIR, "codemap.lock");
  let previous;
  try {
    previous = JSON.parse(fs.readFileSync(lockPath, "utf8"));
  } catch {
    console.error("CODEMAP CHECK: FAIL — docs/codemap/codemap.lock отсутствует или не читается");
    process.exit(1);
  }
  const previousFingerprints = previous.module_fingerprints || {};
  const stale = Object.keys(fingerprints).filter(
    (id) => previousFingerprints[id] !== fingerprints[id],
  );
  const removed = Object.keys(previousFingerprints).filter(
    (id) => !(id in fingerprints),
  );
  if (stale.length || removed.length) {
    for (const id of stale) console.error(`CODEMAP STALE_NODE: ${id}`);
    for (const id of removed) console.error(`CODEMAP STALE_NODE: ${id} (модуль исчез)`);
    console.error(`CODEMAP CHECK: FAIL — несвежих модулей: ${stale.length + removed.length}`);
    process.exit(1);
  }
  console.log(`CODEMAP CHECK: PASS — ${Object.keys(fingerprints).length} модулей актуальны`);
  process.exit(0);
}

fs.mkdirSync(MAP_DIR, { recursive: true });
fs.writeFileSync(path.join(MAP_DIR, "codemap.json"), `${jsonText}\n`);
fs.writeFileSync(path.join(MAP_DIR, "codemap.lock"), `${JSON.stringify(lock, null, 2)}\n`);
fs.writeFileSync(path.join(MAP_DIR, "codemap.html"), html);

function renderHtml(name, data, dataHash) {
  return `<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="codemap-json-sha256" content="${dataHash}">
<title>${name} · codemap</title>
<style>
  :root { color-scheme: dark; }
  body { margin: 0; background: #0f1419; color: #e6e6e6; font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
  header { padding: 16px 20px; border-bottom: 1px solid #24303a; }
  h1 { font-size: 16px; margin: 0 0 4px; }
  .meta { color: #8ba1b2; font-size: 12px; }
  main { display: grid; grid-template-columns: 320px 1fr; gap: 0; height: calc(100vh - 64px); }
  #list { border-right: 1px solid #24303a; overflow: auto; padding: 12px; }
  input[type=search] { width: 100%; padding: 8px; background: #131c23; border: 1px solid #24303a; color: #e6e6e6; border-radius: 6px; }
  .node { padding: 8px 10px; border: 1px solid #24303a; border-radius: 6px; margin-top: 8px; cursor: pointer; }
  .node:hover { border-color: #3d5262; }
  .node.active { border-color: #4c9aff; background: #131c23; }
  .node .role { color: #8ba1b2; font-size: 12px; }
  #detail { padding: 16px 20px; overflow: auto; }
  .tag { display: inline-block; padding: 1px 6px; border: 1px solid #3d5262; border-radius: 4px; font-size: 11px; color: #8ba1b2; margin-right: 4px; }
  code { color: #b6d7a8; }
  ul { padding-left: 18px; }
  .legend span { margin-right: 12px; }
</style>
</head>
<body>
<header>
  <h1>${name}</h1>
  <div class="meta">${generatedAt} · commit ${commit}</div>
  <div class="meta legend"><span>nodes: ${map.nodes.length}</span><span>edges: ${map.edges.length}</span><span>flows: ${map.flows.length}</span><span>${docsProfile ? "profile: docs" : "scope: репозиторий"}</span></div>
</header>
<main>
  <section id="list"><input id="search" type="search" placeholder="Фильтр модулей…"><div id="nodes"></div></section>
  <section id="detail"><p>Выберите модуль слева: появятся вызывающие модули, зависимости и тесты.</p></section>
</main>
<script id="codemap-data" type="application/json">${data}</script>
<script>
const map = JSON.parse(document.getElementById('codemap-data').textContent);
const nodesEl = document.getElementById('nodes');
const detail = document.getElementById('detail');
const stat = (array) => (array && array.length ? array : ['—']);
function render(filter = '') {
  nodesEl.innerHTML = '';
  map.nodes.filter((node) => node.id.includes(filter.toLowerCase())).forEach((node) => {
    const el = document.createElement('div');
    el.className = 'node';
    el.dataset.id = node.id;
    el.innerHTML = '<div><code>' + node.id + '</code></div><div class="role">' + node.role + '</div>';
    el.onclick = () => select(node.id);
    nodesEl.appendChild(el);
  });
}
function select(id) {
  document.querySelectorAll('.node').forEach((el) => el.classList.toggle('active', el.dataset.id === id));
  const node = map.nodes.find((item) => item.id === id);
  const incoming = map.edges.filter((edge) => edge.to === id);
  const outgoing = map.edges.filter((edge) => edge.from === id);
  detail.innerHTML =
    '<h2><code>' + node.id + '</code></h2><p>' + node.role + '</p>' +
    '<p>' + stat(node.tests).map((t) => '<span class="tag">test</span> <code>' + t + '</code>').join('<br>') + '</p>' +
    '<h3>Вызывают (' + incoming.length + ')</h3><ul>' + incoming.map((e) => '<li><code>' + e.from + '</code> <span class="tag">' + (e.type || 'edge') + '</span> ← ' + e.evidence.map((x) => x.path).join(', ') + '</li>').join('') + '</ul>' +
    '<h3>Зависит от (' + outgoing.length + ')</h3><ul>' + outgoing.map((e) => '<li><code>' + e.to + '</code> <span class="tag">' + (e.type || 'edge') + '</span> ← ' + e.evidence.map((x) => x.path).join(', ') + '</li>').join('') + '</ul>' +
    '<h3>Entrypoints</h3><ul>' + stat(node.entrypoints).map((p) => '<li><code>' + p + '</code></li>').join('') + '</ul>';
}
document.getElementById('search').addEventListener('input', (event) => render(event.target.value));
render();
</script>
</body>
</html>
`;
}

console.log(
  `CODEMAP UPDATED: root=${ROOT}, files=${files.length}, nodes=${map.nodes.length}, edges=${map.edges.length}, flows=${map.flows.length}`,
);
