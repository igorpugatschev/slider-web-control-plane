import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { validatePromptStateContracts } from "../validate-prompt-state-contracts.mjs";

const read = (path) => JSON.parse(fs.readFileSync(path, "utf8"));

test("каждый рабочий prompt имеет отдельный проверяемый state contract", () => {
  assert.deepEqual(validatePromptStateContracts(), []);
});

test("mutation: неизвестный специализированный contract блокирует gate", () => {
  const registry = read("configs/prompt-flow-registry.json");
  const catalog = read("configs/prompt-state-contracts.json");
  registry.prompts.find((entry) => entry.id === "slider-qa-verified-audit").state_contract = "missing-v1";
  assert.ok(validatePromptStateContracts(registry, catalog).some((error) => error.includes("неизвестный state_contract")));
});

test("mutation: contract без обязательного payload блокирует gate", () => {
  const registry = read("configs/prompt-flow-registry.json");
  const catalog = read("configs/prompt-state-contracts.json");
  catalog.contracts.find((entry) => entry.id === "performance-run-v1").required_payload_fields = [];
  assert.ok(validatePromptStateContracts(registry, catalog).some((error) => error.includes("пустой required_payload_fields")));
});
