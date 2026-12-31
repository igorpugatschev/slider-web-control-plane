import assert from "node:assert/strict";
import { test } from "node:test";
import { createHash, randomUUID } from "node:crypto";
import { mkdtempSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import childProcess from "node:child_process";
import { syncBuiltinESMExports } from "node:module";
import figmaGate from "../../.opencode/plugins/figma-context-gate.js";
import skillRouter from "../../.opencode/plugins/skill-router.js";

async function loaded(plugin, directory) {
  const hooks = new Map();
  const register = (domain) => async (name, callback) => {
    hooks.set(`${domain}.${name}`, callback);
    return { async dispose() {} };
  };
  await plugin.setup({
    location: { directory },
    tool: { hook: register("tool"), list: async () => [] },
    session: { hook: register("session") },
  });
  return hooks;
}

test("фоновый процесс prompt-router скрывает консоль Windows", async (context) => {
  const calls = [];
  context.mock.method(childProcess, "spawnSync", (command, args, options) => {
    calls.push({ command, options });
    return { status: 0, stdout: JSON.stringify({ hookSpecificOutput: { additionalContext: "подсказка" } }) };
  });
  syncBuiltinESMExports();
  context.after(() => { context.mock.restoreAll(); syncBuiltinESMExports(); });
  const router = await loaded(skillRouter, process.cwd());
  await router.get("session.prompt")({ sessionID: randomUUID(), prompt: { text: "проверка" } });
  assert.ok(calls.some(({ command }) => command === "node"));
  for (const { command, options } of calls) assert.equal(options.windowsHide, true, command);
});

test("все локальные плагины экспортируют V2 definition и регистрируют hooks", async () => {
  for (const plugin of [figmaGate, skillRouter]) {
    assert.match(plugin.id, /^slider\./);
    assert.equal(typeof plugin.server, "function");
    const hooks = await loaded(plugin, process.cwd());
    assert.ok(hooks.size > 0);
  }
});

test("V2 Figma: skill и design со screenshot обязательны, другая сессия не получает receipt", async (t) => {
  const home = mkdtempSync(path.join(tmpdir(), "figma-gate-"));
  const previous = process.env.SLIDER_CONTEXT_HOME;
  t.after(() => {
    if (previous === undefined) delete process.env.SLIDER_CONTEXT_HOME;
    else process.env.SLIDER_CONTEXT_HOME = previous;
    rmSync(home, { recursive: true, force: true });
  });
  process.env.SLIDER_CONTEXT_HOME = home;
  const hooks = await loaded(figmaGate, process.cwd());
  const prompt = hooks.get("session.prompt");
  const before = hooks.get("tool.execute.before");
  const after = hooks.get("tool.execute.after");
  for (const sessionID of ["s1", "s2"]) {
    await prompt({ sessionID, prompt: { text: "Реализуй макет https://www.figma.com/design/ABC/Editor?node-id=1-2" } });
  }
  await assert.rejects(before({ sessionID: "s1", tool: "write", input: {} }), /загрузи skill/);
  await assert.rejects(before({ sessionID: "s1", tool: "figma_get_design_context", input: {} }), /загрузи skill/);
  const file = readFileSync(".agents/skills/figma-design-to-code/SKILL.md", "utf8");
  const body = file.slice(file.indexOf("# Figma design context для QA")).trim();
  const load = (content) => after({ sessionID: "s1", tool: "skill", input: { id: "figma-design-to-code" }, status: "completed", result: { content } });
  await assert.rejects(load(body.slice(0, -20)), /нужен полный текст/);
  await assert.rejects(load(`${body}\nTool output was truncated`), /нужен полный текст/);
  assert.deepEqual(readdirSync(home), []);
  const text = `<skill_content name="figma-design-to-code">\n${body}\n</skill_content>`;
  await load([{ type: "text", text }]);
  const receipt = path.join(home, "skill-receipts", `${createHash("sha256").update("s1").digest("hex")}.json`);
  assert.equal(JSON.parse(readFileSync(receipt, "utf8")).content_sha256, createHash("sha256").update(file).digest("hex"));
  await load(text);
  await load(file);
  await after({ sessionID: "s1", tool: "figma_get_design_context", input: { excludeScreenshot: true }, status: "completed", result: { content: "context" } });
  await assert.rejects(before({ sessionID: "s1", tool: "write", input: {} }), /без screenshot/);
  await after({ sessionID: "s1", tool: "figma_get_screenshot", input: {}, status: "completed", result: { content: "image" } });
  await before({ sessionID: "s1", tool: "write", input: {} });
  await assert.rejects(before({ sessionID: "s2", tool: "write", input: {} }), /загрузи skill/);
});

test("V2 skill-router передаёт подсказку SystemPart только соответствующей сессии", async () => {
  const hooks = await loaded(skillRouter, process.cwd());
  const sessionID = randomUUID();
  await hooks.get("session.prompt")({ sessionID, prompt: { text: "mode: testing slider-qa-loop" } });
  const other = { sessionID: "s2", system: [] };
  await hooks.get("session.context")(other);
  assert.deepEqual(other.system, []);
  const own = { sessionID, system: [] };
  await hooks.get("session.context")(own);
  assert.ok(own.system.length > 0);
  assert.equal(own.system[0].type, "text");
  assert.match(own.system[0].text, /skill|навык/i);
});

test("V2 skill-router сохраняет prompt и tool-подсказки до выдачи, не меняя результат инструмента", async () => {
  const hooks = await loaded(skillRouter, process.cwd());
  const sessionID = randomUUID();
  const prompt = { sessionID, prompt: { text: "Проверь макет Figma" } };
  await hooks.get("session.prompt")(prompt);
  const event = { sessionID, tool: "read", input: { path: "tests/ui/test_editor.py" },
    status: "completed", result: { content: "pytest-playwright page.locator" } };
  const original = structuredClone(event);
  assert.equal(typeof hooks.get("tool.execute.after"), "function");
  await hooks.get("tool.execute.after")(event);
  await hooks.get("session.prompt")(prompt);
  const output = { sessionID, system: [] };
  await hooks.get("session.context")(output);
  const text = output.system.map((part) => part.text).join("\n");
  assert.match(text, /figma-design-to-code/);
  assert.match(text, /slider-ui-testing/);
  assert.deepEqual(event, original);
  const next = { sessionID, system: [] };
  await hooks.get("session.context")(next);
  assert.deepEqual(next.system, []);
});

test("V2 skill-router диагностирует сбой без вывода содержимого запроса", async (context) => {
  const warnings = [];
  context.mock.method(console, "warn", (message) => warnings.push(message));
  context.mock.method(childProcess, "spawnSync", () => ({ status: 1, stderr: "private tool content" }));
  syncBuiltinESMExports();
  context.after(() => { context.mock.restoreAll(); syncBuiltinESMExports(); });
  const hooks = await loaded(skillRouter, process.cwd());
  const sessionID = randomUUID();
  await hooks.get("session.prompt")({ sessionID, prompt: { text: "private prompt" } });
  const output = { sessionID, system: [] };
  await hooks.get("session.context")(output);
  assert.deepEqual(output.system, []);
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /ROUTER_FAILED/);
  assert.doesNotMatch(warnings[0], /private/);
});
