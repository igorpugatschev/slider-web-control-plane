#!/usr/bin/env node

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const CANONICAL_RELATIVE_ROOT = "agents/slider-ai-qa/skills";
const DISCOVERY_RELATIVE_ROOT = ".agents/skills";
const DISCOVERY_README = "README.md";
const TEMP_PREFIX = ".sync-codex-skill-";

class ConfigError extends Error {}

function isInside(parent, candidate) {
  const relative = path.relative(parent, candidate);
  return relative !== "" && !relative.startsWith(`..${path.sep}`)
    && relative !== ".." && !path.isAbsolute(relative);
}

function resolveRoots(repoRoot = process.cwd()) {
  let resolvedRepoRoot;
  try {
    resolvedRepoRoot = fs.realpathSync(path.resolve(repoRoot));
  } catch {
    throw new ConfigError("repository root отсутствует");
  }
  const canonicalRoot = path.resolve(
    resolvedRepoRoot,
    CANONICAL_RELATIVE_ROOT,
  );
  const discoveryRoot = path.resolve(
    resolvedRepoRoot,
    DISCOVERY_RELATIVE_ROOT,
  );
  if (
    !isInside(resolvedRepoRoot, canonicalRoot)
    || !isInside(resolvedRepoRoot, discoveryRoot)
  ) {
    throw new ConfigError("skill roots выходят за пределы repository root");
  }
  return { repoRoot: resolvedRepoRoot, canonicalRoot, discoveryRoot };
}

function requireRealDirectory(directoryPath, label) {
  let stat;
  try {
    stat = fs.lstatSync(directoryPath);
  } catch {
    throw new ConfigError(`${label} отсутствует`);
  }
  if (stat.isSymbolicLink() || !stat.isDirectory()) {
    throw new ConfigError(`${label} должен быть real directory`);
  }
}

function sha256(filePath) {
  return crypto.createHash("sha256").update(fs.readFileSync(filePath)).digest(
    "hex",
  );
}

function treeManifest(root, { canonical = false } = {}) {
  requireRealDirectory(root, canonical ? "canonical skill" : "discovery skill");
  const manifest = [];

  function visit(current, relativeRoot) {
    const entries = fs.readdirSync(current, { withFileTypes: true }).sort(
      (left, right) => {
        if (left.name === right.name) {
          return 0;
        }
        return left.name < right.name ? -1 : 1;
      },
    );
    for (const entry of entries) {
      const absolutePath = path.join(current, entry.name);
      const relativePath = path.posix.join(
        relativeRoot,
        entry.name,
      );
      const stat = fs.lstatSync(absolutePath);
      if (stat.isSymbolicLink()) {
        if (canonical) {
          throw new ConfigError(
            `canonical symlink запрещён: ${relativePath}`,
          );
        }
        throw new ConfigError(
          `discovery symlink запрещён: ${relativePath}`,
        );
      }
      if (stat.isDirectory()) {
        manifest.push({ path: relativePath, type: "directory" });
        visit(absolutePath, relativePath);
      } else if (stat.isFile()) {
        manifest.push({
          path: relativePath,
          type: "file",
          sha256: sha256(absolutePath),
        });
      } else {
        throw new ConfigError(
          `неподдерживаемый тип файла: ${relativePath}`,
        );
      }
    }
  }

  visit(root, "");
  return manifest;
}

function listCanonicalSkills(canonicalRoot) {
  requireRealDirectory(canonicalRoot, "canonical skills root");
  const skills = [];
  for (const entry of fs.readdirSync(canonicalRoot, { withFileTypes: true })) {
    const skillPath = path.join(canonicalRoot, entry.name);
    const stat = fs.lstatSync(skillPath);
    if (stat.isSymbolicLink()) {
      throw new ConfigError(`canonical symlink запрещён: ${entry.name}`);
    }
    if (!stat.isDirectory()) {
      throw new ConfigError(
        `canonical skills root содержит не-directory: ${entry.name}`,
      );
    }
    if (!fs.existsSync(path.join(skillPath, "SKILL.md"))) {
      throw new ConfigError(`${entry.name}: отсутствует SKILL.md`);
    }
    skills.push(entry.name);
  }
  return skills.sort();
}

function listDiscoveryEntries(discoveryRoot) {
  requireRealDirectory(discoveryRoot, "discovery skills root");
  return fs
    .readdirSync(discoveryRoot)
    .filter((name) => name !== DISCOVERY_README)
    .sort();
}

function manifestsEqual(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

function compareSkillDirectory(canonicalPath, discoveryPath) {
  const canonicalManifest = treeManifest(canonicalPath, { canonical: true });
  let discoveryStat;
  try {
    discoveryStat = fs.lstatSync(discoveryPath);
  } catch {
    return {
      ok: false,
      reason: "discovery entry отсутствует",
      canonicalManifest,
      discoveryManifest: [],
    };
  }
  if (discoveryStat.isSymbolicLink() || !discoveryStat.isDirectory()) {
    return {
      ok: false,
      reason: "discovery entry должен быть real directory",
      canonicalManifest,
      discoveryManifest: [],
    };
  }
  let discoveryManifest;
  try {
    discoveryManifest = treeManifest(discoveryPath);
  } catch (error) {
    return {
      ok: false,
      reason: error.message,
      canonicalManifest,
      discoveryManifest: [],
    };
  }
  return {
    ok: manifestsEqual(canonicalManifest, discoveryManifest),
    reason: manifestsEqual(canonicalManifest, discoveryManifest)
      ? ""
      : "manifest или SHA-256 отличается",
    canonicalManifest,
    discoveryManifest,
  };
}

function inspectDiscovery({ repoRoot = process.cwd() } = {}) {
  const { canonicalRoot, discoveryRoot } = resolveRoots(repoRoot);
  const canonicalSkills = listCanonicalSkills(canonicalRoot);
  requireRealDirectory(discoveryRoot, "discovery skills root");
  const drift = [];
  const readmePath = path.join(discoveryRoot, DISCOVERY_README);
  let readmeStat;
  try {
    readmeStat = fs.lstatSync(readmePath);
  } catch {
    readmeStat = null;
  }
  if (!readmeStat || readmeStat.isSymbolicLink() || !readmeStat.isFile()) {
    drift.push(`${DISCOVERY_README}: должен быть сохранён как real file`);
  }

  const discoveryEntries = listDiscoveryEntries(discoveryRoot);
  for (const skillName of canonicalSkills) {
    const comparison = compareSkillDirectory(
      path.join(canonicalRoot, skillName),
      path.join(discoveryRoot, skillName),
    );
    if (!comparison.ok) {
      drift.push(`${skillName}: ${comparison.reason}`);
    }
  }
  for (const entryName of discoveryEntries) {
    if (!canonicalSkills.includes(entryName)) {
      drift.push(`${entryName}: stale discovery entry`);
    }
  }
  const canonicalFileCount = canonicalSkills.reduce((total, skillName) => {
    const manifest = treeManifest(
      path.join(canonicalRoot, skillName),
      { canonical: true },
    );
    return total + manifest.filter(({ type }) => type === "file").length;
  }, 0);

  return {
    ok: drift.length === 0,
    drift,
    canonicalSkills,
    discoveryEntries,
    canonicalFileCount,
  };
}

function assertDirectChild(parent, candidate) {
  if (
    path.dirname(candidate) !== parent
    || !isInside(parent, candidate)
  ) {
    throw new ConfigError("операция разрешена только для direct child");
  }
}

function removeTreeSafe(target, allowedParent) {
  assertDirectChild(allowedParent, target);
  if (!fs.existsSync(target) && !fs.lstatSync(allowedParent).isSymbolicLink()) {
    return;
  }
  let stat;
  try {
    stat = fs.lstatSync(target);
  } catch {
    return;
  }
  if (stat.isSymbolicLink() || stat.isFile()) {
    fs.unlinkSync(target);
    return;
  }
  if (!stat.isDirectory()) {
    throw new ConfigError(`неподдерживаемый discovery entry: ${target}`);
  }
  for (const entryName of fs.readdirSync(target)) {
    removeTreeContents(path.join(target, entryName), target);
  }
  fs.rmdirSync(target);
}

function removeTreeContents(target, allowedParent) {
  if (path.dirname(target) !== allowedParent || !isInside(allowedParent, target)) {
    throw new ConfigError("удаление вышло за пределы managed discovery tree");
  }
  const stat = fs.lstatSync(target);
  if (stat.isSymbolicLink() || stat.isFile()) {
    fs.unlinkSync(target);
    return;
  }
  if (!stat.isDirectory()) {
    throw new ConfigError(`неподдерживаемый discovery entry: ${target}`);
  }
  for (const entryName of fs.readdirSync(target)) {
    removeTreeContents(path.join(target, entryName), target);
  }
  fs.rmdirSync(target);
}

function copyCanonicalTree(source, target) {
  const sourceStat = fs.lstatSync(source);
  if (sourceStat.isSymbolicLink()) {
    throw new ConfigError(`canonical symlink запрещён: ${source}`);
  }
  if (sourceStat.isDirectory()) {
    fs.mkdirSync(target, { mode: sourceStat.mode & 0o777 });
    for (const entryName of fs.readdirSync(source).sort()) {
      copyCanonicalTree(
        path.join(source, entryName),
        path.join(target, entryName),
      );
    }
    return;
  }
  if (!sourceStat.isFile()) {
    throw new ConfigError(`неподдерживаемый canonical entry: ${source}`);
  }
  fs.copyFileSync(source, target);
  fs.chmodSync(target, sourceStat.mode & 0o777);
}

function cleanupTemporaryEntries(discoveryRoot) {
  if (!fs.existsSync(discoveryRoot)) {
    return;
  }
  for (const entryName of fs.readdirSync(discoveryRoot)) {
    if (entryName.startsWith(TEMP_PREFIX)) {
      removeTreeSafe(path.join(discoveryRoot, entryName), discoveryRoot);
    }
  }
}

function replaceTarget(discoveryRoot, target, prepared) {
  assertDirectChild(discoveryRoot, target);
  assertDirectChild(discoveryRoot, prepared);
  const backup = path.join(
    discoveryRoot,
    `${TEMP_PREFIX}backup-${path.basename(target)}-${process.pid}`,
  );
  let hadTarget = false;
  try {
    fs.lstatSync(target);
    hadTarget = true;
  } catch {
    hadTarget = false;
  }
  if (hadTarget) {
    fs.renameSync(target, backup);
  }
  try {
    fs.renameSync(prepared, target);
  } catch (error) {
    if (hadTarget && !fs.existsSync(target)) {
      fs.renameSync(backup, target);
    }
    throw error;
  }
  if (hadTarget) {
    removeTreeSafe(backup, discoveryRoot);
  }
}

function writeDiscovery({ repoRoot = process.cwd() } = {}) {
  const current = inspectDiscovery({ repoRoot });
  if (current.ok) return current;
  const { canonicalRoot, discoveryRoot } = resolveRoots(repoRoot);
  const canonicalSkills = listCanonicalSkills(canonicalRoot);
  requireRealDirectory(discoveryRoot, "discovery skills root");
  const readmePath = path.join(discoveryRoot, DISCOVERY_README);
  const readmeStat = fs.lstatSync(readmePath);
  if (readmeStat.isSymbolicLink() || !readmeStat.isFile()) {
    throw new ConfigError(`${DISCOVERY_README} должен быть real file`);
  }

  for (const skillName of canonicalSkills) {
    treeManifest(path.join(canonicalRoot, skillName), { canonical: true });
  }

  cleanupTemporaryEntries(discoveryRoot);
  try {
    for (const skillName of canonicalSkills) {
      if (compareSkillDirectory(
        path.join(canonicalRoot, skillName),
        path.join(discoveryRoot, skillName),
      ).ok) continue;
      const prepared = path.join(
        discoveryRoot,
        `${TEMP_PREFIX}${skillName}-${process.pid}`,
      );
      copyCanonicalTree(path.join(canonicalRoot, skillName), prepared);
      replaceTarget(
        discoveryRoot,
        path.join(discoveryRoot, skillName),
        prepared,
      );
    }
    for (const entryName of listDiscoveryEntries(discoveryRoot)) {
      if (!canonicalSkills.includes(entryName)) {
        removeTreeSafe(path.join(discoveryRoot, entryName), discoveryRoot);
      }
    }
  } finally {
    cleanupTemporaryEntries(discoveryRoot);
  }
  return inspectDiscovery({ repoRoot });
}

function main(argv = process.argv.slice(2)) {
  const mode = argv.length === 0 ? "--check" : argv[0];
  if (argv.length > 1 || !["--check", "--write"].includes(mode)) {
    console.error(
      "USAGE: node scripts/sync-codex-skill-discovery.js [--check|--write]",
    );
    return 2;
  }
  try {
    const result = mode === "--write"
      ? writeDiscovery()
      : inspectDiscovery();
    if (!result.ok) {
      for (const drift of result.drift) {
        console.error(`DRIFT: ${drift}`);
      }
      return 1;
    }
    const action = mode === "--write" ? "WRITE" : "CHECK";
    console.log(
      `SKILL DISCOVERY ${action}: PASS skills=${result.canonicalSkills.length} files=${result.canonicalFileCount}`,
    );
    return 0;
  } catch (error) {
    const prefix = error instanceof ConfigError ? "CONFIG ERROR" : "ERROR";
    console.error(`${prefix}: ${error.message}`);
    return 2;
  }
}

module.exports = {
  ConfigError,
  compareSkillDirectory,
  inspectDiscovery,
  main,
  resolveRoots,
  treeManifest,
  writeDiscovery,
};

if (require.main === module) {
  process.exitCode = main();
}
