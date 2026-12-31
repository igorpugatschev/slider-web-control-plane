#!/usr/bin/env node
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const {spawnSync} = require("child_process");

const root = path.resolve(process.env.CODEMAP_ROOT || path.resolve(__dirname, ".."));
const codemapDir = path.join(root, "docs/codemap");
const jsonPath = path.join(codemapDir, "codemap.json");
const htmlPath = path.join(codemapDir, "codemap.html");
const lockPath = path.join(codemapDir, "codemap.lock");

function sha256(bytes) { return crypto.createHash("sha256").update(bytes).digest("hex"); }
function git(args, encoding = "utf8") {
  const result = spawnSync("git", args, {cwd: root, encoding});
  if (result.status !== 0) throw new Error(`git ${args.join(" ")} завершился с кодом ${result.status}`);
  return result.stdout;
}
function nulList(args) { return git(args, "buffer").toString("utf8").split("\0").filter((entry) => entry.length > 0); }
function excluded(relative) {
  return relative.startsWith("docs/codemap/") || relative.startsWith(".reports/") ||
    relative.split("/").some((part) => [".git", ".venv", ".pytest_cache", "node_modules", "vendor", "build", "dist", "cache"].includes(part));
}
function includedPaths() {
  return [...new Set([...nulList(["ls-files", "-z"]), ...nulList(["ls-files", "--others", "--exclude-standard", "-z"])])]
    .filter((relative) => !excluded(relative))
    .filter((relative) => { const absolute = path.join(root, relative); return fs.existsSync(absolute) && fs.statSync(absolute).isFile(); })
    .sort();
}
function fingerprint(paths, override = null) {
  const records = paths.map((relative) => {
    const bytes = override && override.path === relative ? override.bytes : fs.readFileSync(path.join(root, relative));
    return `${relative}\0${sha256(bytes)}`;
  });
  return sha256(Buffer.from(records.join("\n")));
}
function moduleName(relative) { return relative === "AGENTS.md" || !relative.includes("/") ? "root" : relative.split("/", 1)[0]; }
function equal(actual, expected, label) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) throw new Error(`CODEMAP STALE: ${label}`);
}

if (process.argv.includes("--write")) {
  const previousLock = JSON.parse(fs.readFileSync(lockPath, "utf8"));
  const legacyModuleSchema = Object.values(previousLock.module_fingerprints || {})
    .some((value) => value && typeof value === "object");
  const nextMap = JSON.parse(fs.readFileSync(jsonPath, "utf8"));
  const previousHtml = fs.readFileSync(htmlPath, "utf8");
  const now = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  const head = git(["rev-parse", "HEAD"]).trim();
  const included = includedPaths();
  const untracked = nulList(["ls-files", "--others", "--exclude-standard", "-z"])
    .filter((relative) => included.includes(relative));
  const stagedAdded = nulList(["diff", "--cached", "--name-only", "--diff-filter=A", "-z"])
    .filter((relative) => included.includes(relative));
  const introducedSinceHead = [...new Set([...untracked, ...stagedAdded])].sort();
  const status = nulList(["status", "--porcelain=v1", "-z", "--untracked-files=all"]);
  const dirty = [...new Set(status.map((line) => line.slice(3)).filter((relative) => !relative.startsWith("docs/codemap/")))].sort();
  const grouped = {};
  for (const relative of included) (grouped[moduleName(relative)] ||= []).push(relative);
  nextMap.generated_at = now;
  nextMap.generated_from_commit = head;
  fs.writeFileSync(jsonPath, `${JSON.stringify(nextMap, null, 2)}\n`);
  const embedded = JSON.stringify(nextMap, null, legacyModuleSchema ? 2 : 0).replace(/</g, "\\u003c");
  const nextHtml = previousHtml
    .replace(/<div class="meta">[^<]*<\/div>/g, `<div class="meta">${now} · commit ${head.slice(0, 12)} · dirty authored snapshot</div>`)
    .replace(/<script id="codemap-data" type="application\/json">[\s\S]*?<\/script>/g, `<script id="codemap-data" type="application/json">${embedded}</script>`);
  fs.writeFileSync(htmlPath, nextHtml);
  const nextModuleFingerprints = legacyModuleSchema
    ? Object.fromEntries(Object.entries(previousLock.module_fingerprints).map(([name, value]) => [
        name,
        {...value, sha256: fingerprint(value.paths)},
      ]))
    : Object.fromEntries(Object.keys(grouped).sort().map((name) => [name, fingerprint(grouped[name])]));
  const nextLock = {
    ...previousLock,
    current_commit: head,
    generated_from_commit: head,
    working_tree_dirty: dirty.length > 0,
    generated_at: now,
    included_untracked_authored_paths: introducedSinceHead,
    dirty_authored_paths: dirty,
    ...(legacyModuleSchema ? {tracked_path_count: included.length} : {included_path_count: included.length}),
    repository_fingerprint: fingerprint(included),
    module_fingerprints: nextModuleFingerprints,
  };
  if (legacyModuleSchema) {
    nextLock.embedded_json_sha256 = sha256(fs.readFileSync(jsonPath));
    nextLock.codemap_json_sha256 = nextLock.embedded_json_sha256;
    nextLock.codemap_html_sha256 = sha256(fs.readFileSync(htmlPath));
  }
  fs.writeFileSync(lockPath, `${JSON.stringify(nextLock, null, 2)}\n`);
}

const lock = JSON.parse(fs.readFileSync(lockPath, "utf8"));
const codemap = JSON.parse(fs.readFileSync(jsonPath, "utf8"));
const html = fs.readFileSync(htmlPath, "utf8");
const match = html.match(/<script id="codemap-data" type="application\/json">([\s\S]*?)<\/script>/);
if (!match) throw new Error("CODEMAP STALE: embedded JSON отсутствует");
const embedded = JSON.parse(match[1]);
equal(embedded, codemap, "HTML embedded JSON != codemap.json");
const head = git(["rev-parse", "HEAD"]).trim();
const parents = git(["rev-list", "--parents", "-n", "1", "HEAD"]).trim().split(/\s+/).slice(1);
const headPaths = git(["diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"])
  .trim().split("\n").filter(Boolean).sort();
const codemapPaths = [
  "docs/codemap/codemap.html",
  "docs/codemap/codemap.json",
  "docs/codemap/codemap.lock",
];
const generatedFromParent = parents.includes(lock.generated_from_commit) &&
  codemapPaths.every((relative) => headPaths.includes(relative));
const commitBound = lock.generated_from_commit === head || generatedFromParent;
if (!commitBound) throw new Error("CODEMAP STALE: source commit");
if (lock.current_commit !== undefined) equal(lock.current_commit, lock.generated_from_commit, "legacy current commit");
equal(codemap.generated_from_commit, lock.generated_from_commit, "JSON/lock commit");
equal(codemap.generated_at, lock.generated_at, "JSON/lock generation time");

const included = includedPaths();
equal(lock.included_path_count ?? lock.tracked_path_count, included.length, "included path count");
equal(lock.repository_fingerprint, fingerprint(included), "repository fingerprint");
const grouped = {};
for (const relative of included) (grouped[moduleName(relative)] ||= []).push(relative);
const legacyModuleSchema = Object.values(lock.module_fingerprints || {})
  .some((value) => value && typeof value === "object");
const modules = legacyModuleSchema
  ? Object.fromEntries(Object.entries(lock.module_fingerprints).map(([name, value]) => [
      name,
      {...value, sha256: fingerprint(value.paths)},
    ]))
  : Object.fromEntries(Object.keys(grouped).sort().map((name) => [name, fingerprint(grouped[name])]));
equal(lock.module_fingerprints, modules, "module fingerprints");

const untracked = nulList(["ls-files", "--others", "--exclude-standard", "-z"])
  .filter((relative) => included.includes(relative));
const stagedAdded = nulList(["diff", "--cached", "--name-only", "--diff-filter=A", "-z"])
  .filter((relative) => included.includes(relative));
const authoredPathsIntroducedSinceHead = [...new Set([...untracked, ...stagedAdded])].sort();
if (generatedFromParent) {
  const committedAuthoredPaths = headPaths.filter((relative) => !relative.startsWith("docs/codemap/")).sort();
  if (!lock.included_untracked_authored_paths.every((relative) => committedAuthoredPaths.includes(relative))) {
    throw new Error("CODEMAP STALE: committed untracked authored paths");
  }
  equal(lock.working_tree_dirty, committedAuthoredPaths.length > 0, "committed working tree state");
  equal(lock.dirty_authored_paths, committedAuthoredPaths, "committed authored paths");
} else {
  equal(lock.included_untracked_authored_paths, authoredPathsIntroducedSinceHead, "included untracked authored paths");
  const status = nulList(["status", "--porcelain=v1", "-z", "--untracked-files=all"]);
  const dirty = [...new Set(status.map((line) => line.slice(3)).filter((relative) => !relative.startsWith("docs/codemap/")))].sort();
  equal(lock.working_tree_dirty, dirty.length > 0, "working tree state");
  equal(lock.dirty_authored_paths, dirty, "dirty authored paths");
}

if (!included.length) throw new Error("CODEMAP STALE: пустой scan scope");
const sample = included[0];
const original = fs.readFileSync(path.join(root, sample));
const changed = Buffer.concat([original, Buffer.from("\n# codemap-negative-byte-drift")]);
if (fingerprint(included, {path: sample, bytes: changed}) === lock.repository_fingerprint) {
  throw new Error("CODEMAP INVALID: negative byte drift не меняет fingerprint");
}

const ids = new Set(codemap.nodes.map((node) => node.id));
if (ids.size !== codemap.nodes.length) throw new Error("CODEMAP INVALID: duplicate node id");
for (const node of codemap.nodes) {
  const sourcePaths = node.path ? [node.path] : (node.sources || []).map((source) => source.path);
  if (!sourcePaths.length) throw new Error(`CODEMAP INVALID: node ${node.id} has no source path`);
  for (const sourcePath of sourcePaths) {
    if (!fs.existsSync(path.join(root, sourcePath))) throw new Error(`CODEMAP INVALID: node path ${sourcePath}`);
  }
  for (const testPath of node.tests || []) {
    if (!fs.existsSync(path.join(root, testPath))) throw new Error(`CODEMAP INVALID: test path ${testPath}`);
  }
}
for (const edge of codemap.edges) if (!ids.has(edge.from) || !ids.has(edge.to)) throw new Error("CODEMAP INVALID: edge endpoint");
for (const flow of codemap.flows) for (const step of flow.steps) if (!ids.has(step)) throw new Error("CODEMAP INVALID: flow step");

console.log(JSON.stringify({status: "PASS", included_paths: included.length, modules: Object.keys(modules).length, nodes: codemap.nodes.length, edges: codemap.edges.length, flows: codemap.flows.length, negative_byte_drift: "PASS"}));
