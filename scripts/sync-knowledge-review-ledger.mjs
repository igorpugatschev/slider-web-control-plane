#!/usr/bin/env node

import fs from "node:fs";
import path from "node:path";
import {createHash} from "node:crypto";
import {fileURLToPath} from "node:url";
import {validateTaskState} from "./validate-slider-qa-task-state.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function hash(value) {
  return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

export function mergeKnowledgeReview(ledger, state) {
  validateTaskState(state);
  if (state.schema_version < 5 || !["VERDICT_READY", "DELIVERY_READY"].includes(state.phase)) {
    throw new Error("KNOWLEDGE LEDGER: требуется terminal task state schema_version=5");
  }
  if (!state.knowledge_review || state.knowledge_review.status === "NOT_REVIEWED") return ledger;
  const cycleHash = hash({task: state.task.task_id, basis: state.task.basis_id, review: state.knowledge_review});
  if (ledger.processed_cycle_hashes.includes(cycleHash)) return ledger;

  const next = structuredClone(ledger);
  next.processed_cycle_hashes.push(cycleHash);
  next.completed_cycles_since_review += 1;
  for (const observation of state.knowledge_review.observations) {
    if (!["CANDIDATE", "DEFERRED"].includes(state.knowledge_review.status)) continue;
    const current = next.recurrences.find((item) => item.recurrence_key === observation.recurrence_key);
    if (current) {
      current.occurrence_count += 1;
      current.last_cycle_hash = cycleHash;
      current.status = state.knowledge_review.status;
    } else {
      next.recurrences.push({
        recurrence_key: observation.recurrence_key,
        classification: observation.classification,
        disposition: observation.disposition,
        occurrence_count: 1,
        status: state.knowledge_review.status,
        last_cycle_hash: cycleHash,
      });
    }
  }
  next.recurrences.sort((a, b) => a.recurrence_key.localeCompare(b.recurrence_key));
  next.review_due = next.completed_cycles_since_review >= 5
    || next.recurrences.some((item) => item.occurrence_count >= 2 && item.status === "CANDIDATE");
  return next;
}

export function ledgerFingerprint(ledger) {
  return `sha256:${hash(ledger)}`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const statePath = process.argv[2];
  if (!statePath) throw new Error("usage: sync-knowledge-review-ledger.mjs <task-state.json>");
  const ledgerPath = path.join(root, "configs", "knowledge-review-ledger.json");
  const ledger = JSON.parse(fs.readFileSync(ledgerPath, "utf8"));
  const state = JSON.parse(fs.readFileSync(path.resolve(statePath), "utf8"));
  const next = mergeKnowledgeReview(ledger, state);
  fs.writeFileSync(ledgerPath, `${JSON.stringify(next, null, 2)}\n`);
  process.stdout.write(`${ledgerFingerprint(next)}\n`);
}
