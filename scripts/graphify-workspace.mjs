#!/usr/bin/env node
// Центральные индексы: исходные checkout только читаются, MCP остаётся штатным.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import os from "node:os";
import { spawnSync, execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { resolveExecutable, validateGraph } from "./run-graphify-mcp.mjs";
import { graphifyRoots, graphifyRepositoryPaths } from "./lib/graphify-paths.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const config = JSON.parse(fs.readFileSync(path.join(ROOT, "configs/mcp/graphify.json"), "utf8"));
const indexRoot = graphifyRoots(ROOT, config).indexRoot;
const registryFile = path.join(indexRoot, "registry.json");
const git = (root, args) => execFileSync("git", ["-C", root, ...args], { encoding: "utf8", windowsHide: true }).trim();
const hash = value => crypto.createHash("sha256").update(value).digest("hex");

// Мёртвый владелец никогда не блокирует работу параллельных агентов: lock
// крадётся, когда владелец доказанно мёртв (тот же host, pid не жив, истёг
// grace на хвост extractor-а и повторное использование pid) либо когда lock
// чужого host не продлевался дольше суток. Живой владелец не крадётся.
const LOCK_GRACE_MS = 5 * 60_000;
const LOCK_FOREIGN_STALE_MS = 24 * 60 * 60_000;

function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return true; // pid 0/нечисловой: консервативно жив
  try { process.kill(pid, 0); return true; }
  catch (error) { return error.code === "EPERM"; }
}

export function lockIsStale(file) {
  let content, age;
  try {
    content = fs.readFileSync(file, "utf8");
    age = Date.now() - fs.statSync(file).mtimeMs;
  } catch (error) {
    // После исчезновения файла по тому же пути уже может быть новый владелец.
    if (error.code === "ENOENT") return false;
    throw error;
  }
  try {
    const owner = JSON.parse(content);
    const started = Date.parse(owner.started_at);
    if (Number.isFinite(started)) age = Date.now() - started;
    if (owner.host === os.hostname()) return !pidAlive(owner.pid) && age >= LOCK_GRACE_MS;
  } catch { /* не JSON: решает только возраст файла */ }
  return age >= LOCK_FOREIGN_STALE_MS;
}

export function acquireFileLock(file, { timeoutMs = 0 } = {}) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const owner = JSON.stringify({ pid: process.pid, host: os.hostname(), token: crypto.randomUUID(), started_at: new Date().toISOString() });
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    let fd;
    try { fd = fs.openSync(file, "wx", 0o600); }
    catch (error) {
      if (error.code !== "EEXIST") throw error;
      if (lockIsStale(file)) {
        console.warn(`GRAPHIFY LOCK STALE: владелец не жив, крадётся ${file}`);
        try { fs.unlinkSync(file); }
        catch (staleError) { if (staleError.code !== "ENOENT") throw staleError; }
        continue;
      }
      if (Date.now() >= deadline) {
        const busy = new Error(`GRAPHIFY LOCKED: ${file}; проверьте владельца lock`);
        busy.code = "GRAPHIFY_LOCKED";
        throw busy;
      }
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, Math.min(50, Math.max(1, deadline - Date.now())));
      continue;
    }
    try { fs.writeFileSync(fd, owner); }
    catch (error) { fs.closeSync(fd); fs.unlinkSync(file); throw error; }
    fs.closeSync(fd);
    let released = false;
    return () => {
      if (released) return;
      if (fs.readFileSync(file, "utf8") !== owner) throw new Error(`GRAPHIFY LOCK OWNER CHANGED: ${file}`);
      fs.unlinkSync(file);
      released = true;
    };
  }
}

export function withFileLock(file, operation, options) {
  const release = acquireFileLock(file, options);
  try { return operation(); } finally { release(); }
}

export function updateRegistryEntry(file, entry) {
  return withFileLock(`${file}.lock`, () => {
    // Перечитываем внутри lock: snapshot до extraction теряет чужие записи.
    const registry = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, "utf8")) : { schema_version: 1, repositories: [] };
    const sameSlot = item => item.name === entry.name && (entry.project_path
      ? item.project_path === entry.project_path || (!item.project_path && (item.source_root === entry.source_root
        || (!item.source_root && path.basename(entry.project_path) === entry.name)))
      : !item.project_path && !item.source_root);
    const previous = registry.repositories.find(sameSlot);
    registry.repositories = registry.repositories.filter(item => !sameSlot(item)).concat({ ...previous, ...entry });
    const temporary = `${file}.${process.pid}.${crypto.randomUUID()}.tmp`;
    try {
      fs.writeFileSync(temporary, JSON.stringify(registry, null, 2) + "\n");
      fs.renameSync(temporary, file);
    } finally { fs.rmSync(temporary, { force: true }); }
  }, { timeoutMs: 5000 });
}

// Консервативный scope: все Git-visible файлы, включая untracked, без ignored.
// Исключённые extractor-ом файлы также учитываются: это может потребовать лишний
// refresh, но не позволяет пропустить изменение входных данных.
export function sourceSnapshot(root, recipe = {}) {
  const head = git(root, ["rev-parse", "HEAD"]);
  const candidates = execFileSync("git", ["-C", root, "ls-files", "--cached", "--others", "--exclude-standard", "-z"], {
    encoding: "utf8", windowsHide: true,
  }).split("\0").filter(Boolean);
  const files = [];
  const buffer = Buffer.allocUnsafe(1024 * 1024);
  const digest = crypto.createHash("sha256").update(JSON.stringify(recipe) + "\n");
  for (const file of [...new Set(candidates)].sort()) {
    const absolute = path.join(root, file);
    let stat;
    try { stat = fs.lstatSync(absolute); }
    catch (error) { if (error.code === "ENOENT") continue; throw error; }
    if (stat.isSymbolicLink()) {
      // Цель может меняться независимо от Git: без её полного scope READY недоказуем.
      throw new Error("Fingerprint не поддерживает symlink-входы; нужен отдельный scope");
    }
    if (stat.isDirectory()) throw new Error("Fingerprint не поддерживает submodule-входы; нужен отдельный scope");
    if (!stat.isFile()) throw new Error("Неподдерживаемый тип source-входа");
    const content = crypto.createHash("sha256");
    const fd = fs.openSync(absolute, "r");
    try {
      let length;
      while ((length = fs.readSync(fd, buffer, 0, buffer.length, null)) > 0) content.update(buffer.subarray(0, length));
    } finally { fs.closeSync(fd); }
    digest.update(JSON.stringify([file, content.digest("hex")]) + "\n");
    files.push(file);
  }
  if (git(root, ["rev-parse", "HEAD"]) !== head) throw new Error("HEAD изменился во время fingerprint");
  return {
    head, files,
    dirty: Boolean(git(root, ["status", "--porcelain", "--untracked-files=all"])),
    fingerprint: { algorithm: "sha256-git-visible-v1", sha256: digest.digest("hex"), files: files.length },
  };
}

export function assertSourceSnapshot(entry, current) {
  if (entry.source_sha !== current.head) throw new Error("SHA исходников изменился");
  const expected = entry.source_fingerprint;
  if (!expected || expected.algorithm !== current.fingerprint.algorithm) {
    throw new Error("нет content fingerprint; требуется однократный --refresh");
  }
  if (expected.sha256 !== current.fingerprint.sha256 || expected.files !== current.fingerprint.files) {
    throw new Error("Содержимое или состав source-входов изменился; требуется --refresh");
  }
}

export function repositoryPaths(name, root = ROOT, declaration = config) {
  return graphifyRepositoryPaths(name, root, declaration);
}

export function documentGraph(root, files, codeNodes = []) {
  const nodes = [];
  const links = [];
  const ids = new Map();
  const docs = files.filter(file => /\.md$/i.test(file) && !file.split("/").some(part => ["node_modules", "vendor", "dist", "build"].includes(part)));
  const content = new Map();
  for (const file of docs) {
    const text = fs.readFileSync(path.join(root, file), "utf8");
    const id = `doc:${file}`;
    ids.set(file, id);
    content.set(file, text);
    const lines = text.split(/\r?\n/);
    const title = lines.find(line => /^#\s+/.test(line))?.replace(/^#\s+/, "") ?? file;
    nodes.push({ id, label: `${title} (${file})`, file_type: "document", source_file: file, source_location: "L1", attributes: { excerpt: text.slice(0, 600), sha256: hash(text) } });
    let fenced = false;
    const sections = [];
    for (let line = 0; line < lines.length; line += 1) {
      if (/^\s*(```|~~~)/.test(lines[line])) { fenced = !fenced; continue; }
      const heading = !fenced && /^(#{1,6})\s+(.+)$/.exec(lines[line]);
      if (!heading) continue;
      const sectionId = `${id}#L${line + 1}`;
      sections.push({ id: sectionId, line, anchor: heading[2].toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, '').replace(/\s+/g, '-') });
      nodes.push({ id: sectionId, label: heading[2], file_type: "document", source_file: file, source_location: `L${line + 1}`, attributes: { excerpt: lines.slice(line, line + 12).join("\n").slice(0, 600) } });
      links.push({ source: id, target: sectionId, relation: "contains", confidence: "EXTRACTED", source_file: file, source_location: `L${line + 1}` });
    }
    // Ограниченные полные chunks, а не первые 600 символов секции.
    const boundaries = [{ id, line: 0 }, ...sections.filter(section => section.line > 0)];
    for (let index = 0; index < boundaries.length; index += 1) {
      const section = boundaries[index];
      const body = lines.slice(section.line, boundaries[index + 1]?.line ?? lines.length).join('\n');
      for (let offset = 0; offset < body.length; offset += 1200) {
        const chunkId = `${section.id}:chunk:${offset}`;
        nodes.push({ id: chunkId, label: `${title}: текст ${section.line + 1}/${offset}`, file_type: 'document', source_file: file,
          source_location: `L${section.line + 1 + body.slice(0, offset).split('\n').length - 1}`,
          attributes: { text: body.slice(offset, offset + 1200), section: section.id, offset } });
        links.push({ source: section.id, target: chunkId, relation: 'contains', confidence: 'EXTRACTED', source_file: file, source_location: `L${section.line + 1}` });
      }
    }
    content.set(file, { text, sections });
  }
  for (const [file, document] of content) {
    const { text } = document;
    for (const match of text.matchAll(/\[[^\]]*\]\(([^\s)]+)(?:\s+"[^"]*")?\)/g)) {
      let target;
      try { target = decodeURIComponent(match[1].replace(/^<|>$/g, "").split("#")[0]); } catch { continue; }
      if (!target || /^(?:[a-z]+:|\/)/i.test(target)) continue;
      const relative = path.posix.normalize(path.posix.join(path.posix.dirname(file), target));
      const anchor = match[1].split('#')[1];
      let destination = ids.get(relative);
      if (destination && anchor) {
        try { destination = content.get(relative)?.sections.find(section => section.anchor === decodeURIComponent(anchor))?.id ?? destination; }
        catch { continue; }
      }
      if (!destination) {
        const line = /^L(\d+)/.exec(anchor ?? '');
        const candidates = codeNodes.filter(node => node.source_file?.replaceAll('\\', '/') === relative &&
          (!line || node.source_location === `L${line[1]}`));
        // Без строки предпочитаем file-node; не угадываем символ среди overloads.
        const chosen = line ? candidates : candidates.filter(node => !node._callable && !node._callable_class);
        if (chosen.length === 1) destination = chosen[0].id;
      }
      if (!destination) continue;
      links.push({ source: ids.get(file), target: destination, relation: "links_to", confidence: "EXTRACTED", source_file: file, source_location: `L${text.slice(0, match.index).split("\n").length}` });
    }
  }
  for (const node of nodes.filter(node => node.id.startsWith('doc:.agents/skills/'))) {
    const canonicalFile = node.source_file.replace('.agents/skills/', 'agents/slider-ai-qa/skills/');
    if (content.has(canonicalFile) && content.get(node.source_file).text === content.get(canonicalFile).text) {
      node.canonical_id = node.id.replace('doc:.agents/skills/', 'doc:agents/slider-ai-qa/skills/');
    }
  }
  return { nodes, links };
}

function extractionRecipe(excludes) {
  return { graphify_version: config.version, excludes,
    adapter_sha256: hash(fs.readFileSync(path.join(ROOT, 'scripts/graphify_extract.py'))),
    integrity_sha256: hash(fs.readFileSync(path.join(ROOT, 'scripts/graphify_integrity.py'))), python_hash_seed: 0,
    inputs_sha256: hash(fs.readFileSync(path.join(ROOT, 'scripts/graphify_inputs.py'))),
    bindings_sha256: hash(fs.readFileSync(path.join(ROOT, 'scripts/graphify_bindings.py'))),
    document_recipe: 2,
    custom_executable: process.env.GRAPHIFY_EXECUTABLE ?? null };
}

function refreshRepository(name) {
  const paths = repositoryPaths(name);
  const source = fs.realpathSync(paths.source);
  const excludes = [...config.exclude_patterns, ...(config.repository_excludes[name] ?? [])];
  const recipe = extractionRecipe(excludes);
  const before = sourceSnapshot(source, recipe);
  const sourceHead = before.head;
  const files = before.files;
  fs.mkdirSync(paths.projectPath, { recursive: true });
   const buildRoot = path.join(paths.projectPath, ".build", hash(JSON.stringify(recipe)).slice(0, 16), before.fingerprint.sha256.slice(0, 16));
   const healthFile = path.join(paths.projectPath, 'extraction-health.json');
  const extractedGraph = path.join(buildRoot, config.project_graph_directory, "graph.json");
  const logFile = path.join(paths.projectPath, "build.log");
  const descriptor = fs.openSync(logFile, "w");
  let result;
  try {
    const custom = process.env.GRAPHIFY_EXECUTABLE;
    const python = path.join(ROOT, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
    const command = custom ? resolveExecutable('graphify') : python;
    const prefix = custom ? [] : [path.join(ROOT, 'scripts/graphify_extract.py')];
    result = spawnSync(command, [...prefix, "extract", source, "--code-only", "--no-cluster", "--max-workers", "2", "--out", buildRoot, ...excludes.flatMap(pattern => ["--exclude", pattern])], {
      cwd: ROOT, env: { ...process.env, PYTHONHASHSEED: "0", GRAPHIFY_EXTRACTION_HEALTH: healthFile, GRAPHIFY_OUT: config.project_graph_directory, GRAPHIFY_QUERY_LOG_DISABLE: "1", GRAPHIFY_NO_TIPS: "1", PYTHONUTF8: "1" },
      stdio: ["ignore", descriptor, descriptor], windowsHide: true,
    });
  } finally { fs.closeSync(descriptor); }
  if (result.error) throw result.error;
   if (result.status !== 0) throw new Error(`AST extraction: код ${result.status}; ${logFile}`);
   const health = process.env.GRAPHIFY_EXECUTABLE ? { extraction_status: 'NOT_CHECKED', scope: 'диагностический executable' }
     : JSON.parse(fs.readFileSync(healthFile, 'utf8'));
   if (health.parser_errors?.some(error => error.fatal !== false) || health.resolver_failures?.length) throw new Error(`EXTRACTION FAILED: ${healthFile}`);
  const graph = fs.existsSync(extractedGraph) ? JSON.parse(fs.readFileSync(extractedGraph, "utf8")) : { directed: true, multigraph: false, nodes: [], links: [] };
  // Старые локальные doc-узлы заменяются целиком; повторная сборка не дублирует их.
  graph.nodes = graph.nodes.filter(node => !node.id.startsWith("doc:"));
  graph.links = (graph.links ?? graph.edges ?? []).filter(edge => !edge.source.startsWith("doc:") && !edge.target.startsWith("doc:"));
  delete graph.edges;
   const documents = documentGraph(source, files, graph.nodes);
   graph.nodes.push(...documents.nodes);
   graph.links.push(...documents.links);
   for (const node of graph.nodes) {
     const file = node.source_file?.replaceAll('\\', '/') ?? '';
     node.context_profile = node.canonical_id ? 'mirror' : /(?:^|\/)(?:src\/packages|vendor|dist|build|node_modules)\//.test(file) ? 'bundled' :
       /(?:^|\/)(?:tests?|__tests__)\/|[._](?:test|spec)[._]/.test(file) ? 'test' : 'authored';
   }
  if (!graph.nodes.length) throw new Error("Репозиторий не содержит индексируемого кода или Markdown");
  assertSourceSnapshot({ source_sha: sourceHead, source_fingerprint: before.fingerprint }, sourceSnapshot(source, recipe));
   graph.graph = { ...graph.graph, schema_version: 1, graphify_version: config.version, extraction_recipe: recipe, extraction_health: health, freshness_status: 'CURRENT', source_root: source, source_sha: sourceHead, documents: "local-markdown-structure" };
  fs.mkdirSync(path.dirname(paths.graph), { recursive: true });
  fs.writeFileSync(path.join(path.dirname(paths.graph), ".graphify_root"), source + "\n");
  const temporary = `${paths.graph}.${process.pid}.tmp`;
  fs.writeFileSync(temporary, JSON.stringify(graph));
  fs.renameSync(temporary, paths.graph);
  validateGraph(paths.graph);
   return { name, source_root: source, source_sha: sourceHead, source_fingerprint: before.fingerprint, dirty: before.dirty, project_path: paths.projectPath, graph: paths.graph, nodes: graph.nodes.length, edges: graph.links.length, document_nodes: documents.nodes.length, excludes, graph_sha256: hash(fs.readFileSync(paths.graph)), freshness_status: 'CURRENT', extraction_status: health.extraction_status, status: health.extraction_status === 'PARTIAL' ? 'READY_WITH_GAPS' : 'READY', built_at: new Date().toISOString() };
}

export function main(args = process.argv.slice(2)) {
  const [mode, selected] = args;
  if (args.length > 2 || !["--refresh", "--check", "--ensure"].includes(mode)) throw new Error("Использование: node scripts/graphify-workspace.mjs --refresh|--check [имя-репозитория] или --ensure <имя-репозитория>");
  if (mode === "--ensure" && !selected) throw new Error("--ensure требует один репозиторий; массовое обновление не допускается");
  if (selected) repositoryPaths(selected);
  if (mode === "--ensure") {
    // Отдельные CLI-процессы сохраняют существующие locks и коды завершения.
    // Никакого цикла ретраев: изменившийся во время обновления source даёт fallback.
    const run = action => {
      const result = spawnSync(process.execPath, [fileURLToPath(import.meta.url), action, selected], {
        encoding: "utf8", windowsHide: true,
      });
      if (result.stdout) process.stdout.write(result.stdout);
      if (result.stderr) process.stderr.write(result.stderr);
      if (result.error) console.error(result.error.message);
      return !result.error && result.status === 0;
    };
    if (run("--check")) return;
    const refreshed = run("--refresh");
    if (refreshed && run("--check")) return;
    console.error(JSON.stringify({ status: "FALLBACK_REQUIRED", repository: selected,
      fallback_reason: refreshed ? "index-stale" : "refresh-failed",
      next: "Записать receipt сбоя перед scoped поиском по исходникам" }));
    process.exitCode = 1;
    return;
  }
  const names = selected ? [selected] : config.repositories;
  let failed = false;
  for (const name of names) {
    if (mode === "--check") {
      const registry = fs.existsSync(registryFile) ? JSON.parse(fs.readFileSync(registryFile, "utf8")) : { repositories: [] };
      const paths = repositoryPaths(name);
      const entry = registry.repositories.find(entry => entry.name === name && entry.project_path === paths.projectPath)
        ?? registry.repositories.find(entry => entry.name === name && !entry.project_path && paths.source === path.resolve(ROOT, config.workspace_root, name));
      try {
        validateGraph(paths.graph);
        if (entry?.source_root && entry.source_root !== fs.realpathSync(paths.source)) throw new Error("Исходный checkout receipt не совпадает");
        if (!entry || !['READY', 'READY_WITH_GAPS'].includes(entry.status) || entry.graph_sha256 !== hash(fs.readFileSync(paths.graph))) throw new Error("нет актуального receipt");
        const excludes = [...config.exclude_patterns, ...(config.repository_excludes[name] ?? [])];
        assertSourceSnapshot(entry, sourceSnapshot(paths.source, extractionRecipe(excludes)));
        console.log(`${name}: ${entry.status}; extraction=${entry.extraction_status}; nodes=${entry.nodes}; project_path=${entry.project_path}`);
      } catch (error) { failed = true; console.error(`${name}: BLOCKED — ${error.message}`); }
      continue;
    }
    try {
      const paths = repositoryPaths(name);
      withFileLock(path.join(paths.projectPath, ".refresh.lock"), () => {
        console.log(`${name}: индексация`);
        let entry;
        try { entry = refreshRepository(name); }
        catch (error) { failed = true; entry = { name, source_root: paths.source, project_path: paths.projectPath, status: "BLOCKED", reason: error.message }; }
        updateRegistryEntry(registryFile, entry);
        console.log(`${name}: ${entry.status}${entry.nodes ? `; nodes=${entry.nodes}; docs=${entry.document_nodes}` : `; ${entry.reason}`}`);
      });
    } catch (error) { failed = true; console.error(`${name}: ${error.message}`); }
  }
  if (failed) process.exitCode = 1;
}

// CLI-guard: файл запускают по разным написаниям пути (junction, другой
// регистр буквы диска, /var → /private/var на macOS). Сравниваем реальные
// пути; native-вариант на Windows нормализует регистр и разрешает junction,
// обычный realpath этого не делает.
export function isDirectInvocation(argvPath, selfUrl) {
  if (!argvPath) return false;
  const left = fs.realpathSync.native(argvPath);
  const right = fs.realpathSync.native(fileURLToPath(selfUrl));
  return process.platform === "win32" ? left.toLowerCase() === right.toLowerCase() : left === right;
}

if (process.argv[1] && isDirectInvocation(process.argv[1], import.meta.url)) {
  try { main(); } catch (error) { console.error(error.message); process.exitCode = 1; }
}
