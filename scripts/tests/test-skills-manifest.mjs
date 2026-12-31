import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const root = new URL("../../", import.meta.url);
const manifestPath = new URL("configs/skills-manifest.json", root);
const canonicalRoot = new URL("agents/slider-ai-qa/skills/", root);
const canonicalRootPath = fileURLToPath(canonicalRoot);
const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));

test("/verify передаёт запрос навыку только по явной команде", () => {
  const config = JSON.parse(fs.readFileSync(new URL("opencode.json", root), "utf8"));
  const command = config.commands.verify;
  assert.match(command.template, /\$verify\b/);
  assert.match(command.template, /\$ARGUMENTS\b/);
  assert.equal(command.subagent, false);
  const router = JSON.parse(fs.readFileSync(new URL("configs/codex-skill-router.directions.json", root), "utf8"));
  const suggestions = [...router.always, ...router.directions.flatMap(direction => direction.skills)];
  assert.ok(!suggestions.some(item => item.skill === "verify"));
});

test("архивные браузерные входы не возвращаются в discovery и consumers", () => {
  const retired = ["chrome-devtools-mcp-runner", "qa-devtools-console-js"];
  for (const name of retired) {
    assert.ok(!manifest.skills.some((entry) => entry.name === name));
    assert.ok(!fs.existsSync(new URL(`.agents/skills/${name}/SKILL.md`, root)));
  }
  for (const relative of [
    "AGENTS.md", "configs/codex-skill-router.directions.json",
    "agents/slider-ai-qa/roles/ui-tester.md", "agents/slider-ai-qa/roles/tester.md",
    "agents/slider-ai-qa/prompts/qa-release-sdet.md",
    "agents/slider-ai-qa/skills/browser-runtime-evidence/SKILL.md",
  ]) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    for (const name of retired) assert.ok(!content.includes(name), `${relative}: активный архивный вход`);
  }
});

test("обычная QA-задача не получает полный refresh unrelated сервисов", () => {
  for (const relative of [
    "agents/slider-ai-qa/skills/context-engineering/SKILL.md",
  ]) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    assert.ok(!/полный safe refresh шести|синхронизировать все шесть|Blocker одного repo запрещает/.test(content), relative);
    assert.match(content, /затронутых|affected|только явно назначенные maintenance repositories/);
    assert.match(content, /неизменн|unchanged/);
  }
});

test("функциональный дефект с HTTP 200 не объявляется особенностью реализации", () => {
  for (const relative of [
    "agents/slider-ai-qa/AGENTS.md", "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
    "agents/slider-ai-qa/skills/slider-test-design/SKILL.md",
  ]) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    assert.ok(!/Баг — только ошибочный статус-код|Истина — текущая реализация|Баг оформляется только при/.test(content), relative);
    assert.match(content, /HTTP 200/);
    assert.match(content, /ORACLE_GAP\/BLOCKED/);
  }
});

test("реестр навыков совпадает с каталогом canonical skills", () => {
  const listed = manifest.skills.map((entry) => entry.name).sort();
  const actual = fs
    .readdirSync(canonicalRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .filter((name) => fs.existsSync(path.join(canonicalRootPath, name, "SKILL.md")))
    .sort();
  assert.deepEqual(listed, actual);
});

test("навыки с обязательным явным вызовом остаются помеченными", () => {
  const explicit = manifest.skills
    .filter((entry) => entry.explicit_invocation_required === true)
    .map((entry) => entry.name)
    .sort();
  assert.deepEqual(explicit, [
    "document-artifacts",
    "editor-assets-sdet",
    "native-desktop",
    "qa-adversarial-audit",
    "qa-agent-memory",
    "qa-bug-hunt",
    "qa-flaky-test-hunter",
    "qa-frontend-scan",
    "qa-impact-analysis",
    "qa-test-coverage-analyzer",
    "sdet-reverse-engineering-docs",
    "skill-review-loop",
    "slider-api-testing",
    "slider-qa-design-flow",
    "verify",
  ]);
});

test("внешние MCP-зависимости объявлены как строки", () => {
  for (const entry of manifest.skills) {
    assert.ok(Array.isArray(entry.requires_mcp), `${entry.name}: requires_mcp`);
    for (const mcp of entry.requires_mcp) {
      assert.equal(typeof mcp, "string");
    }
  }
  const context = manifest.skills.find((entry) => entry.name === "context-engineering");
  assert.deepEqual(context.requires_mcp, ["graphify"]);
  const figma = manifest.skills.find((entry) => entry.name === "figma-design-to-code");
  assert.deepEqual(figma.requires_mcp, [], "Figma QA REST не требует официального MCP");
});

test("qa-knowledge объявлен у навыков выбора знаний", () => {
  for (const name of ["slider-qa-loop", "slider-test-design", "qa-impact-analysis"]) {
    const entry = manifest.skills.find((skill) => skill.name === name);
    assert.ok(entry, `нет навыка ${name}`);
    assert.ok(entry.requires_mcp.includes("qa-knowledge"), `${name}: qa-knowledge не объявлен`);
  }
});

test("переносимые инструменты ограничены словарём", () => {
  const vocabulary = new Set(["python-venv", "node", "git", "playwright", "chrome", "docker", "tesseract"]);
  for (const entry of manifest.skills) {
    const tools = entry.requires_tools ?? [];
    assert.ok(Array.isArray(tools), `${entry.name}: requires_tools`);
    for (const tool of tools) {
      assert.ok(vocabulary.has(tool), `${entry.name}: неизвестный инструмент ${tool}`);
    }
  }
  const browser = manifest.skills.find((entry) => entry.name === "browser-runtime-evidence");
  assert.deepEqual(browser.requires_tools, ["python-venv", "playwright"]);
  assert.deepEqual(browser.requires_mcp, []);
  const documents = manifest.skills.find((entry) => entry.name === "document-artifacts");
  assert.deepEqual(documents.requires_tools, ["python-venv", "tesseract"]);
  assert.deepEqual(documents.requires_mcp, []);
});

test("навык браузерного evidence не требует MCP", () => {
  for (const relativePath of [
    "agents/slider-ai-qa/skills/browser-runtime-evidence/SKILL.md",
    "agents/slider-ai-qa/skills/karpathy-guidelines/SKILL.md",
  ]) {
    const file = new URL(relativePath, root);
    assert.ok(fs.existsSync(file), `${relativePath} не найден`);
  }
  const browser = fs.readFileSync(
    new URL("agents/slider-ai-qa/skills/browser-runtime-evidence/SKILL.md", root),
    "utf8",
  );
  assert.ok(browser.includes("ui_mcp_runner.py"), "нет ссылки на портативный runner");
  assert.ok(browser.includes("headless"), "нет headless-фолбэка");
});

test("тест-дизайн требует позитив/негатив, крайние значения и pairwise", () => {
  const required = [
    ["негативн", "нет обязательных негативных проверок"],
    ["эквивалентности", "нет классов эквивалентности"],
    ["граничн", "нет граничных значений"],
    ["сверхбольш", "нет сверхбольших значений"],
    ["сверхмал", "нет сверхмалых значений"],
    ["попарн", "нет сокращения попарным тестированием"],
  ];
  for (const relative of [
    "agents/slider-ai-qa/AGENTS.md",
    "agents/slider-ai-qa/skills/slider-test-design/SKILL.md",
    "agents/slider-ai-qa/skills/slider-qa-design-flow/SKILL.md",
  ]) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    for (const [needle, message] of required) {
      assert.ok(content.includes(needle), `${relative}: ${message}`);
    }
  }
});

test("основной вид тестирования монолита — E2E на Playwright, REST — исключение", () => {
  const requiredByFile = {
    "agents/slider-ai-qa/AGENTS.md": ["E2E", "Playwright", "REST-тестирование", "параллельными", "runtime_workers"],
    "agents/slider-ai-qa/skills/slider-test-design/SKILL.md": ["E2E", "Playwright", "REST", "параллельно", "runtime_workers"],
    "agents/slider-ai-qa/skills/slider-test-design/references/test-pyramid-layer-contract.md": ["E2E", "Playwright", "REST"],
    "agents/slider-ai-qa/skills/slider-ui-testing/SKILL.md": ["E2E", "Playwright", "REST", "параллельно"],
    "agents/slider-ai-qa/skills/slider-api-testing/SKILL.md": ["E2E", "REST", "layer_reason"],
  };
  for (const [relative, markers] of Object.entries(requiredByFile)) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    for (const marker of markers) {
      assert.ok(content.includes(marker), `${relative}: не зафиксировано правило слоя (${marker})`);
    }
  }
});

test("Редактор анализируется как один монолитный репозиторий из двух половин", () => {
  for (const relative of [
    "agents/slider-ai-qa/AGENTS.md",
    "agents/slider-ai-qa/references/white-box-testing-practice.md",
    "agents/slider-ai-qa/skills/slider-test-design/SKILL.md",
    "agents/slider-ai-qa/skills/slider-test-design/references/test-pyramid-layer-contract.md",
    "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
  ]) {
    const content = fs.readFileSync(new URL(relative, root), "utf8");
    for (const marker of ["slider-web-editor", "flask-slider-webeditor", "INCOMPLETE_SOURCE_MODEL"]) {
      assert.ok(content.includes(marker), `${relative}: не зафиксировано правило пары (${marker})`);
    }
  }
});
