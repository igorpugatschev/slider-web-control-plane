import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { FigmaContextGate, __test } from "../../.opencode/plugins/figma-context-gate.js";

const FIGMA_URL = "https://www.figma.com/design/ABC123/Editor?node-id=10-20";

test("корпоративный Figma идёт через slider-context без отдельного MCP", () => {
  const root = path.resolve(import.meta.dirname, "../..");
  const config = JSON.parse(readFileSync(path.join(root, "opencode.json"), "utf8"));
  assert.equal(Object.hasOwn(config.mcp, "figma"), false);
  assert.equal(config.mcp["slider-context"].enabled, true);
});

function message(text) {
  return { parts: [{ type: "text", text }] };
}

test("распознаёт только Figma-задачу с actionable intent", () => {
  assert.deepEqual(__test.figmaUrls(`Сверстай ${FIGMA_URL}`), [FIGMA_URL]);
  assert.equal(__test.requiresFigmaContext(`Реализуй макет Figma ${FIGMA_URL}`).required, true);
  assert.equal(__test.requiresFigmaContext(`Ссылка для справки: ${FIGMA_URL}`).required, false);
  assert.equal(__test.requiresFigmaContext(`Проверь макет Figma ${FIGMA_URL}`).mode, "qa");
  assert.equal(__test.requiresFigmaContext(`Проверь реализацию по макету Figma ${FIGMA_URL}`).mode, "qa");
  assert.equal(__test.requiresFigmaContext(`Реализуй макет Figma ${FIGMA_URL}`).mode, "implementation");
});

test("корпоративный REST receipt требует screenshot и успешный Figma API channel", () => {
  const ok = { output: JSON.stringify({ channel: "figma-rest-api", typed_gap: null }) };
  assert.equal(__test.corporateRestSucceeded(ok, { image: true }), true);
  assert.equal(__test.corporateRestSucceeded(ok, { image: false }), false);
  assert.equal(
    __test.corporateRestSucceeded(
      { output: JSON.stringify({ channel: "figma-rest-api", typed_gap: "ACCESS" }) },
      { image: true },
    ),
    false,
  );
});

test("блокирует get_design_context до загрузки skill", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Реализуй макет Figma ${FIGMA_URL}`));

  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "figma_get_design_context", sessionID: "s1" }),
    /figma-design-to-code/,
  );

  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { name: "figma-design-to-code" } },
    { output: "skill loaded" },
  );
  await hooks["tool.execute.before"]({ tool: "figma_get_design_context", sessionID: "s1" });
});

test("не разрешает запись до design context со screenshot", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Проверь и реализуй дизайн ${FIGMA_URL}`));
  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { id: "figma-design-to-code" } },
    { output: "loaded" },
  );
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "edit", sessionID: "s1" }),
    /get_design_context/,
  );

  await hooks["tool.execute.after"](
    {
      tool: "figma_get_design_context",
      sessionID: "s1",
      args: { fileKey: "ABC123", nodeId: "10:20", excludeScreenshot: true },
    },
    { output: "design context" },
  );
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "edit", sessionID: "s1" }),
    /get_screenshot/,
  );
  await hooks["tool.execute.after"](
    { tool: "figma_get_screenshot", sessionID: "s1", args: { fileKey: "ABC123", nodeId: "10:20" } },
    { output: "screenshot" },
  );
  await hooks["tool.execute.before"]({ tool: "edit", sessionID: "s1" });
});

test("QA-сверка принимает корпоративный REST context со screenshot", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Проверь макет Figma ${FIGMA_URL}`));
  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { name: "figma-design-to-code" } },
    { output: "loaded" },
  );
  await hooks["tool.execute.after"](
    { tool: "slider_figma_get_node", sessionID: "s1", args: { url: FIGMA_URL, image: true } },
    { output: JSON.stringify({ status: "complete", channel: "figma-rest-api", typed_gap: null }) },
  );
  await hooks["tool.execute.before"]({ tool: "write", sessionID: "s1" });
});

test("Code Mode: только прямой ответ с PNG для своей сессии и узла открывает запись QA", async () => {
  const hooks = await FigmaContextGate({});
  const sessionID = "s1";
  await hooks["chat.message"]({ sessionID }, message(`Проверь макет Figma ${FIGMA_URL}`));
  await hooks["tool.execute.after"]({ sessionID, tool: "skill", args: { id: "figma-design-to-code" } },
    { output: "loaded" });
  const args = { session_id: sessionID, url: FIGMA_URL, image: true };
  const result = { url: FIGMA_URL, status: "RESOLVED", channel: "figma-rest-api", typed_gap: null,
    artifacts: ["/reports/frame-node.png"], context_receipt: { status: "SUCCESS", gap: null,
      source_id: "figma:ABC123:10:20", revision_id: 42, provenance: { channel: "figma-rest-api" } } };
  const invoke = (changes, data, extra = "") => hooks["tool.execute.after"]({
    sessionID, tool: "execute", args: {
      code: `return await tools["slider-context"].slider_figma_get_node(${JSON.stringify({ ...args, ...changes })})${extra}`,
    },
  }, { output: [{ type: "text", text: JSON.stringify({ ...result, ...data }) }] });
  const write = () => hooks["tool.execute.before"]({ sessionID, tool: "patch" });
  for (const attempt of [[{ session_id: "s2" }], [{ image: false }], [{}, { artifacts: [] }],
    [{}, { typed_gap: "FAILED" }], [{}, { context_receipt: { ...result.context_receipt, source_id: "figma:ABC123:1:2" } }],
    [{}, {}, ".then(() => fake)"]]) {
    await invoke(...attempt);
    await assert.rejects(write, /slider_figma_get_node/);
  }
  await invoke({}, {});
  await write();
});

test("REST context не заменяет официальный design context для реализации", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Реализуй макет Figma ${FIGMA_URL}`));
  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { name: "figma-design-to-code" } },
    { output: "loaded" },
  );
  await hooks["tool.execute.after"](
    { tool: "slider_figma_get_node", sessionID: "s1", args: { url: FIGMA_URL, image: true } },
    { output: JSON.stringify({ status: "complete", channel: "figma-rest-api", typed_gap: null }) },
  );
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "write", sessionID: "s1" }),
    /официальный get_design_context/,
  );
});

test("обычная задача и другой session не получают Figma-блокировку", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Ссылка для справки: ${FIGMA_URL}`));
  await hooks["tool.execute.before"]({ tool: "write", sessionID: "s1" });
  await hooks["tool.execute.before"]({ tool: "edit", sessionID: "s2" });
});

test("context bundle включает gate, если принёс Figma URL и actionable intent", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["tool.execute.after"](
    { tool: "slider_context_fetch_task", sessionID: "s1", args: { task_url: "28746" } },
    { output: `FIGMA_DESIGN: ${FIGMA_URL}` },
  );
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "write", sessionID: "s1" }),
    /figma-design-to-code/,
  );
});

test("truncated design context не создаёт разрешение на запись", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Реализуй Figma макет ${FIGMA_URL}`));
  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { name: "figma-design-to-code" } },
    { output: "loaded" },
  );
  await hooks["tool.execute.after"](
    { tool: "figma_get_design_context", sessionID: "s1", args: {} },
    { output: "Tool output was truncated at 50 KB" },
  );
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "write", sessionID: "s1" }),
    /get_design_context/,
  );
});

test("ссылка только из Bitrix /file и PNG не снимают требование навыка", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["chat.message"]({ sessionID: "card" }, message("Проверь карточку 1"));
  await hooks["tool.execute.after"](
    { tool: "slider_bitrix_get_task", sessionID: "card" },
    { output: JSON.stringify({ links: [FIGMA_URL.replace("/design/", "/file/")] }) },
  );
  await hooks["tool.execute.after"](
    { tool: "slider_figma_get_file", sessionID: "card", args: { image: true } },
    { output: JSON.stringify({ channel: "figma-rest-api", typed_gap: null }) },
  );
  const output = { system: [] };
  await hooks["experimental.chat.system.transform"]({ sessionID: "card" }, output);
  assert.match(output.system.join("\n"), /figma-design-to-code/);
  await assert.rejects(
    hooks["tool.execute.before"]({ tool: "write", sessionID: "card" }),
    /figma-design-to-code/,
  );
});

test("штатный collector передаёт required_skills без URL в промте", async () => {
  const hooks = await FigmaContextGate({});
  await hooks["tool.execute.after"](
    { tool: "shell", sessionID: "collector" },
    { output: JSON.stringify({ required_skills: ["figma-design-to-code"] }) },
  );
  const output = { system: [] };
  await hooks["experimental.chat.system.transform"]({ sessionID: "collector" }, output);
  assert.match(output.system.join("\n"), /figma-design-to-code/);
});

test("system hint не раскрывает данные и исчезает после receipt", async () => {
  const records = [];
  const hooks = await FigmaContextGate({ client: { app: { log: async ({ body }) => records.push(body) } } });
  await hooks["chat.message"]({ sessionID: "s1" }, message(`Реализуй Figma макет ${FIGMA_URL}`));
  const before = { system: [] };
  await hooks["experimental.chat.system.transform"]({ sessionID: "s1" }, before);
  assert.match(before.system.join("\n"), /Figma context gate активен/);

  await hooks["tool.execute.after"](
    { tool: "skill", sessionID: "s1", args: { name: "figma-design-to-code" } },
    { output: "loaded" },
  );
  await hooks["tool.execute.after"](
    { tool: "figma_get_design_context", sessionID: "s1", args: { excludeScreenshot: false } },
    { output: "design context with screenshot" },
  );
  const after = { system: [] };
  await hooks["experimental.chat.system.transform"]({ sessionID: "s1" }, after);
  assert.deepEqual(after.system, []);
  assert.deepEqual(records.map(({ message }) => message), [
    "Figma skill receipt recorded",
    "Figma design context receipt recorded",
  ]);
});
