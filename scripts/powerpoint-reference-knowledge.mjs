#!/usr/bin/env node

import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";


export const REQUIRED_CARD_CATEGORIES = Object.freeze([
  "template-identity-instantiate",
  "master-layout-slide-inheritance",
  "placeholder-lifecycle",
  "theme-color-font-resolution",
  "text-textbox-autofit",
  "shape-geometry-style-adjustments",
  "line-arrow-connector",
  "image-crop-fit-fill-replace",
  "group-nested-transforms-z-order",
  "table",
  "chart",
  "media-audio-video",
  "animation-transition-actions",
  "pptx-round-trip-editability",
]);

const REQUIRED_SOURCE_CLASSES = new Set([
  "microsoft-support",
  "microsoft-api",
  "open-standard",
  "microsoft-open-specification",
  "official-sdk",
  "open-source-implementation",
  "research-evaluation",
]);
const ALLOWED_SOURCE_ROLES = new Set([
  "normative-behavior",
  "normative-api",
  "normative-standard",
  "official-implementation",
  "analog-implementation",
  "secondary-implementation",
  "research-evaluation",
]);
const NORMATIVE_SOURCE_ROLES = new Set([
  "normative-behavior",
  "normative-api",
  "normative-standard",
]);
const ALLOWED_SLIDER_STATUSES = new Set(["UNKNOWN", "CANDIDATE"]);
const ORACLE_CHANNELS = [
  "visible",
  "model",
  "persistence",
  "pptx_readback",
  "runtime",
];


function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}


function nonEmptyString(value) {
  return typeof value === "string" && value.trim().length > 0;
}


function canonicalize(value) {
  if (Array.isArray(value)) {
    return value.map(canonicalize);
  }
  if (!isObject(value)) return value;
  const result = {};
  for (const key of Object.keys(value).sort()) {
    result[key] = canonicalize(value[key]);
  }
  return result;
}


function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}


function collectCardFiles(cardsRoot) {
  if (!fs.existsSync(cardsRoot)) return [];
  return fs.readdirSync(cardsRoot)
    .filter((name) => name.endsWith(".json"))
    .sort()
    .map((name) => readJson(path.join(cardsRoot, name)));
}


export function loadKnowledgeStore(rootPath) {
  const root = path.resolve(rootPath);
  return {
    sources: readJson(path.join(root, "sources.json")),
    ontology: readJson(path.join(root, "ontology.json")),
    evaluationMethods: readJson(path.join(root, "evaluation-methods.json")),
    evaluationCorpus: readJson(path.join(root, "evaluation-corpus.json")),
    cards: collectCardFiles(path.join(root, "cards")),
  };
}


export function fingerprintKnowledgeStore(store) {
  return crypto.createHash("sha256")
    .update(JSON.stringify(canonicalize(store)))
    .digest("hex");
}


function duplicateIds(items, key, label, errors) {
  const seen = new Set();
  for (const item of items) {
    const id = item?.[key];
    if (!nonEmptyString(id)) {
      errors.push(`${label} without ${key}`);
      continue;
    }
    if (seen.has(id)) errors.push(`duplicate ${key} ${id}`);
    seen.add(id);
  }
}


function validateSourceRefs(value, location, sourceById, errors) {
  if (!Array.isArray(value) || value.length === 0) {
    errors.push(`${location}: source_ids required`);
    return;
  }
  for (const sourceId of value) {
    if (!sourceById.has(sourceId)) {
      errors.push(`${location}: unknown source_id ${sourceId}`);
    }
  }
}


function validateSourcedRows(rows, location, sourceById, errors) {
  if (!Array.isArray(rows) || rows.length === 0) {
    errors.push(`${location}: sourced rows required`);
    return;
  }
  rows.forEach((row, index) => {
    if (!isObject(row) || !nonEmptyString(row.text_ru ?? row.description_ru)) {
      errors.push(`${location}[${index}]: Russian fact text required`);
    }
    validateSourceRefs(
      row?.source_ids,
      `${location}[${index}]`,
      sourceById,
      errors,
    );
  });
}


export function validateKnowledgeStore(store) {
  const errors = [];
  const sources = store?.sources?.sources ?? [];
  const cards = store?.cards ?? [];
  const methods = store?.evaluationMethods?.methods ?? [];
  const tasks = store?.evaluationCorpus?.tasks ?? [];

  duplicateIds(sources, "source_id", "source", errors);
  duplicateIds(cards, "reference_id", "card", errors);
  duplicateIds(methods, "method_id", "evaluation method", errors);
  duplicateIds(tasks, "evaluation_id", "evaluation task", errors);

  const sourceById = new Map(
    sources
      .filter((source) => nonEmptyString(source?.source_id))
      .map((source) => [source.source_id, source]),
  );
  const sourceClasses = new Set();

  for (const source of sources) {
    sourceClasses.add(source.source_class);
    if (!REQUIRED_SOURCE_CLASSES.has(source.source_class)) {
      errors.push(`${source.source_id}: invalid source_class`);
    }
    if (!ALLOWED_SOURCE_ROLES.has(source.source_role)) {
      errors.push(`${source.source_id}: invalid source_role`);
    }
    for (const field of ["title", "url", "license", "checked_at"]) {
      if (!nonEmptyString(source[field])) {
        errors.push(`${source.source_id}: ${field} required`);
      }
    }
    if (!isObject(source.provenance)) {
      errors.push(`${source.source_id}: provenance required`);
    }
    if (!Array.isArray(source.limitations) || source.limitations.length === 0) {
      errors.push(`${source.source_id}: limitations required`);
    }
  }
  for (const sourceClass of REQUIRED_SOURCE_CLASSES) {
    if (!sourceClasses.has(sourceClass)) {
      errors.push(`missing required source class ${sourceClass}`);
    }
  }
  const pptxGenJs = sourceById.get("SRC-PPTXGENJS");
  if (pptxGenJs?.independent_oracle !== false) {
    errors.push("PptxGenJS cannot be independent oracle");
  }

  const seenCategories = new Set();
  for (const card of cards) {
    const location = card.reference_id ?? "card";
    seenCategories.add(card.category);
    if (!REQUIRED_CARD_CATEGORIES.includes(card.category)) {
      errors.push(`${location}: invalid category ${card.category}`);
    }
    if (!Array.isArray(card.entities) || card.entities.length === 0) {
      errors.push(`${location}: entities required`);
    }
    validateSourcedRows(card.claims, `${location}.claims`, sourceById, errors);
    validateSourcedRows(
      card.invariants,
      `${location}.invariants`,
      sourceById,
      errors,
    );
    validateSourcedRows(card.states, `${location}.states`, sourceById, errors);
    validateSourcedRows(
      card.transitions,
      `${location}.transitions`,
      sourceById,
      errors,
    );
    validateSourcedRows(
      card.platform_caveats,
      `${location}.platform_caveats`,
      sourceById,
      errors,
    );

    for (const claim of card.claims ?? []) {
      if (!claim.normative) continue;
      const roles = (claim.source_ids ?? [])
        .map((sourceId) => sourceById.get(sourceId)?.source_role);
      if (
        roles.length === 0
        || roles.every((role) => !NORMATIVE_SOURCE_ROLES.has(role))
      ) {
        errors.push(`${location}: analog source cannot be normative`);
      }
    }

    if (!isObject(card.oracle_chain)) {
      errors.push(`${location}: oracle_chain required`);
    } else {
      for (const channel of ORACLE_CHANNELS) {
        const oracle = card.oracle_chain[channel];
        if (!isObject(oracle)) {
          errors.push(`${location}: oracle channel ${channel} required`);
          continue;
        }
        if (!nonEmptyString(oracle.expectation_ru)) {
          errors.push(`${location}: ${channel} expectation_ru required`);
        }
        validateSourceRefs(
          oracle.source_ids,
          `${location}.oracle_chain.${channel}`,
          sourceById,
          errors,
        );
      }
    }
    const sliderStatus = card.slider_mapping?.status;
    if (!ALLOWED_SLIDER_STATUSES.has(sliderStatus)) {
      errors.push(`${location}: invalid Slider mapping status ${sliderStatus}`);
    }
  }
  for (const category of REQUIRED_CARD_CATEGORIES) {
    if (!seenCategories.has(category)) {
      errors.push(`missing required comparison category ${category}`);
    }
  }

  for (const section of ["entities", "relations", "operations", "states"]) {
    validateSourcedRows(
      store?.ontology?.[section],
      `ontology.${section}`,
      sourceById,
      errors,
    );
  }
  validateSourcedRows(
    store?.ontology?.comparison_axes,
    "ontology.comparison_axes",
    sourceById,
    errors,
  );

  for (const method of methods) {
    validateSourceRefs(
      method.source_ids,
      `evaluation method ${method.method_id}`,
      sourceById,
      errors,
    );
    if (
      !nonEmptyString(method.description_ru)
      || !Array.isArray(method.applicability)
      || !Array.isArray(method.limitations)
    ) {
      errors.push(`${method.method_id}: incomplete evaluation method`);
    }
  }

  const referencedCategories = new Set();
  for (const task of tasks) {
    for (const category of task.focus_categories ?? []) {
      referencedCategories.add(category);
      if (!REQUIRED_CARD_CATEGORIES.includes(category)) {
        errors.push(`${task.evaluation_id}: unknown focus category ${category}`);
      }
    }
    if (task.expected_output?.product_verdict !== undefined) {
      errors.push(`${task.evaluation_id}: evaluation product verdict forbidden`);
    }
    if (
      !Array.isArray(task.expected_output?.reference_ids)
      || !Array.isArray(task.expected_output?.source_roles)
      || !Array.isArray(task.expected_output?.model_categories)
    ) {
      errors.push(`${task.evaluation_id}: expected model/source selection required`);
    }
  }
  for (const category of REQUIRED_CARD_CATEGORIES) {
    if (!referencedCategories.has(category)) {
      errors.push(`evaluation corpus misses category ${category}`);
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    counts: {
      sources: sources.length,
      cards: cards.length,
      evaluation_methods: methods.length,
      evaluation_tasks: tasks.length,
    },
  };
}


function parseRoot(argv) {
  let root = path.resolve(
    "agents/slider-ai-qa/knowledge/powerpoint-reference",
  );
  for (let index = 0; index < argv.length; index += 1) {
    if (argv[index] === "--root" && argv[index + 1]) {
      root = path.resolve(argv[index + 1]);
      index += 1;
      continue;
    }
    throw new Error("Использование: powerpoint-reference-knowledge.mjs [--root <path>]");
  }
  return root;
}


async function main() {
  const root = parseRoot(process.argv.slice(2));
  const store = loadKnowledgeStore(root);
  const result = validateKnowledgeStore(store);
  const output = {
    status: result.ok ? "POWERPOINT_REFERENCE_VALID" : "POWERPOINT_REFERENCE_INVALID",
    ...result.counts,
    registry_fingerprint: fingerprintKnowledgeStore(store),
  };
  console.log(JSON.stringify(output));
  if (!result.ok) {
    for (const error of result.errors) console.error(`ERROR: ${error}`);
    process.exitCode = 1;
  }
}


if (path.resolve(process.argv[1] ?? "") === fileURLToPath(import.meta.url)) {
  await main();
}
