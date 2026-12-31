import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { clientLockInMarkers, validatePromptRegistry } from "../validate-prompt-flow-registry.mjs";

const load = () => JSON.parse(fs.readFileSync("configs/prompt-flow-registry.json", "utf8"));

test("все Slider QA prompts зарегистрированы и активные entrypoints нейтральны", () => {
  assert.deepEqual(validatePromptRegistry(load()), []);
});

test("mutation: неизвестный prompt блокирует registry", () => {
  const registry = load();
  registry.prompts = registry.prompts.filter((entry) => entry.id !== "slider-qa-branch-deploy-testing");
  assert.ok(validatePromptRegistry(registry).some((error) => error.includes("незарегистрированный prompt")));
});

test("mutation: active client lock-in блокирует registry", () => {
  const registry = load();
  registry.prompts.find((entry) => entry.id === "slider-qa-branch-deploy-testing").client_neutral = false;
  assert.ok(validatePromptRegistry(registry).some((error) => error.includes("client-neutral")));
});

test("client-neutral scanner ловит обязательного Codex operator", () => {
  assert.ok(clientLockInMarkers("Ты — Codex CLI operator").length > 0);
  assert.deepEqual(clientLockInMarkers("Ты — основной QA-агент"), []);
});

test("mutation: недостижимый auxiliary prompt блокирует registry", () => {
  const registry = load();
  registry.prompts.find((entry) => entry.id === "full-test-scenario-run").next_prompt = null;
  assert.ok(validatePromptRegistry(registry).some((error) => error.includes("auxiliary prompt недостижим")));
});

test("mutation: самостоятельный запуск обходит единый вход", () => {
 const r=load(); r.prompts[0].invocation="explicit"; assert.ok(validatePromptRegistry(r).some(e=>e.includes("обход единственной")));
});
test("вспомогательные маршруты не требуют запуска отключённого источника", () => {
  for (const name of ["load-performance-run", "load-performance-failure-triage", "test-run-failure-triage", "full-test-scenario-run", "release-task-analysis", "qa-release-sdet"]) {
    const text = fs.readFileSync(`agents/slider-ai-qa/prompts/${name}.md`, "utf8");
    assert.match(text, /graphify-first/i, name);
  }
});
