#!/usr/bin/env node

import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";


export const REQUIRED_SOURCE_IDS = Object.freeze([
  "SRC-KULIKOV-327",
  "SRC-COPELAND",
  "SRC-KANER-FALK-NGUYEN",
  "SRC-TANG-FRONTEND-2025",
  "SRC-JAIN-API-2022",
  "SRC-GOOGLE-TESTS",
  "SRC-SAVIN",
  "SRC-KHORIKOV-UNIT-TESTING",
  "SRC-MOHAN-FULL-STACK-TESTING",
]);

const REQUIRED_RISK_CATEGORIES = Object.freeze([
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
]);

const FRESHNESS_STATUSES = new Set(["current", "historical", "superseded"]);
const IDENTIFIER_KEYS = [
  "source_id",
  "knowledge_id",
  "conflict_id",
  "id",
];


function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}


function nonEmptyString(value) {
  return typeof value === "string" && value.trim().length > 0;
}


function validDate(value) {
  return nonEmptyString(value) && !Number.isNaN(Date.parse(value));
}


function itemIdentifier(value) {
  if (!isObject(value)) return null;
  for (const key of IDENTIFIER_KEYS) {
    if (nonEmptyString(value[key])) return value[key];
  }
  return null;
}


function canonicalize(value) {
  if (Array.isArray(value)) {
    const normalized = value.map(canonicalize);
    if (normalized.every((item) => itemIdentifier(item) !== null)) {
      normalized.sort((left, right) => (
        itemIdentifier(left).localeCompare(itemIdentifier(right))
      ));
    }
    return normalized;
  }
  if (!isObject(value)) return value;

  const result = {};
  for (const key of Object.keys(value).sort()) {
    result[key] = canonicalize(value[key]);
  }
  return result;
}


export function fingerprintStore(store) {
  const canonical = JSON.stringify(canonicalize(store));
  return crypto.createHash("sha256").update(canonical, "utf8").digest("hex");
}


export function fingerprintCandidateSet(candidates) {
  const canonical = JSON.stringify(canonicalize({
    schema_version: 1,
    candidates,
  }));
  return crypto.createHash("sha256").update(canonical, "utf8").digest("hex");
}


export function assertPrivateWorkspace(workspacePath, repoRoot = process.cwd()) {
  const resolvedRepoRoot = path.resolve(repoRoot);
  const resolvedWorkspace = path.resolve(workspacePath);
  const allowedRoot = path.resolve(
    resolvedRepoRoot,
    ".reports/qa-methodology/private-normalized",
  );
  if (
    resolvedWorkspace !== allowedRoot
    && !resolvedWorkspace.startsWith(`${allowedRoot}${path.sep}`)
  ) {
    throw new Error("private ignored workspace required");
  }
  const relativeWorkspace = path.relative(resolvedRepoRoot, resolvedWorkspace);
  let currentPath = resolvedRepoRoot;
  for (const component of ["", ...relativeWorkspace.split(path.sep)]) {
    if (component) currentPath = path.join(currentPath, component);
    if (
      fs.existsSync(currentPath)
      && fs.lstatSync(currentPath).isSymbolicLink()
    ) {
      throw new Error("private workspace symlink forbidden");
    }
  }
  return resolvedWorkspace;
}


export function normalizeExtractedText(text) {
  if (typeof text !== "string") {
    throw new TypeError("extracted text must be a string");
  }
  const normalized = text
    .normalize("NFC")
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+$/gm, "")
    .replace(/\n*\f\n*/g, "\n\f\n")
    .replace(/\n+$/g, "\n");
  return normalized.endsWith("\n") ? normalized : `${normalized}\n`;
}


function commandAvailable(command, args) {
  const result = spawnSync(command, args, {
    encoding: "utf8",
    stdio: "ignore",
    timeout: 5_000,
  });
  return result.status === 0;
}


function parsePdfInfo(output) {
  const metadata = {};
  for (const line of output.split(/\r?\n/)) {
    const separator = line.indexOf(":");
    if (separator <= 0) continue;
    const key = line.slice(0, separator).trim();
    const value = line.slice(separator + 1).trim();
    if (key && value) metadata[key] = value;
  }
  return metadata;
}


function runBounded(command, args) {
  const result = spawnSync(command, args, {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    timeout: 60_000,
  });
  if (result.status !== 0) {
    const error = new Error(`${command} extraction failed`);
    error.code = "PDF_EXTRACTION_FAILED";
    throw error;
  }
  return result.stdout;
}


function cliPdfExtractor() {
  return {
    adapterId: "pdftotext-cli",
    async extract(pdfPath) {
      const metadata = parsePdfInfo(runBounded("pdfinfo", [pdfPath]));
      const text = runBounded("pdftotext", [pdfPath, "-"]);
      return {
        text,
        metadata: {
          ...metadata,
          pages: Number.parseInt(metadata.Pages || "0", 10) || null,
        },
      };
    },
  };
}


function pdfjsExtractor(pdfjs) {
  return {
    adapterId: "pdfjs-module",
    async extract(pdfPath) {
      const bytes = new Uint8Array(fs.readFileSync(pdfPath));
      const loadingTask = pdfjs.getDocument({
        data: bytes,
        isEvalSupported: false,
        useWorkerFetch: false,
        verbosity: 0,
      });
      const document = await loadingTask.promise;
      const pages = [];
      for (let pageNumber = 1; pageNumber <= document.numPages; pageNumber += 1) {
        const page = await document.getPage(pageNumber);
        const content = await page.getTextContent();
        pages.push(content.items.map((item) => item.str || "").join(" "));
      }
      const documentMetadata = await document.getMetadata().catch(() => ({}));
      await document.destroy();
      return {
        text: pages.join("\f"),
        metadata: {
          pages: document.numPages,
          info: documentMetadata.info || {},
          metadata: documentMetadata.metadata?.getAll?.() || {},
        },
      };
    },
  };
}


export async function resolvePdfExtractor(options = {}) {
  const cliAvailable = options.cliAvailable ?? (
    commandAvailable("pdfinfo", ["-v"])
    && commandAvailable("pdftotext", ["-v"])
  );
  if (cliAvailable) return cliPdfExtractor();

  const modulePath = (
    options.pdfjsModulePath
    || process.env.QA_METHODOLOGY_PDFJS_MODULE
  );
  if (modulePath && path.isAbsolute(modulePath) && fs.existsSync(modulePath)) {
    const pdfjs = await import(pathToFileURL(modulePath).href);
    if (typeof pdfjs.getDocument === "function") {
      return pdfjsExtractor(pdfjs);
    }
  }

  const error = new Error("PDF_TOOLING_BLOCKED");
  error.code = "PDF_TOOLING_BLOCKED";
  throw error;
}


function duplicateValues(values) {
  const seen = new Set();
  const duplicates = new Set();
  for (const value of values) {
    if (seen.has(value)) duplicates.add(value);
    seen.add(value);
  }
  return [...duplicates].sort();
}


function validateSourceRegistry(sourceRegistry, errors) {
  if (!isObject(sourceRegistry) || sourceRegistry.schema_version !== 1) {
    errors.push("sources.json must contain schema_version=1");
    return;
  }
  if (!Array.isArray(sourceRegistry.sources)) {
    errors.push("sources.json must contain sources array");
    return;
  }

  const ids = sourceRegistry.sources.map((source) => source.source_id);
  const expected = [...REQUIRED_SOURCE_IDS].sort();
  const actual = [...ids].sort();
  if (
    ids.length !== REQUIRED_SOURCE_IDS.length
    || JSON.stringify(actual) !== JSON.stringify(expected)
  ) {
    errors.push(
      `source registry ${REQUIRED_SOURCE_IDS.length}/${REQUIRED_SOURCE_IDS.length} required: expected ${expected.join(", ")}`,
    );
  }
  for (const duplicate of duplicateValues(ids)) {
    errors.push(`duplicate source_id: ${duplicate}`);
  }

  for (const source of sourceRegistry.sources) {
    const prefix = source.source_id || "<missing-source-id>";
    for (const field of [
      "source_id",
      "title",
      "edition_or_version",
      "publisher",
      "source_type",
      "local_locator_key",
    ]) {
      if (!nonEmptyString(source[field])) {
        errors.push(`${prefix}: missing ${field}`);
      }
    }
    if (!Array.isArray(source.authors) || source.authors.length === 0) {
      errors.push(`${prefix}: authors must be non-empty array`);
    }
    if (
      !Number.isInteger(source.publication_year)
      || source.publication_year < 1900
      || source.publication_year > new Date().getUTCFullYear() + 1
    ) {
      errors.push(`${prefix}: invalid publication_year`);
    }
    if (!["commercial_pdf", "open_licensed_pdf"].includes(source.source_type)) {
      errors.push(`${prefix}: unsupported source_type`);
    }
    if (!/^[A-Z][A-Z0-9_]+$/.test(source.local_locator_key || "")) {
      errors.push(`${prefix}: invalid local_locator_key`);
    }
    if (
      !isObject(source.metadata_evidence)
      || !nonEmptyString(source.metadata_evidence.kind)
      || !validDate(source.metadata_evidence.checked_at)
    ) {
      errors.push(`${prefix}: invalid metadata_evidence`);
    }
    const commercialLicenseValid = (
      source.source_type === "commercial_pdf"
      && source.copyright?.license_status === "local-commercial-copy"
      && source.copyright?.tracked_content_policy
        === "metadata-and-own-paraphrase-only"
    );
    const openLicenseValid = (
      source.source_type === "open_licensed_pdf"
      && source.copyright?.license_status === "CC-BY-NC-SA-4.0"
      && source.copyright?.tracked_content_policy
        === "attribution-noncommercial-sharealike-own-paraphrase"
    );
    if (
      !isObject(source.copyright)
      || !nonEmptyString(source.copyright.holder)
      || (!commercialLicenseValid && !openLicenseValid)
    ) {
      errors.push(`${prefix}: invalid copyright/license metadata`);
    }
    if (
      !isObject(source.freshness)
      || !validDate(source.freshness.checked_at)
      || !FRESHNESS_STATUSES.has(source.freshness.status)
      || typeof source.freshness.normative !== "boolean"
      || !nonEmptyString(source.freshness.reason)
    ) {
      errors.push(`${prefix}: invalid freshness metadata`);
    }
    if (
      source.freshness?.status === "superseded"
      && source.freshness?.normative !== false
    ) {
      errors.push(`${prefix}: superseded source must be non-normative`);
    }
  }
}


function validateTaxonomy(taxonomy, errors) {
  if (!isObject(taxonomy) || taxonomy.schema_version !== 1) {
    errors.push("taxonomy.json must contain schema_version=1");
    return;
  }
  for (const collectionName of [
    "risk_categories",
    "techniques",
    "coverage_criteria",
    "oracle_roles",
  ]) {
    const collection = taxonomy[collectionName];
    if (!Array.isArray(collection) || collection.length === 0) {
      errors.push(`taxonomy.${collectionName} must be non-empty array`);
      continue;
    }
    const ids = collection.map((item) => item.id);
    for (const duplicate of duplicateValues(ids)) {
      errors.push(`duplicate taxonomy id in ${collectionName}: ${duplicate}`);
    }
    for (const item of collection) {
      if (!nonEmptyString(item.id) || !nonEmptyString(item.title_ru)) {
        errors.push(`${collectionName}: each item requires id and title_ru`);
      }
    }
  }

  const riskIds = new Set(
    (taxonomy.risk_categories || []).map((item) => item.id),
  );
  for (const requiredId of REQUIRED_RISK_CATEGORIES) {
    if (!riskIds.has(requiredId)) {
      errors.push(`taxonomy missing risk category: ${requiredId}`);
    }
  }
}


function validateCards(store, errors) {
  if (!Array.isArray(store.cards)) {
    errors.push("cards must be array");
    return;
  }
  const sources = new Map(
    (store.sources?.sources || []).map((source) => [source.source_id, source]),
  );
  const taxonomyIds = new Set([
    ...(store.taxonomy?.risk_categories || []).map((item) => item.id),
    ...(store.taxonomy?.techniques || []).map((item) => item.id),
    ...(store.taxonomy?.coverage_criteria || []).map((item) => item.id),
  ]);
  const conflictIds = new Set(
    (store.conflicts?.conflicts || []).map((item) => item.conflict_id),
  );

  const knowledgeIds = store.cards.map((card) => card.knowledge_id);
  for (const duplicate of duplicateValues(knowledgeIds)) {
    errors.push(`duplicate knowledge_id: ${duplicate}`);
  }

  for (const card of store.cards) {
    const prefix = card.knowledge_id || "<missing-knowledge-id>";
    if (!nonEmptyString(card.knowledge_id)) {
      errors.push("card missing knowledge_id");
      continue;
    }
    if (!Array.isArray(card.source_refs) || card.source_refs.length === 0) {
      errors.push(`${prefix}: source_refs must be non-empty`);
      continue;
    }
    for (const reference of card.source_refs) {
      const source = sources.get(reference.source_id);
      if (!source || !nonEmptyString(reference.locator)) {
        errors.push(`${prefix}: invalid source reference`);
        continue;
      }
      if (
        card.freshness?.normative === true
        && (
          source.freshness.status === "superseded"
          || source.freshness.normative === false
        )
      ) {
        errors.push(`${prefix}: outdated source cannot be normative`);
      }
    }
    for (const taxonomyId of [
      ...(card.risk_tags || []),
      ...(card.technique_ids || []),
      ...(card.coverage_criteria || []),
    ]) {
      if (!taxonomyIds.has(taxonomyId)) {
        errors.push(`${prefix}: unknown taxonomy id ${taxonomyId}`);
      }
    }
    for (const conflictId of card.conflict_ids || []) {
      if (!conflictIds.has(conflictId)) {
        errors.push(`${prefix}: unknown conflict id ${conflictId}`);
      }
    }
    if (
      card.copyright?.form !== "own-paraphrase"
      || card.copyright?.verbatim_quote !== false
    ) {
      errors.push(`${prefix}: tracked card must be own paraphrase`);
    }
  }
}


function validateConflicts(store, errors) {
  const conflictRegistry = store.conflicts;
  if (!isObject(conflictRegistry) || conflictRegistry.schema_version !== 1) {
    errors.push("conflicts.json must contain schema_version=1");
    return;
  }
  if (!Array.isArray(conflictRegistry.conflicts)) {
    errors.push("conflicts.json must contain conflicts array");
    return;
  }
  const knowledgeIds = new Set(
    (store.cards || []).map((card) => card.knowledge_id),
  );
  const ids = conflictRegistry.conflicts.map((item) => item.conflict_id);
  for (const duplicate of duplicateValues(ids)) {
    errors.push(`duplicate conflict_id: ${duplicate}`);
  }
  for (const conflict of conflictRegistry.conflicts) {
    if (
      !nonEmptyString(conflict.conflict_id)
      || !["scope-split", "prefer-current", "non-normative"].includes(
        conflict.resolution,
      )
      || !nonEmptyString(conflict.rationale_ru)
      || !validDate(conflict.reviewed_at)
    ) {
      errors.push(`${conflict.conflict_id || "<missing-conflict-id>"}: invalid conflict`);
    }
    for (const knowledgeId of conflict.knowledge_ids || []) {
      if (!knowledgeIds.has(knowledgeId)) {
        errors.push(`${conflict.conflict_id}: unknown knowledge_id ${knowledgeId}`);
      }
    }
  }
}


function findTrackedPdfPath(value, currentKey = "") {
  if (Array.isArray(value)) {
    return value.some((item) => findTrackedPdfPath(item, currentKey));
  }
  if (!isObject(value)) {
    return (
      typeof value === "string"
      && path.isAbsolute(value)
      && (/pdf/i.test(currentKey) || /\.pdf$/i.test(value))
    );
  }
  return Object.entries(value).some(([key, item]) => (
    ["local_path", "pdf_path", "source_path"].includes(key)
    || findTrackedPdfPath(item, key)
  ));
}


export function validateKnowledgeStore(store) {
  const errors = [];
  if (!isObject(store)) {
    return {
      ok: false,
      errors: ["knowledge store must be object"],
      counts: { sources: 0, cards: 0, conflicts: 0 },
      registryFingerprint: null,
    };
  }

  validateSourceRegistry(store.sources, errors);
  validateTaxonomy(store.taxonomy, errors);
  validateConflicts(store, errors);
  validateCards(store, errors);
  if (findTrackedPdfPath(store)) {
    errors.push("tracked knowledge must not contain absolute PDF path");
  }

  return {
    ok: errors.length === 0,
    errors,
    counts: {
      sources: store.sources?.sources?.length || 0,
      cards: store.cards?.length || 0,
      conflicts: store.conflicts?.conflicts?.length || 0,
    },
    registryFingerprint: fingerprintStore(store),
  };
}


function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, "utf8"));
}


export function loadKnowledgeRoot(rootPath) {
  const absoluteRoot = path.resolve(rootPath);
  const cardsPath = path.join(absoluteRoot, "cards");
  const cards = fs.existsSync(cardsPath)
    ? fs.readdirSync(cardsPath)
      .filter((fileName) => fileName.endsWith(".json"))
      .sort()
      .map((fileName) => readJson(path.join(cardsPath, fileName)))
    : [];
  return {
    sources: readJson(path.join(absoluteRoot, "sources.json")),
    taxonomy: readJson(path.join(absoluteRoot, "taxonomy.json")),
    cards,
    conflicts: readJson(path.join(absoluteRoot, "conflicts.json")),
  };
}


function writeFileAtomic(filePath, content) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  const temporaryPath = `${filePath}.tmp-${process.pid}-${crypto.randomUUID()}`;
  try {
    fs.writeFileSync(temporaryPath, content);
    fs.renameSync(temporaryPath, filePath);
  } finally {
    fs.rmSync(temporaryPath, { force: true });
  }
}


function writeJsonAtomic(filePath, value) {
  writeFileAtomic(filePath, `${JSON.stringify(value, null, 2)}\n`);
}


export async function ingestSource(options) {
  const {
    store,
    sourceId,
    sourcePath,
    workspacePath,
    repoRoot = process.cwd(),
    extractor,
  } = options;
  const resolvedWorkspace = assertPrivateWorkspace(workspacePath, repoRoot);
  const source = store.sources?.sources?.find(
    (item) => item.source_id === sourceId,
  );
  if (!source) throw new Error("SOURCE_NOT_REGISTERED");
  if (!path.isAbsolute(sourcePath) || !fs.existsSync(sourcePath)) {
    throw new Error("SOURCE_LOCATION_INVALID");
  }
  if (!extractor || typeof extractor.extract !== "function") {
    throw new Error("PDF_TOOLING_BLOCKED");
  }

  const extracted = await extractor.extract(sourcePath);
  const normalizedText = normalizeExtractedText(extracted.text);
  const sourceBytes = fs.readFileSync(sourcePath);
  const sourceHash = crypto.createHash("sha256").update(sourceBytes).digest("hex");
  const normalizedHash = crypto
    .createHash("sha256")
    .update(normalizedText, "utf8")
    .digest("hex");
  const sourceWorkspace = path.join(resolvedWorkspace, sourceId);
  const pages = Number.isInteger(extracted.metadata?.pages)
    ? extracted.metadata.pages
    : normalizedText.split("\f").length;

  writeFileAtomic(
    path.join(sourceWorkspace, "normalized.txt"),
    normalizedText,
  );
  writeJsonAtomic(path.join(sourceWorkspace, "metadata.json"), {
    schema_version: 1,
    source_id: sourceId,
    adapter_id: extractor.adapterId,
    source_sha256: sourceHash,
    normalized_sha256: normalizedHash,
    extracted_metadata: extracted.metadata || {},
  });

  return {
    status: "SOURCE_NORMALIZED",
    sources: 1,
    pages,
    characters: normalizedText.length,
  };
}


function semanticFingerprint(card) {
  const semanticValue = {
    title_ru: card.title_ru,
    statement_ru: card.statement_ru,
    risk_tags: card.risk_tags || [],
    technique_ids: card.technique_ids || [],
    coverage_criteria: card.coverage_criteria || [],
    applicability: card.applicability || [],
    rejection_conditions: card.rejection_conditions || [],
    limitations: card.limitations || [],
  };
  return crypto
    .createHash("sha256")
    .update(JSON.stringify(canonicalize(semanticValue)), "utf8")
    .digest("hex");
}


export function validateCandidateCards(store, candidates) {
  const errors = [];
  if (!Array.isArray(candidates) || candidates.length === 0) {
    return {
      ok: false,
      errors: ["candidate cards must be non-empty array"],
      candidateSetHash: null,
    };
  }

  for (const candidate of candidates) {
    const prefix = candidate.knowledge_id || "<missing-knowledge-id>";
    if (
      candidate.schema_version !== 1
      || !/^K-[A-Z0-9-]+$/.test(candidate.knowledge_id || "")
      || !nonEmptyString(candidate.title_ru)
      || !nonEmptyString(candidate.statement_ru)
      || !isObject(candidate.freshness)
      || !FRESHNESS_STATUSES.has(candidate.freshness.status)
      || typeof candidate.freshness.normative !== "boolean"
      || !validDate(candidate.freshness.reviewed_at)
    ) {
      errors.push(`${prefix}: invalid candidate schema`);
    }
  }

  const combinedCards = [...(store.cards || []), ...candidates];
  const knowledgeValidation = validateKnowledgeStore({
    ...store,
    cards: combinedCards,
  });
  errors.push(...knowledgeValidation.errors);

  const semanticOwners = new Map();
  for (const card of combinedCards) {
    const semanticHash = semanticFingerprint(card);
    const existing = semanticOwners.get(semanticHash);
    if (existing && existing !== card.knowledge_id) {
      errors.push(
        `duplicate semantics: ${existing}, ${card.knowledge_id}`,
      );
    } else {
      semanticOwners.set(semanticHash, card.knowledge_id);
    }
  }

  return {
    ok: errors.length === 0,
    errors,
    candidateSetHash: fingerprintCandidateSet(candidates),
    counts: { candidates: candidates.length },
  };
}


function validateHumanReview(candidates, review) {
  const humanIdentifier = review?.approved_by_user || "";
  const selfApprovalIdentifier = (
    /^human:/i.test(humanIdentifier)
    && /\b(agent|controller|assistant|codex|bot)\b/i.test(
      humanIdentifier.slice("human:".length),
    )
  );
  if (
    !isObject(review)
    || review.schema_version !== 1
    || !/^human:[A-Za-z0-9._@-]+$/.test(humanIdentifier)
    || selfApprovalIdentifier
    || !validDate(review.reviewed_at)
    || !Array.isArray(review.accepted_knowledge_ids)
    || !Array.isArray(review.rejected)
  ) {
    throw new Error("HUMAN_REVIEW_REQUIRED");
  }

  const currentHash = fingerprintCandidateSet(candidates);
  if (review.candidate_set_hash !== currentHash) {
    throw new Error("CANDIDATE_SET_HASH_MISMATCH");
  }
  if (
    review.approval_text
    !== `APPROVE METHODOLOGY CARDS ${currentHash}`
  ) {
    throw new Error("HUMAN_REVIEW_REQUIRED");
  }

  const candidateIds = candidates.map((candidate) => candidate.knowledge_id);
  const acceptedIds = review.accepted_knowledge_ids;
  const rejectedIds = review.rejected.map((item) => item.knowledge_id);
  if (
    duplicateValues([...acceptedIds, ...rejectedIds]).length > 0
    || review.rejected.some((item) => !nonEmptyString(item.reason))
    || [...acceptedIds, ...rejectedIds].sort().join("\n")
      !== [...candidateIds].sort().join("\n")
  ) {
    throw new Error("HUMAN_REVIEW_INCOMPLETE");
  }
  return new Set(acceptedIds);
}


export function promoteReviewedCandidates(options) {
  const {
    store,
    candidates,
    review,
    cardsDirectory,
  } = options;
  const validation = validateCandidateCards(store, candidates);
  if (!validation.ok) {
    throw new Error(
      `CANDIDATE_VALIDATION_FAILED: ${validation.errors.join("; ")}`,
    );
  }
  const acceptedIds = validateHumanReview(candidates, review);
  const accepted = candidates.filter(
    (candidate) => acceptedIds.has(candidate.knowledge_id),
  );
  fs.mkdirSync(cardsDirectory, { recursive: true });

  for (const candidate of accepted) {
    const destination = path.join(
      cardsDirectory,
      `${candidate.knowledge_id}.json`,
    );
    if (fs.existsSync(destination)) {
      throw new Error(`KNOWLEDGE_ID_ALREADY_EXISTS: ${candidate.knowledge_id}`);
    }
    writeJsonAtomic(destination, candidate);
  }

  return {
    status: "CANDIDATES_PROMOTED",
    promoted: accepted.length,
    rejected: candidates.length - accepted.length,
    promotedKnowledgeIds: accepted.map((candidate) => candidate.knowledge_id),
    candidateSetHash: validation.candidateSetHash,
  };
}


function readCandidates(filePath) {
  const value = readJson(filePath);
  return Array.isArray(value) ? value : value.candidates;
}


function loadCandidateDirectory(candidateRoot) {
  const resolvedRoot = path.resolve(candidateRoot);
  const cardsRoot = fs.existsSync(path.join(resolvedRoot, "cards"))
    ? path.join(resolvedRoot, "cards")
    : resolvedRoot;
  return fs.readdirSync(cardsRoot)
    .filter((fileName) => fileName.endsWith(".json"))
    .sort()
    .map((fileName) => readJson(path.join(cardsRoot, fileName)));
}


const RETRIEVAL_SCORE = Object.freeze({
  riskTag: 4,
  techniqueOrCategory: 3,
  stateOrEvent: 2,
  oracleOrConstraint: 2,
  tokenOverlap: 1,
});


function stringValues(values) {
  return Array.isArray(values)
    ? values.filter(nonEmptyString).map((value) => value.trim())
    : [];
}


function tokens(values) {
  return new Set(
    stringValues(values)
      .flatMap((value) => value.toLowerCase().split(/[^\p{L}\p{N}=-]+/u))
      .filter((value) => value.length >= 2),
  );
}


function hasIntersection(left, right) {
  return [...left].some((value) => right.has(value));
}


export function buildMethodologyQueries(riskFingerprint = {}) {
  const groups = [
    [
      ...stringValues(riskFingerprint.surface),
      ...stringValues(riskFingerprint.risk_tags),
    ],
    [
      ...stringValues(riskFingerprint.states),
      ...stringValues(riskFingerprint.events),
    ],
    [
      ...stringValues(riskFingerprint.oracle_gaps),
      ...stringValues(riskFingerprint.coverage_needs),
    ],
    [
      ...stringValues(riskFingerprint.constraints),
      ...stringValues(riskFingerprint.environment),
    ],
  ].map((group) => [...new Set(group)].sort());
  const queries = groups
    .filter((group) => group.length > 0)
    .map((group) => group.join(" "));
  if (queries.length === 0) {
    return ["methodology risk", "coverage oracle"];
  }
  if (queries.length === 1) {
    queries.push(`coverage ${queries[0]}`);
  }
  return queries.slice(0, 4);
}


function retrievalScore(card, riskFingerprint, queryTokens) {
  const cardRiskTags = new Set(card.risk_tags || []);
  const requestedRiskTags = new Set(riskFingerprint.risk_tags || []);
  const requestedTechniques = new Set([
    ...stringValues(riskFingerprint.technique_ids),
    ...stringValues(riskFingerprint.technique_hints),
    ...stringValues(riskFingerprint.categories),
  ]);
  const cardTechniques = new Set(card.technique_ids || []);
  const cardTextTokens = tokens([
    card.title_ru,
    card.statement_ru,
    ...(card.applicability || []),
    ...(card.rejection_conditions || []),
    ...(card.limitations || []),
  ]);
  const stateEventTokens = tokens([
    ...stringValues(riskFingerprint.states),
    ...stringValues(riskFingerprint.events),
  ]);
  const oracleConstraintTokens = tokens([
    ...stringValues(riskFingerprint.oracle_gaps),
    ...stringValues(riskFingerprint.coverage_needs),
    ...stringValues(riskFingerprint.constraints),
  ]);
  let score = 0;
  if (hasIntersection(cardRiskTags, requestedRiskTags)) {
    score += RETRIEVAL_SCORE.riskTag;
  }
  if (hasIntersection(cardTechniques, requestedTechniques)) {
    score += RETRIEVAL_SCORE.techniqueOrCategory;
  }
  if (hasIntersection(cardTextTokens, stateEventTokens)) {
    score += RETRIEVAL_SCORE.stateOrEvent;
  }
  if (hasIntersection(cardTextTokens, oracleConstraintTokens)) {
    score += RETRIEVAL_SCORE.oracleOrConstraint;
  }
  if (hasIntersection(cardTextTokens, queryTokens)) {
    score += RETRIEVAL_SCORE.tokenOverlap;
  }
  return score;
}


function hasProvenMetamorphicRelation(riskFingerprint) {
  return stringValues(riskFingerprint.constraints)
    .map((value) => value.toLowerCase())
    .some((value) => (
      value === "relation-proven"
      || value === "metamorphic-relation-proven"
    ));
}


export function retrieveKnowledge(store, riskFingerprint = {}) {
  const methodologyQueries = buildMethodologyQueries(riskFingerprint);
  const queryTokens = tokens(methodologyQueries);
  const ranked = [...(store.cards || [])]
    .map((card) => ({
      card,
      score: retrievalScore(card, riskFingerprint, queryTokens),
    }))
    .sort((left, right) => (
      right.score - left.score
      || left.card.knowledge_id.localeCompare(right.card.knowledge_id)
    ));
  const candidates = ranked.slice(0, Math.min(8, ranked.length));
  const selected = [];
  const rejected = [];

  for (const entry of candidates) {
    const card = entry.card;
    if (
      card.freshness?.normative !== true
      || card.freshness?.status === "superseded"
    ) {
      rejected.push({
        id: card.knowledge_id,
        reason: "outdated_non_normative",
      });
    } else if (
      (card.technique_ids || []).includes("metamorphic-testing")
      && !hasProvenMetamorphicRelation(riskFingerprint)
    ) {
      rejected.push({
        id: card.knowledge_id,
        reason: "unproven_metamorphic_relation",
      });
    } else if (entry.score < RETRIEVAL_SCORE.stateOrEvent) {
      rejected.push({
        id: card.knowledge_id,
        reason: "insufficient_relevance",
      });
    } else {
      selected.push({
        id: card.knowledge_id,
        reason: `deterministic_score_${entry.score}`,
        techniques: [...(card.technique_ids || [])].sort(),
        coverage_criteria: [...(card.coverage_criteria || [])].sort(),
      });
    }
  }

  const selectedRiskTags = new Set(
    selected.flatMap((item) => {
      const card = store.cards.find(
        (candidate) => candidate.knowledge_id === item.id,
      );
      return card?.risk_tags || [];
    }),
  );
  const methodologyGaps = stringValues(riskFingerprint.risk_tags)
    .filter((riskTag) => !selectedRiskTags.has(riskTag))
    .map((riskTag) => `no_selected_card_for:${riskTag}`);

  return canonicalize({
    risk_fingerprint: riskFingerprint,
    methodology_queries: methodologyQueries,
    candidate_knowledge_ids: candidates.map(
      (entry) => entry.card.knowledge_id,
    ),
    selected_knowledge_ids: selected,
    rejected_knowledge_ids: rejected,
    methodology_gaps: methodologyGaps,
    registry_fingerprint: fingerprintStore(store),
  });
}


export function evaluateCorpus(store, corpus) {
  if (
    !isObject(corpus)
    || corpus.schema_version !== 1
    || !Array.isArray(corpus.cases)
  ) {
    throw new Error("EVALUATION_CORPUS_INVALID");
  }
  const results = corpus.cases.map((evaluationCase) => {
    const selection = retrieveKnowledge(
      store,
      evaluationCase.risk_fingerprint,
    );
    const selectedTechniques = new Set(
      selection.selected_knowledge_ids.flatMap(
        (item) => item.techniques || [],
      ),
    );
    const selectedKnowledgeIds = new Set(
      selection.selected_knowledge_ids.map((item) => item.id),
    );
    const selectedCoverageCriteria = new Set(
      selection.selected_knowledge_ids.flatMap(
        (item) => item.coverage_criteria || [],
      ),
    );
    const expectedTechniques = stringValues(
      evaluationCase.expected_technique_ids,
    );
    const requiredKnowledgeIds = stringValues(
      evaluationCase.required_knowledge_ids,
    );
    const minimumCoverageCriteria = stringValues(
      evaluationCase.minimum_coverage_criteria,
    );
    const expectedTechniqueHit = expectedTechniques.every(
      (techniqueId) => selectedTechniques.has(techniqueId),
    );
    const requiredKnowledgeHit = requiredKnowledgeIds.every(
      (knowledgeId) => selectedKnowledgeIds.has(knowledgeId),
    );
    const minimumCoverageHit = minimumCoverageCriteria.every(
      (criterion) => selectedCoverageCriteria.has(criterion),
    );
    return {
      evaluation_id: evaluationCase.evaluation_id,
      expected_technique_hit: expectedTechniqueHit,
      expected_technique_ids: expectedTechniques,
      required_knowledge_hit: requiredKnowledgeHit,
      required_knowledge_ids: requiredKnowledgeIds,
      minimum_coverage_hit: minimumCoverageHit,
      minimum_coverage_criteria: minimumCoverageCriteria,
      selected_technique_ids: [...selectedTechniques].sort(),
      candidate_knowledge_ids: selection.candidate_knowledge_ids,
      selected_knowledge_ids: selection.selected_knowledge_ids.map(
        (item) => item.id,
      ),
      rejected_knowledge_ids: selection.rejected_knowledge_ids,
      methodology_gaps: selection.methodology_gaps,
    };
  });
  const expectedTechniqueHits = results.filter(
    (result) => result.expected_technique_hit,
  ).length;
  const requiredKnowledgeHits = results.filter(
    (result) => result.required_knowledge_hit,
  ).length;
  const minimumCoverageHits = results.filter(
    (result) => result.minimum_coverage_hit,
  ).length;
  return canonicalize({
    status: (
      expectedTechniqueHits >= 8
      && requiredKnowledgeHits === results.length
      && minimumCoverageHits === results.length
    )
      ? "EVALUATION_READY"
      : "EVALUATION_BELOW_THRESHOLD",
    cases_total: results.length,
    expected_technique_hits: expectedTechniqueHits,
    expected_technique_misses: results.length - expectedTechniqueHits,
    required_knowledge_hits: requiredKnowledgeHits,
    minimum_coverage_hits: minimumCoverageHits,
    cases: results,
    registry_fingerprint: fingerprintStore(store),
  });
}


function parseArgs(argv) {
  const command = argv[2];
  const options = {};
  for (let index = 3; index < argv.length; index += 1) {
    const key = argv[index];
    const value = argv[index + 1];
    if (!key?.startsWith("--") || !value || value.startsWith("--")) {
      throw new Error(`invalid argument near ${key || "<empty>"}`);
    }
    options[key.slice(2)] = value;
    index += 1;
  }
  return { command, options };
}


function printJson(value) {
  console.log(JSON.stringify(canonicalize(value)));
}


async function runCli() {
  const { command, options } = parseArgs(process.argv);
  if (![
    "validate",
    "ingest",
    "validate-candidates",
    "promote",
    "retrieve",
    "evaluate",
  ].includes(command)) {
    console.error(
      "Использование: qa-methodology-knowledge.mjs "
      + "<validate|ingest|validate-candidates|promote|retrieve|evaluate>",
    );
    process.exitCode = 2;
    return;
  }
  const knowledgeRoot = path.resolve(
    options.root
    || "agents/slider-ai-qa/knowledge/qa-methodology",
  );
  let store;
  try {
    store = loadKnowledgeRoot(knowledgeRoot);
    if (
      options["candidate-root"]
      && ["retrieve", "evaluate"].includes(command)
    ) {
      store.cards = loadCandidateDirectory(options["candidate-root"]);
    }
  } catch (error) {
    console.error(`KNOWLEDGE VALIDATION: FAIL — ${error.message}`);
    process.exitCode = 1;
    return;
  }
  if (command === "validate") {
    const result = validateKnowledgeStore(store);
    if (!result.ok) {
      console.error("KNOWLEDGE VALIDATION: FAIL");
      for (const error of result.errors) console.error(`- ${error}`);
      process.exitCode = 1;
      return;
    }
    printJson({
      status: "KNOWLEDGE_VALIDATION_READY",
      ...result.counts,
      registry_fingerprint: result.registryFingerprint,
    });
    return;
  }

  if (command === "validate-candidates") {
    if (!options.candidates && !options["candidate-root"]) {
      console.error("CANDIDATES_SOURCE_REQUIRED");
      process.exitCode = 2;
      return;
    }
    const candidates = options["candidate-root"]
      ? loadCandidateDirectory(options["candidate-root"])
      : readCandidates(options.candidates);
    const result = validateCandidateCards(
      store,
      candidates,
    );
    printJson({
      status: result.ok ? "CANDIDATES_VALID" : "CANDIDATES_INVALID",
      candidates: result.counts?.candidates || 0,
      candidate_set_hash: result.candidateSetHash,
      errors: result.errors,
    });
    if (!result.ok) process.exitCode = 1;
    return;
  }

  if (command === "promote") {
    const candidateRoot = options["candidate-root"];
    const candidatesPath = options.candidates;
    const reviewPath = options["review-manifest"] || options.review;
    if ((!candidateRoot && !candidatesPath) || !reviewPath) {
      console.error("CANDIDATES_AND_REVIEW_REQUIRED");
      process.exitCode = 2;
      return;
    }
    try {
      const result = promoteReviewedCandidates({
        store,
        candidates: candidateRoot
          ? loadCandidateDirectory(candidateRoot)
          : readCandidates(candidatesPath),
        review: readJson(reviewPath),
        cardsDirectory: (
          options.target
          || options["cards-dir"]
          || path.join(knowledgeRoot, "cards")
        ),
      });
      printJson({
        status: result.status,
        promoted: result.promoted,
        rejected: result.rejected,
        candidate_set_hash: result.candidateSetHash,
      });
    } catch (error) {
      printJson({ status: error.message.split(":")[0] });
      process.exitCode = 1;
    }
    return;
  }

  if (command === "retrieve") {
    if (!options.fingerprint) {
      console.error("RISK_FINGERPRINT_REQUIRED");
      process.exitCode = 2;
      return;
    }
    printJson(retrieveKnowledge(store, readJson(options.fingerprint)));
    return;
  }

  if (command === "evaluate") {
    if (!options.corpus) {
      console.error("EVALUATION_CORPUS_REQUIRED");
      process.exitCode = 2;
      return;
    }
    const result = evaluateCorpus(store, readJson(options.corpus));
    printJson(result);
    if (result.status !== "EVALUATION_READY") {
      process.exitCode = 1;
    }
    return;
  }

  if (!options["source-id"]) {
    console.error("SOURCE_ID_REQUIRED");
    process.exitCode = 2;
    return;
  }
  const repoRoot = path.resolve(options["repo-root"] || process.cwd());
  const locationsPath = path.resolve(
    options.locations
    || path.join(repoRoot, ".reports/qa-methodology/source-locations.json"),
  );
  const workspacePath = path.resolve(
    options.workspace
    || path.join(repoRoot, ".reports/qa-methodology/private-normalized"),
  );
  try {
    const locations = readJson(locationsPath);
    const source = store.sources.sources.find(
      (item) => item.source_id === options["source-id"],
    );
    const sourcePath = locations.locations?.[source?.local_locator_key];
    const extractor = await resolvePdfExtractor({
      pdfjsModulePath: options["pdfjs-module"],
    });
    const result = await ingestSource({
      store,
      sourceId: options["source-id"],
      sourcePath,
      workspacePath,
      repoRoot,
      extractor,
    });
    printJson(result);
  } catch (error) {
    printJson({ status: error.code || error.message });
    process.exitCode = 1;
  }
}


if (
  process.argv[1]
  && import.meta.url === pathToFileURL(process.argv[1]).href
) {
  await runCli();
}
