import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import * as knowledge from "../qa-methodology-knowledge.mjs";

const {
  REQUIRED_SOURCE_IDS,
  buildMethodologyQueries,
  evaluateCorpus,
  fingerprintCandidateSet,
  fingerprintStore,
  ingestSource,
  promoteReviewedCandidates,
  retrieveKnowledge,
  resolvePdfExtractor,
  validateCandidateCards,
  validateKnowledgeStore,
  assertPrivateWorkspace,
} = knowledge;


function source(sourceId, overrides = {}) {
  return {
    source_id: sourceId,
    title: `Источник ${sourceId}`,
    authors: ["Автор"],
    edition_or_version: "проверенное издание",
    publication_year: 2020,
    publisher: "Издатель",
    source_type: "commercial_pdf",
    local_locator_key: `${sourceId.replaceAll("-", "_")}_PDF`,
    metadata_evidence: {
      kind: "local-pdf",
      checked_at: "2026-07-30",
    },
    copyright: {
      holder: "Правообладатель",
      license_status: "local-commercial-copy",
      tracked_content_policy: "metadata-and-own-paraphrase-only",
    },
    freshness: {
      checked_at: "2026-07-30",
      status: "current",
      normative: true,
      reason: "Методика применима к современному тест-дизайну.",
    },
    ...overrides,
  };
}


function makeStore(overrides = {}) {
  const sources = REQUIRED_SOURCE_IDS.map((sourceId) => source(sourceId));
  const riskCategories = [
    "boundaries",
    "decision-rules",
    "lifecycle",
    "persistence",
    "retry-conflict",
    "canvas-geometry",
    "keyboard-accessibility",
    "api-negative-contract",
    "oracle-metamorphic",
    "defect-regression",
  ];
  return {
    sources: { schema_version: 1, sources },
    taxonomy: {
      schema_version: 1,
      risk_categories: riskCategories.map((id) => ({
        id,
        title_ru: `Категория ${id}`,
      })),
      techniques: [{
        id: "boundary-value-analysis",
        title_ru: "Анализ граничных значений",
      }],
      coverage_criteria: [{
        id: "below-on-above",
        title_ru: "Ниже, на и выше доказанной границы",
      }],
      oracle_roles: [{
        id: "methodology-guidance",
        title_ru: "Выбор техники, не product oracle",
      }],
    },
    cards: [],
    conflicts: { schema_version: 1, conflicts: [] },
    ...overrides,
  };
}


function candidate(knowledgeId, overrides = {}) {
  return {
    schema_version: 1,
    knowledge_id: knowledgeId,
    title_ru: "Проверять доказанную границу",
    statement_ru: "Для доказанного лимита проверить ниже, на границе и выше.",
    source_refs: [{
      source_id: REQUIRED_SOURCE_IDS[0],
      locator: "раздел про граничные значения",
    }],
    risk_tags: ["boundaries"],
    technique_ids: ["boundary-value-analysis"],
    coverage_criteria: ["below-on-above"],
    applicability: ["Есть подтверждённый числовой лимит."],
    rejection_conditions: ["Лимит не подтверждён."],
    limitations: ["Не доказывает корректность соседнего бизнес-правила."],
    conflict_ids: [],
    freshness: {
      status: "current",
      normative: true,
      reviewed_at: "2026-07-30",
    },
    copyright: {
      form: "own-paraphrase",
      verbatim_quote: false,
    },
    slider_example_ids: [],
    ...overrides,
  };
}


const EVALUATION_TECHNIQUES = [
  ["boundaries", "boundary-value-analysis", "below-on-above"],
  ["decision-rules", "decision-table", "each-significant-decision-rule"],
  ["lifecycle", "state-transition-testing", "each-significant-transition"],
  ["persistence", "scenario-testing", "persistence-reload-readback"],
  ["retry-conflict", "model-based-testing", "async-convergence-recovery"],
  ["canvas-geometry", "boundary-value-analysis", "geometry-boundary-overlap"],
  [
    "keyboard-accessibility",
    "interaction-reachability-testing",
    "keyboard-focus-semantics",
  ],
  [
    "api-negative-contract",
    "api-contract-testing",
    "auth-ownership-negative-side-effect",
  ],
  [
    "oracle-metamorphic",
    "metamorphic-testing",
    "metamorphic-relation-holds",
  ],
  [
    "defect-regression",
    "defect-based-regression",
    "minimal-counterexample-and-neighbors",
  ],
];


function makeRetrievalStore() {
  const store = makeStore();
  store.cards = EVALUATION_TECHNIQUES.map(
    ([riskTag, techniqueId, coverageCriterion], index) => candidate(
      `K-EVAL-${String(index + 1).padStart(2, "0")}`,
      {
        title_ru: `Методика для риска ${riskTag}`,
        statement_ru: (
          `Выбрать ${techniqueId} и проверить наблюдаемый результат ${riskTag}.`
        ),
        risk_tags: [riskTag],
        technique_ids: [techniqueId],
        coverage_criteria: [coverageCriterion],
        applicability: [`Функциональный риск ${riskTag} подтверждён.`],
      },
    ),
  );
  return store;
}


test("validateKnowledgeStore требует полный утверждённый набор source_id", () => {
  const result = validateKnowledgeStore(makeStore({
    sources: { schema_version: 1, sources: [] },
  }));

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /source registry 9\/9/);
});


test("validateKnowledgeStore запрещает normative guidance из superseded source", () => {
  const store = makeStore();
  store.sources.sources[0].freshness = {
    checked_at: "2026-07-30",
    status: "superseded",
    normative: false,
    reason: "Рекомендация заменена более актуальным источником.",
  };
  store.cards.push({
    schema_version: 1,
    knowledge_id: "K-OUTDATED",
    title_ru: "Устаревшая рекомендация",
    statement_ru: "Не должна становиться нормативной.",
    source_refs: [{
      source_id: store.sources.sources[0].source_id,
      locator: "глава 1",
    }],
    risk_tags: ["boundaries"],
    technique_ids: ["boundary-value-analysis"],
    coverage_criteria: ["below-on-above"],
    applicability: ["доказанная граница"],
    rejection_conditions: [],
    limitations: [],
    conflict_ids: [],
    freshness: {
      status: "current",
      normative: true,
      reviewed_at: "2026-07-30",
    },
    copyright: {
      form: "own-paraphrase",
      verbatim_quote: false,
    },
    slider_example_ids: [],
  });

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /outdated source cannot be normative/);
});


test("validateKnowledgeStore запрещает tracked absolute PDF path", () => {
  const store = makeStore();
  store.sources.sources[0].local_path = "/Users/example/private/book.pdf";

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /absolute PDF path/);
});


test("validateKnowledgeStore принимает open-licensed PDF с CC BY-NC-SA 4.0", () => {
  const store = makeStore();
  store.sources.sources[0] = source(REQUIRED_SOURCE_IDS[0], {
    source_type: "open_licensed_pdf",
    copyright: {
      holder: "EPAM Systems, 2015–2025",
      license_status: "CC-BY-NC-SA-4.0",
      tracked_content_policy: (
        "attribution-noncommercial-sharealike-own-paraphrase"
      ),
    },
  });

  const result = validateKnowledgeStore(store);

  assert.equal(result.ok, true, result.errors.join("\n"));
});


test("fingerprintStore не зависит от порядка ключей", () => {
  const store = makeStore();
  const reordered = JSON.parse(JSON.stringify(store));
  reordered.sources.sources = [...reordered.sources.sources].reverse();

  assert.equal(fingerprintStore(store), fingerprintStore(reordered));
});


test("ingestion output допускается только в private ignored workspace", () => {
  const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-methodology-"));
  const privateWorkspace = path.join(
    repoRoot,
    ".reports/qa-methodology/private-normalized/SRC-KULIKOV-327",
  );

  assert.equal(
    assertPrivateWorkspace(privateWorkspace, repoRoot),
    path.resolve(privateWorkspace),
  );
  assert.throws(
    () => assertPrivateWorkspace(
      path.join(repoRoot, "agents/knowledge"),
      repoRoot,
    ),
    /private ignored workspace required/,
  );
});


test("private workspace запрещает symlink ancestor за пределы .reports", () => {
  const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-private-root-"));
  const outsideRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-private-out-"));
  const methodologyRoot = path.join(repoRoot, ".reports/qa-methodology");
  fs.mkdirSync(methodologyRoot, { recursive: true });
  fs.symlinkSync(
    outsideRoot,
    path.join(methodologyRoot, "private-normalized"),
    process.platform === "win32" ? "junction" : "dir",
  );

  assert.throws(
    () => assertPrivateWorkspace(
      path.join(
        methodologyRoot,
        "private-normalized/SRC-KULIKOV-327",
      ),
      repoRoot,
    ),
    /private workspace symlink forbidden/,
  );
  fs.rmSync(repoRoot, { recursive: true, force: true });
  fs.rmSync(outsideRoot, { recursive: true, force: true });
});


test("resolvePdfExtractor выбирает явно переданный PDF.js fallback", async () => {
  const tempRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-pdfjs-"));
  const fakeModulePath = path.join(tempRoot, "pdf.mjs");
  fs.writeFileSync(
    fakeModulePath,
    "export function getDocument() { return null; }\n",
    "utf8",
  );

  const extractor = await resolvePdfExtractor({
    cliAvailable: false,
    pdfjsModulePath: fakeModulePath,
  });

  assert.equal(extractor.adapterId, "pdfjs-module");
  fs.rmSync(tempRoot, { recursive: true, force: true });
});


test("PDF_TOOLING_BLOCKED возникает только без обоих adapters", async () => {
  await assert.rejects(
    () => resolvePdfExtractor({
      cliAvailable: false,
      pdfjsModulePath: null,
    }),
    /PDF_TOOLING_BLOCKED/,
  );
});


test("ingestSource через fake extractor пишет нормализованный private envelope", async () => {
  const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-ingest-"));
  const sourcePath = path.join(repoRoot, "source.pdf");
  const workspacePath = path.join(
    repoRoot,
    ".reports/qa-methodology/private-normalized",
  );
  fs.writeFileSync(sourcePath, "fake-pdf", "utf8");

  const result = await ingestSource({
    store: makeStore(),
    sourceId: REQUIRED_SOURCE_IDS[0],
    sourcePath,
    workspacePath,
    repoRoot,
    extractor: {
      adapterId: "fake-extractor",
      async extract() {
        return {
          text: " Страница 1  \r\n\f\r\nСтраница 2\t \r\n",
          metadata: { pages: 2 },
        };
      },
    },
  });

  assert.equal(result.status, "SOURCE_NORMALIZED");
  assert.equal(result.sources, 1);
  assert.equal(result.pages, 2);
  assert.equal(
    fs.readFileSync(
      path.join(workspacePath, REQUIRED_SOURCE_IDS[0], "normalized.txt"),
      "utf8",
    ),
    " Страница 1\n\f\nСтраница 2\n",
  );
  fs.rmSync(repoRoot, { recursive: true, force: true });
});


test("candidate с duplicate semantics отклоняется", () => {
  const first = candidate("K-BOUNDARY-001");
  const duplicate = { ...first, knowledge_id: "K-BOUNDARY-002" };

  const result = validateCandidateCards(
    makeStore(),
    [first, duplicate],
  );

  assert.equal(result.ok, false);
  assert.match(result.errors.join("\n"), /duplicate semantics/);
});


test("promotion требует точный human review текущего candidate set", () => {
  const candidates = [candidate("K-BOUNDARY-001")];
  const cardsDirectory = fs.mkdtempSync(
    path.join(os.tmpdir(), "qa-methodology-cards-"),
  );

  assert.throws(
    () => promoteReviewedCandidates({
      store: makeStore(),
      candidates,
      review: null,
      cardsDirectory,
    }),
    /HUMAN_REVIEW_REQUIRED/,
  );
  assert.throws(
    () => promoteReviewedCandidates({
      store: makeStore(),
      candidates,
      review: {
        schema_version: 1,
        candidate_set_hash: fingerprintCandidateSet(candidates),
        approved_by_user: "human:agent-controller",
        approval_text: (
          `APPROVE METHODOLOGY CARDS ${fingerprintCandidateSet(candidates)}`
        ),
        reviewed_at: "2026-07-30T12:00:00.000Z",
        accepted_knowledge_ids: ["K-BOUNDARY-001"],
        rejected: [],
      },
      cardsDirectory,
    }),
    /HUMAN_REVIEW_REQUIRED/,
  );
  const staleHash = "0".repeat(64);
  assert.throws(
    () => promoteReviewedCandidates({
      store: makeStore(),
      candidates,
      review: {
        schema_version: 1,
        candidate_set_hash: staleHash,
        approved_by_user: "human:formacepht",
        approval_text: `APPROVE METHODOLOGY CARDS ${staleHash}`,
        reviewed_at: "2026-07-30T12:00:00.000Z",
        accepted_knowledge_ids: ["K-BOUNDARY-001"],
        rejected: [],
      },
      cardsDirectory,
    }),
    /CANDIDATE_SET_HASH_MISMATCH/,
  );
  fs.rmSync(cardsDirectory, { recursive: true, force: true });
});


test("promotion записывает только human-approved IDs по точному hash", () => {
  const candidates = [
    candidate("K-BOUNDARY-001"),
    candidate("K-BOUNDARY-002", {
      title_ru: "Проверять отмену без побочного эффекта",
      statement_ru: "Отмена не должна сохранять частичное состояние.",
      risk_tags: ["persistence"],
      applicability: ["Есть отменяемое сохраняющее действие."],
    }),
  ];
  const candidateSetHash = fingerprintCandidateSet(candidates);
  const cardsDirectory = fs.mkdtempSync(
    path.join(os.tmpdir(), "qa-methodology-cards-"),
  );

  const result = promoteReviewedCandidates({
    store: makeStore(),
    candidates,
    review: {
      schema_version: 1,
      candidate_set_hash: candidateSetHash,
      approved_by_user: "human:formacepht",
      approval_text: `APPROVE METHODOLOGY CARDS ${candidateSetHash}`,
      reviewed_at: "2026-07-30T12:00:00.000Z",
      accepted_knowledge_ids: ["K-BOUNDARY-001"],
      rejected: [{
        knowledge_id: "K-BOUNDARY-002",
        reason: "Дубликат более точной lifecycle-карточки.",
      }],
    },
    cardsDirectory,
  });

  assert.equal(result.status, "CANDIDATES_PROMOTED");
  assert.deepEqual(result.promotedKnowledgeIds, ["K-BOUNDARY-001"]);
  assert.deepEqual(fs.readdirSync(cardsDirectory), ["K-BOUNDARY-001.json"]);
  fs.rmSync(cardsDirectory, { recursive: true, force: true });
});


test("CLI promote публикует тот же отсортированный candidate-root", () => {
  const repoRoot = fs.mkdtempSync(path.join(os.tmpdir(), "qa-promote-cli-"));
  const knowledgeRoot = path.join(repoRoot, "knowledge");
  const candidateRoot = path.join(repoRoot, "candidates");
  const candidateCards = path.join(candidateRoot, "cards");
  const target = path.join(knowledgeRoot, "cards");
  const reviewPath = path.join(repoRoot, "human-review.json");
  const store = makeStore();
  const candidates = [candidate("K-BOUNDARY-001")];
  const candidateSetHash = fingerprintCandidateSet(candidates);

  fs.mkdirSync(candidateCards, { recursive: true });
  fs.mkdirSync(knowledgeRoot, { recursive: true });
  fs.writeFileSync(
    path.join(knowledgeRoot, "sources.json"),
    `${JSON.stringify(store.sources, null, 2)}\n`,
  );
  fs.writeFileSync(
    path.join(knowledgeRoot, "taxonomy.json"),
    `${JSON.stringify(store.taxonomy, null, 2)}\n`,
  );
  fs.writeFileSync(
    path.join(knowledgeRoot, "conflicts.json"),
    `${JSON.stringify(store.conflicts, null, 2)}\n`,
  );
  fs.writeFileSync(
    path.join(candidateCards, "K-BOUNDARY-001.json"),
    `${JSON.stringify(candidates[0], null, 2)}\n`,
  );
  fs.writeFileSync(
    reviewPath,
    `${JSON.stringify({
      schema_version: 1,
      candidate_set_hash: candidateSetHash,
      approved_by_user: "human:formacepht",
      approval_text: `APPROVE METHODOLOGY CARDS ${candidateSetHash}`,
      reviewed_at: "2026-07-30T12:00:00.000Z",
      accepted_knowledge_ids: ["K-BOUNDARY-001"],
      rejected: [],
    }, null, 2)}\n`,
  );

  const result = spawnSync(
    process.execPath,
    [
      path.resolve("scripts/qa-methodology-knowledge.mjs"),
      "promote",
      "--root",
      knowledgeRoot,
      "--candidate-root",
      candidateRoot,
      "--review-manifest",
      reviewPath,
      "--target",
      target,
    ],
    { encoding: "utf8" },
  );

  assert.equal(result.status, 0, result.stdout || result.stderr);
  assert.deepEqual(fs.readdirSync(target), ["K-BOUNDARY-001.json"]);
  fs.rmSync(repoRoot, { recursive: true, force: true });
});


test("retrieveKnowledge возвращает 5-8 полностью классифицированных IDs", () => {
  const riskFingerprint = {
    surface: ["editor", "canvas"],
    risk_tags: ["canvas-geometry", "boundaries"],
    states: ["selected", "saved", "reloaded"],
    events: ["change-width", "save", "reload"],
    oracle_gaps: ["layout-overlap", "persistence"],
    constraints: ["width=0", "line", "arrow", "curve"],
  };

  assert.ok(buildMethodologyQueries(riskFingerprint).length >= 2);
  assert.ok(buildMethodologyQueries(riskFingerprint).length <= 4);
  const result = retrieveKnowledge(makeRetrievalStore(), riskFingerprint);
  const classified = [
    ...result.selected_knowledge_ids,
    ...result.rejected_knowledge_ids,
  ].map((item) => item.id);

  assert.ok(result.candidate_knowledge_ids.length >= 5);
  assert.ok(result.candidate_knowledge_ids.length <= 8);
  assert.deepEqual(
    new Set(classified),
    new Set(result.candidate_knowledge_ids),
  );
});


test("outdated guidance никогда не выбирается retrieval", () => {
  const store = makeRetrievalStore();
  store.cards.push(candidate("K-OUTDATED", {
    risk_tags: ["boundaries"],
    technique_ids: ["boundary-value-analysis"],
    coverage_criteria: ["below-on-above"],
    freshness: {
      status: "superseded",
      normative: false,
      reviewed_at: "2026-07-30",
    },
  }));

  const result = retrieveKnowledge(store, {
    risk_tags: ["boundaries"],
    states: [],
    events: [],
    oracle_gaps: [],
    constraints: [],
  });

  assert.equal(
    result.selected_knowledge_ids.some((item) => item.id === "K-OUTDATED"),
    false,
  );
  assert.equal(
    result.rejected_knowledge_ids.find(
      (item) => item.id === "K-OUTDATED",
    )?.reason,
    "outdated_non_normative",
  );
});


test("metamorphic card отклоняется, пока relation не доказана", () => {
  const result = retrieveKnowledge(makeRetrievalStore(), {
    surface: ["editor", "canvas"],
    risk_tags: ["oracle-metamorphic"],
    states: ["initial", "transformed"],
    events: ["scale"],
    oracle_gaps: ["no-simple-expected-value"],
    constraints: ["relation-unproven"],
  });

  assert.equal(
    result.selected_knowledge_ids.some((item) => item.id === "K-EVAL-09"),
    false,
  );
  assert.equal(
    result.rejected_knowledge_ids.find(
      (item) => item.id === "K-EVAL-09",
    )?.reason,
    "unproven_metamorphic_relation",
  );
});


test("evaluation находит ожидаемую технику минимум в 8 из 10 cases", () => {
  const corpus = {
    schema_version: 1,
    cases: EVALUATION_TECHNIQUES.map(
      ([riskTag, techniqueId, coverageCriterion], index) => ({
        evaluation_id: `EVAL-${String(index + 1).padStart(2, "0")}`,
        risk_fingerprint: {
          surface: ["slider-ai"],
          risk_tags: [riskTag],
          states: [],
          events: [],
          oracle_gaps: [],
          constraints: riskTag === "oracle-metamorphic"
            ? ["relation-proven"]
            : [],
        },
        expected_technique_ids: [techniqueId],
        required_knowledge_ids: [
          `K-EVAL-${String(index + 1).padStart(2, "0")}`,
        ],
        minimum_coverage_criteria: [coverageCriterion],
      }),
    ),
  };

  const result = evaluateCorpus(makeRetrievalStore(), corpus);

  assert.equal(result.cases_total, 10);
  assert.ok(result.expected_technique_hits >= 8);
  assert.equal(result.required_knowledge_hits, 10);
  assert.equal(result.minimum_coverage_hits, 10);
});
