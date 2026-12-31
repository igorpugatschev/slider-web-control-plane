#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (relative) => JSON.parse(fs.readFileSync(path.join(ROOT, relative), "utf8"));

export function validatePromptStateContracts(
  registry = read("configs/prompt-flow-registry.json"),
  catalog = read("configs/prompt-state-contracts.json"),
) {
  const errors = [];
  if (catalog.schema_version !== 1) errors.push("неподдерживаемая schema_version каталога");
  if (!fs.existsSync(path.join(ROOT, catalog.envelope_schema || ""))) errors.push("не найдена envelope schema");
  const byId = new Map();
  for (const contract of catalog.contracts || []) {
    if (byId.has(contract.id)) errors.push(`дублирующийся contract: ${contract.id}`);
    byId.set(contract.id, contract);
    if (!Array.isArray(contract.required_payload_fields) || !contract.required_payload_fields.length) {
      errors.push(`${contract.id}: пустой required_payload_fields`);
    }
    if (contract.schema && !fs.existsSync(path.join(ROOT, contract.schema))) errors.push(`${contract.id}: schema не найдена ${contract.schema}`);
  }
  for (const prompt of registry.prompts.filter((entry) => entry.status !== "deprecated" && entry.status !== "compatibility")) {
    if (!byId.has(prompt.state_contract)) errors.push(`${prompt.id}: неизвестный state_contract ${prompt.state_contract}`);
  }
  return errors;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const errors = validatePromptStateContracts();
  if (errors.length) {
    console.error(`PROMPT STATE CONTRACTS BLOCKED:\n- ${errors.join("\n- ")}`);
    process.exit(1);
  }
  console.log("PROMPT STATE CONTRACTS: PASS");
}
