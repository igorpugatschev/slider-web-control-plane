#!/usr/bin/env node
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const DEST = path.join(ROOT, "knowledge", "qa-methodology");
const args = process.argv.slice(2);
const check = args.includes("--check");
const sourceArg = args.indexOf("--source-dir");
if (sourceArg < 0 || !args[sourceArg + 1]) {
  throw new Error("Укажите --source-dir с каталогом authoritative qa-methodology");
}
const sourceDir = path.resolve(args[sourceArg + 1]);
const redactionArg = args.indexOf("--redaction-map");
const redactions = redactionArg >= 0
  ? JSON.parse(fs.readFileSync(path.resolve(args[redactionArg + 1]), "utf8"))
  : {};

const sha256 = (value) => crypto.createHash("sha256").update(value).digest("hex");
const deepSort = (value) => {
  if (Array.isArray(value)) return value.map(deepSort);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, deepSort(value[key])]));
  }
  return value;
};
const encode = (value) => `${JSON.stringify(deepSort(value), null, 2)}\n`;

const sanitizeText = (value) => Object.entries(redactions).reduce(
  (result, [needle, replacement]) => result.split(needle).join(replacement), value,
);
const sanitize = (value) => {
  if (Array.isArray(value)) return value.map(sanitize);
  if (!value || typeof value !== "object") {
    return typeof value === "string" ? sanitizeText(value) : value;
  }
  const result = {};
  for (const [key, child] of Object.entries(value)) {
    if (key !== "example_ids" && key.endsWith("_example_ids")) {
      result.example_ids = [];
      continue;
    }
    result[key] = sanitize(child);
  }
  return result;
};

if (!fs.existsSync(sourceDir)) {
  throw new Error(`Источник методологии не найден: ${sourceDir}`);
}

const sourceFiles = [
  "taxonomy.json",
  "conflicts.json",
  "evaluation-corpus.json",
  "sources.json",
  ...fs.readdirSync(path.join(sourceDir, "cards"))
    .filter((name) => name.endsWith(".json"))
    .sort()
    .map((name) => `cards/${name}`),
];

const generated = new Map();
const sourceManifest = [];
for (const relative of sourceFiles) {
  const sourcePath = path.join(sourceDir, relative);
  const sourceBytes = fs.readFileSync(sourcePath);
  const data = JSON.parse(sourceBytes);
  const portable = sanitize(data);
  const bytes = encode(portable);
  generated.set(relative, bytes);
  sourceManifest.push({
    source_relative_path: relative,
    source_sha256: sha256(sourceBytes),
    portable_path: `knowledge/qa-methodology/${relative}`,
    portable_sha256: sha256(bytes),
  });
}
const manifest = {
  schema_version: 1,
  sync_direction: "codexcli-to-portable-only",
  source_repository_role: "authoritative-local-methodology",
  source_root_argument: "--source",
  excluded: ["project examples", "project reference contracts", "project runtime rules"],
  files: sourceManifest,
};
generated.set("source-manifest.json", encode(manifest));

if (check) {
  const mismatches = [];
  for (const [relative, expected] of generated) {
    const target = path.join(DEST, relative);
    const actual = fs.existsSync(target) ? fs.readFileSync(target, "utf8") : null;
    if (actual !== expected) mismatches.push(relative);
  }
  if (mismatches.length) {
    console.error(`SYNC DRIFT: ${mismatches.join(", ")}`);
    process.exit(1);
  }
  console.log(`SYNC CHECK PASS: ${sourceManifest.length} source files`);
  process.exit(0);
}

fs.mkdirSync(path.join(DEST, "cards"), { recursive: true });
for (const [relative, bytes] of generated) {
  const target = path.join(DEST, relative);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.writeFileSync(target, bytes);
}
console.log(`EXPORTED: ${sourceManifest.length} source files from configured source directory`);
