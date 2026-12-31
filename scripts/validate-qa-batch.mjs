#!/usr/bin/env node
import fs from "node:fs";
import { validateBatch, validatePromotion, validateLocalPromotion } from "./lib/qa-batch.mjs";
import { validateTaskState } from "./validate-slider-qa-task-state.mjs";

try {
  const [file, option, localFile, ...extra] = process.argv.slice(2);
  const local = option === "--local";
  if (!file || extra.length || (local ? !localFile : localFile !== undefined)) throw new Error("Использование: node scripts/validate-qa-batch.mjs <batch.json> [promotion.json | --local local-request.json]");
  const batch = JSON.parse(fs.readFileSync(file, "utf8"));
  const basis = validateBatch(batch);
  if (local) {
    validateLocalPromotion(batch, JSON.parse(fs.readFileSync(localFile, "utf8")));
  } else if (option) {
    const request = JSON.parse(fs.readFileSync(option, "utf8"));
    const states = batch.tasks.map(task => JSON.parse(fs.readFileSync(task.state_path, "utf8")));
    states.forEach(validateTaskState);
    validatePromotion(batch, states, request.accepted_ids, request.current_stage, request.checked_composition);
  }
  console.log(JSON.stringify({status: "PASS", batch_basis: basis, gate: local ? "local-readiness" : option ? "promotion" : "composition"}));
} catch (error) {
  console.error(error.message); process.exitCode = 1;
}
