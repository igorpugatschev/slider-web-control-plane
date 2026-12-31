#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const cards = fs.readdirSync(path.join(ROOT, "knowledge/qa-methodology/cards"))
  .filter((name) => name.endsWith(".json"))
  .map((name) => JSON.parse(fs.readFileSync(path.join(ROOT, "knowledge/qa-methodology/cards", name), "utf8")));
const corpus = JSON.parse(fs.readFileSync(path.join(ROOT, "knowledge/qa-methodology/evaluation-corpus.json"), "utf8"));

let passed = 0;
for (const item of corpus.cases) {
  const riskTags = new Set(item.risk_fingerprint.risk_tags);
  const ranked = cards
    .map((card) => ({ card, score: card.risk_tags.filter((tag) => riskTags.has(tag)).length }))
    .filter((entry) => entry.score > 0)
    .sort((a, b) => b.score - a.score || a.card.knowledge_id.localeCompare(b.card.knowledge_id))
    .slice(0, 8)
    .map((entry) => entry.card);
  const techniqueIds = new Set(ranked.flatMap((card) => card.technique_ids));
  if (item.expected_technique_ids.some((id) => techniqueIds.has(id))) passed += 1;
}
const minimum = Math.ceil(corpus.cases.length * 0.8);
if (passed < minimum) {
  console.error(`RETRIEVAL FAIL: ${passed}/${corpus.cases.length}, minimum=${minimum}`);
  process.exit(1);
}
console.log(`RETRIEVAL PASS: ${passed}/${corpus.cases.length}`);
