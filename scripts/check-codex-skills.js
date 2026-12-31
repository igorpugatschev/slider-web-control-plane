#!/usr/bin/env node

const fs = require("fs");
const path = require("path");
const {
  ConfigError,
  inspectDiscovery,
} = require("./sync-codex-skill-discovery.js");

const repoRoot = process.cwd();
const canonicalRoot = path.join(repoRoot, "agents/slider-ai-qa/skills");
const discoveryRoot = path.join(repoRoot, ".agents/skills");
const manifestPath = path.join(repoRoot, "configs/skills-manifest.json");

function loadNeutralManifest() {
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  if (!Array.isArray(manifest.skills)) {
    fail(`${manifestPath}: нет массива skills`);
    return new Map();
  }
  const entries = new Map();
  for (const entry of manifest.skills) {
    if (!entry || typeof entry.name !== "string") {
      fail(`${manifestPath}: запись навыка без name`);
      continue;
    }
    entries.set(entry.name, entry);
  }
  return entries;
}

const neutralManifest = loadNeutralManifest();
const TOOL_VOCABULARY = new Set([
  "python-venv",
  "node",
  "git",
  "playwright",
  "chrome",
  "docker",
  "tesseract",
]);
// Риск неявного вызова остаётся проверкой безопасности: клиент, который умеет
// объявлять политику, обязан её объявить. Остальные навыки клиентский манифест
// не требуют — он необязательный артефакт клиента.
const explicitInvocationSkills = new Set(
  [...neutralManifest.entries()]
    .filter(([, entry]) => entry.explicit_invocation_required === true)
    .map(([name]) => name),
);

function fail(message) {
  console.error(`FAIL: ${message}`);
  process.exitCode = 1;
}

function readUtf8(filePath) {
  return fs.readFileSync(filePath, "utf8");
}

function listSkillDirs(root) {
  return fs
    .readdirSync(root, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() || entry.isSymbolicLink())
    .map((entry) => entry.name)
    .filter((name) => fs.existsSync(path.join(root, name, "SKILL.md")))
    .sort();
}

function parseFrontmatter(skillPath) {
  const raw = readUtf8(skillPath).replace(/\r\n?/g, "\n");
  const match = raw.match(/^---\n([\s\S]*?)\n---\n/);
  if (!match) {
    return null;
  }
  const data = {};
  const errors = [];
  const lines = match[1].split("\n");
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const field = line.match(/^([A-Za-z0-9_-]+):(?:[ \t]*(.*))?$/);
    if (!field) {
      // Indented lines belong to a nested mapping or block scalar; any other
      // top-level line makes the frontmatter invalid YAML.
      if (line.trim() !== "" && !/^[ \t]/.test(line)) {
        errors.push(`frontmatter line is not a mapping entry: ${line}`);
      }
      continue;
    }
    const key = field[1];
    let value = (field[2] ?? "").trim();
    if (value === "") {
      data[key] = "";
      continue;
    }
    if (value.startsWith("|") || value.startsWith(">")) {
      const collected = [];
      while (i + 1 < lines.length && /^[ \t]+/.test(lines[i + 1])) {
        collected.push(lines[i + 1].trim());
        i += 1;
      }
      data[key] = collected.join(" ").trim();
      continue;
    }
    if (value.startsWith('"') || value.startsWith("'")) {
      const quote = value[0];
      if (value.length < 2 || !value.endsWith(quote)) {
        errors.push(`${key}: незакрытая кавычка в значении`);
      }
      data[key] = value.replace(/^["']|["']$/g, "").trim();
      continue;
    }
    if (value.startsWith("[") || value.startsWith("{")) {
      data[key] = value;
      continue;
    }
    // Plain scalar with ": " is parsed as a nested mapping by YAML; PyYAML и
    // specs-compliant клиенты падают на таком frontmatter.
    if (/:\s/.test(value) || value.endsWith(":")) {
      errors.push(
        `${key}: plain scalar содержит ": " — значение нужно взять в кавычки`,
      );
    }
    data[key] = value;
  }
  return { data, errors };
}

const SKILL_NAME_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const MAX_DESCRIPTION_CHARS = 1024;
// 540 вместо официальных 500: директива владельца 2026-11-05 — блок
// «Архитектура продукта» (монолит Редактора) живёт в slider-test-design/SKILL.md.
const MAX_SKILL_LINES = 540;
const ACTIVATION_TRIGGER_PATTERN =
  /(используй|используется|активир|применяй|use when|trigger)/i;

function countLines(text) {
  return text.replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n").length;
}

function hasOpenAiYaml(skillName) {
  return fs.existsSync(
    path.join(canonicalRoot, skillName, "agents/openai.yaml"),
  );
}

function readOpenAiYaml(skillName) {
  const filePath = path.join(canonicalRoot, skillName, "agents/openai.yaml");
  return fs.existsSync(filePath) ? readUtf8(filePath) : "";
}

if (!fs.existsSync(canonicalRoot)) {
  fail(`missing canonical skills root: ${canonicalRoot}`);
}

if (!fs.existsSync(discoveryRoot)) {
  fail(`missing discovery skills root: ${discoveryRoot}`);
}

try {
  const discovery = inspectDiscovery({ repoRoot });
  for (const drift of discovery.drift) {
    fail(`discovery mirror drift: ${drift}`);
  }
} catch (error) {
  if (error instanceof ConfigError) {
    fail(`discovery mirror config: ${error.message}`);
  } else {
    throw error;
  }
}

const canonicalSkills = listSkillDirs(canonicalRoot);
const discoverySkills = listSkillDirs(discoveryRoot);

if (canonicalSkills.length === 0) {
  fail("no canonical skills found");
}

for (const skillName of canonicalSkills) {
  const skillPath = path.join(canonicalRoot, skillName, "SKILL.md");
  const raw = readUtf8(skillPath);
  const parsed = parseFrontmatter(skillPath);

  if (!parsed) {
    fail(`${skillName}: SKILL.md missing YAML frontmatter`);
    continue;
  }

  for (const error of parsed.errors) {
    fail(`${skillName}: ${error}`);
  }

  const frontmatter = parsed.data;

  if (!SKILL_NAME_PATTERN.test(skillName) || skillName.length > 64) {
    fail(`${skillName}: имя должно состоять из строчных латинских букв, цифр и дефисов, без ведущего/замыкающего дефиса и '--'`);
  }

  if (frontmatter.name !== skillName) {
    fail(`${skillName}: frontmatter name must match directory name`);
  }

  if (!frontmatter.description) {
    fail(`${skillName}: description is required`);
  }

  if (frontmatter.description
      && frontmatter.description.length > MAX_DESCRIPTION_CHARS) {
    fail(`${skillName}: description must be <= ${MAX_DESCRIPTION_CHARS} chars (spec)`);
  }

  if (frontmatter.description
      && !ACTIVATION_TRIGGER_PATTERN.test(frontmatter.description)) {
    fail(`${skillName}: description должен содержать условие активации (например, 'Используй этот навык, когда ...')`);
  }

  if (countLines(raw) > MAX_SKILL_LINES) {
    fail(`${skillName}: SKILL.md must be <= ${MAX_SKILL_LINES} lines; вынеси детали в references/`);
  }

  const discoverySkill = path.join(discoveryRoot, skillName);
  const discoverySkillFile = path.join(discoverySkill, "SKILL.md");
  if (!fs.existsSync(discoverySkillFile)) {
    fail(`${skillName}: missing .agents/skills discovery mirror`);
  }

  const registryEntry = neutralManifest.get(skillName);
  if (!registryEntry) {
    fail(`${skillName}: нет записи в configs/skills-manifest.json`);
  } else {
    if (!Array.isArray(registryEntry.requires_mcp)) {
      fail(`${skillName}: requires_mcp должен быть массивом`);
    }
    const tools = registryEntry.requires_tools ?? [];
    if (!Array.isArray(tools)) {
      fail(`${skillName}: requires_tools должен быть массивом`);
    } else {
      for (const tool of tools) {
        if (!TOOL_VOCABULARY.has(tool)) {
          fail(`${skillName}: неизвестный переносимый инструмент ${tool}`);
        }
      }
    }
  }

  if (hasOpenAiYaml(skillName)) {
    const metadata = readOpenAiYaml(skillName);
    if (explicitInvocationSkills.has(skillName)
        && !metadata.includes("allow_implicit_invocation: false")) {
      fail(`${skillName}: навык требует явного вызова, клиентский манифест это не объявляет`);
    }
    const required = neutralManifest.get(skillName)?.requires_mcp ?? [];
    for (const mcp of required) {
      if (!metadata.includes(`"${mcp}"`)) {
        fail(`${skillName}: клиентский манифест не объявляет зависимость от MCP ${mcp}`);
      }
    }
  } else if (explicitInvocationSkills.has(skillName)) {
    fail(`${skillName}: навык требует явного вызова, но клиентский манифест отсутствует`);
  }
}

for (const skillName of neutralManifest.keys()) {
  if (!canonicalSkills.includes(skillName)) {
    fail(`${skillName}: запись реестра не имеет каталога навыка`);
  }
}

for (const skillName of discoverySkills) {
  if (!canonicalSkills.includes(skillName)) {
    fail(`${skillName}: discovery skill has no canonical source`);
  }
}

function checkInvocationDoc() {
  const directionsPath = path.join(repoRoot, "configs/codex-skill-router.directions.json");
  const docPath = path.join(repoRoot, "docs/slider-ai/skill-invocation.md");
  let directions;
  try {
    directions = JSON.parse(readUtf8(directionsPath));
  } catch (error) {
    fail(`${directionsPath}: не удалось прочитать конфиг роутера: ${error.message}`);
    return;
  }
  const routed = new Set();
  for (const item of directions.always || []) {
    if (item && item.skill) routed.add(item.skill);
  }
  for (const direction of directions.directions || []) {
    for (const item of direction.skills || []) {
      if (item && item.skill) routed.add(item.skill);
    }
  }
  const explicit = [...explicitInvocationSkills].sort();
  const unrouted = explicit.filter((name) => !routed.has(name));
  let doc;
  try {
    doc = readUtf8(docPath);
  } catch (error) {
    fail(`${docPath}: не удалось прочитать документ: ${error.message}`);
    return;
  }
  const section = doc.split("## Навыки вне роутера")[1]?.split("## Локальные сигналы")[0] || "";
  const tableRows = section.split("\n").filter((line) => /^\|\s*`?\$?[A-Za-z0-9_-]+`?\s*\|/.test(line)).join("\n");
  if (!doc.includes(`${explicit.length} навыков требуют явного`)) {
    fail(`${docPath}: не совпадает число навыков с явным вызовом (${explicit.length})`);
  }
  if (!doc.includes(`Остальные ${unrouted.length} в роутер не входят`)) {
    fail(`${docPath}: не совпадает число навыков вне роутера (${unrouted.length})`);
  }
  for (const name of unrouted) {
    if (!tableRows.includes(name)) {
      fail(`${docPath}: навык вне роутера ${name} отсутствует в таблице`);
    }
  }
  for (const name of explicit.filter((skill) => routed.has(skill))) {
    if (tableRows.includes(name)) {
      fail(`${docPath}: маршрутизируемый навык ${name} не должен быть в таблице вне роутера`);
    }
  }
  if (doc.includes("Пять навыков в роутер не входят")) {
    fail(`${docPath}: устаревшее утверждение о пяти навыках вне роутера`);
  }
}

checkInvocationDoc();

if (process.exitCode) {
  process.exit();
}

console.log(`OK: ${canonicalSkills.length} Codex skills validated`);
