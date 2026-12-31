import assert from "node:assert/strict";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  fingerprintKnowledgeStore,
  loadKnowledgeStore,
  validateKnowledgeStore,
} from "../powerpoint-reference-knowledge.mjs";


const REPO_ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../..",
);
const KNOWLEDGE_ROOT = path.join(
  REPO_ROOT,
  "agents/slider-ai-qa/knowledge/powerpoint-reference",
);


function clone(value) {
  return JSON.parse(JSON.stringify(value));
}


test("tracked PowerPoint reference store проходит полный контракт", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, true, result.errors.join("\n"));
  assert.ok(result.counts.sources >= 17);
  assert.equal(result.counts.cards, 14);
  assert.ok(result.counts.evaluation_methods >= 6);
  assert.ok(result.counts.evaluation_tasks >= 8);
  assert.match(fingerprintKnowledgeStore(store), /^[a-f0-9]{64}$/);
});


test("дублирующиеся IDs и неизвестные source references отклоняются", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  store.sources.sources.push(clone(store.sources.sources[0]));
  store.cards[0].claims[0].source_ids = ["SRC-UNKNOWN"];

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /duplicate source_id/);
  assert.match(result.errors.join("\n"), /unknown source_id SRC-UNKNOWN/);
});


test("analog implementation не может стать нормативным PowerPoint oracle", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  const analog = store.sources.sources.find(
    (source) => source.source_role === "analog-implementation",
  );
  assert.ok(analog);
  store.cards[0].claims[0] = {
    claim_id: "CLAIM-ANALOG-AS-NORM",
    text_ru: "Поведение объявлено нормативным только по аналоговой реализации.",
    source_ids: [analog.source_id],
    normative: true,
  };

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /analog source cannot be normative/);
});


test("PptxGenJS не допускается как независимый oracle export chain", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  const source = store.sources.sources.find(
    (item) => item.source_id === "SRC-PPTXGENJS",
  );
  source.independent_oracle = true;

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(
    result.errors.join("\n"),
    /PptxGenJS cannot be independent oracle/,
  );
});


test("Slider mapping допускает только UNKNOWN или CANDIDATE", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  store.cards[0].slider_mapping.status = "PASS";

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /invalid Slider mapping status PASS/);
});


test("обязательная comparison category не может исчезнуть", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  store.cards = store.cards.filter(
    (card) => card.category !== "template-identity-instantiate",
  );

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(
    result.errors.join("\n"),
    /missing required comparison category template-identity-instantiate/,
  );
});


test("evaluation corpus не выносит product verdict", () => {
  const store = loadKnowledgeStore(KNOWLEDGE_ROOT);
  store.evaluationCorpus.tasks[0].expected_output.product_verdict = "PASS";

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /evaluation product verdict forbidden/);
});
