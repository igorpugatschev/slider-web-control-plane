#!/usr/bin/env node

const fs = require("fs");
const path = require("path");
const { spawnSync } = require("child_process");
const {
  compareSkillDirectory,
} = require("./sync-codex-skill-discovery.js");

const sourceFlowPaths = [
  "prompts/slider-qa-task-full-cycle.md",
  "prompts/slider-qa-branch-deploy-testing.md",
  "skills/slider-qa-loop/SKILL.md",
  "skills/slider-qa-design-flow/SKILL.md",
  "skills/slider-test-design/SKILL.md",
].map((relativePath) => `agents/slider-ai-qa/${relativePath}`);
const cadencePaths = [
  "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md",
  "agents/slider-ai-qa/references/slider-qa-task-state.md",
];
const FLOW_POLICY_PATHS = [...new Set([...sourceFlowPaths, ...cadencePaths])];
const GRAPHIFY_POLICY_PATHS = [
  ...FLOW_POLICY_PATHS,
  "agents/slider-ai-qa/prompts/coordinated-qa-pilot.md",
  "agents/slider-ai-qa/prompts/slider-qa-docs-bootstrap-migration.md",
  "agents/slider-ai-qa/skills/qa-impact-analysis/SKILL.md",
  "agents/slider-ai-qa/skills/qa-task-completion-validator/SKILL.md",
  "agents/slider-ai-qa/skills/slider-api-testing/SKILL.md",
  "agents/slider-ai-qa/skills/slider-ui-testing/SKILL.md",
  "agents/slider-ai-qa/skills/slider-runtime-characterization/SKILL.md",
  "agents/slider-ai-qa/skills/editor-assets-sdet/SKILL.md",
  "agents/slider-ai-qa/skills/sdet-reverse-engineering-docs/SKILL.md",
  "agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md",
  ...["analyst", "tester", "reviewer", "verifier", "ui-tester", "ui-test-author"]
    .map((role) => `agents/slider-ai-qa/roles/${role}.md`),
];

const COMPLETION_POLICY_PATHS = [
  "AGENTS.md",
  "agents/slider-ai-qa/skills/qa-task-completion-validator/SKILL.md",
  "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
  "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md",
];
function validateCompletionPolicy(content) {
  const normalized = content.replace(/\s+/g, " ");
  const errors = [];
  for (const token of ["completion review", "ретроспектив", "BLOCKED", "пауз", "compaction", "разрешения", "обязательства"]) {
    if (!normalized.toLowerCase().includes(token.toLowerCase())) errors.push(`completion policy: отсутствует ${token}`);
  }
  return errors;
}
function validateProductBranchPolicy(content) {
  const normalized = content.replace(/\s+/g, " ");
  const obsolete = [
    "Основной путь — проверка собственной временной ветки",
    "Основной QA Редактора выполняется до merge в stage: собственная временная",
    "Создать только свои временные product-ветки",
    "Пользователь разрешил подготовку и удаление только собственных временных product-веток",
    "собирается только в собственной codex/qa-batch-* ветке",
    "исключение — создание/удаление собственных временных QA-веток",
    "отдельное доказательство деплой-канала не требуется",
  ];
  return obsolete.filter((token) => normalized.includes(token)).map((token) => `obsolete product policy: ${token}`);
}

// Узкий контроль уже обнаруженного drift, не семантический анализ prose.
function validateFlowPolicy(relativePath, content) {
  const errors = [];
  const normalized = content.replace(/\s+/g, " ");
  if (sourceFlowPaths.includes(relativePath)) {
    const obsoleteActions = [
      "обнови `stage` всех шести product repos, вручную выполни `codebase_update`",
      "затем последовательно выполни ровно один `codebase_update`",
      "watcher останови best effort",
      "первым после успешной ручной индексации",
      'codebase_watch(action="stop"',
      "Продолжай только после `SYNC_AND_INDEX_CURRENT` для всех шести repos",
    ];
    for (const obsolete of obsoleteActions) {
      if (normalized.includes(obsolete)) errors.push(`устаревшее routine действие: ${obsolete}`);
    }
  }
  if (cadencePaths.includes(relativePath)) {
    if (!normalized.includes("60 секунд")) errors.push("нет ограничения интервала статусов в 60 секунд");
    if (/через 15[–-]20 минут/.test(normalized)) errors.push("устаревший интервал статусов 15–20 минут");
  }
  return errors;
}

const TASK_RUNNER_POLICY_PATHS = [
  "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
  ".agents/skills/slider-qa-loop/SKILL.md",
  "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md",
];

function validateTaskRunnerPolicy(relativePath, content) {
  if (!TASK_RUNNER_POLICY_PATHS.includes(relativePath)) return [];
  const required = ["context_gate_v1", "codex/qa-<task-id>",
    "run-slider-qa-task-tests.mjs", "reuse | extend | new"];
  return required.filter((marker) => !content.includes(marker))
    .map((marker) => `${relativePath}: нет task-runner gate ${marker}`);
}

const SKILLS_SECTION_START = "## Навыки (Skills)";
const SKILLS_ACTIVATION_PHRASE = "Активируй подходящие навыки в зависимости от задачи";

// Список навыков в AGENTS.md должен совпадать с каталогами навыков: иначе
// документ молча расходится с discovery-зеркалом и каноническим источником.
function validateSkillsList(agentsContent, skillNames) {
  const start = agentsContent.indexOf(SKILLS_SECTION_START);
  if (start === -1) {
    return ["AGENTS.md: нет раздела «Навыки (Skills)»"];
  }
  // Раздел заканчивается следующим заголовком второго уровня.
  const nextHeading = agentsContent.indexOf("\n## ", start + SKILLS_SECTION_START.length);
  const section = agentsContent.slice(start, nextHeading === -1 ? undefined : nextHeading);
  const errors = [];
  if (!section.includes(SKILLS_ACTIVATION_PHRASE)) {
    errors.push("AGENTS.md: нет требования активировать подходящие навыки");
  }
  const listed = new Set(
    [...section.matchAll(/^\|\s*`([a-z0-9-]+)`\s*\|/gm)].map((match) => match[1]),
  );
  for (const name of [...skillNames].sort()) {
    if (!listed.has(name)) {
      errors.push(`AGENTS.md: навык ${name} не указан в списке`);
    }
  }
  for (const name of [...listed].sort()) {
    if (!skillNames.has(name)) {
      errors.push(`AGENTS.md: навык ${name} отсутствует в каталогах навыков`);
    }
  }
  // Прозу тоже проверяем: ссылка вида «навык `x`» обходит таблицу и раньше
  // требовала навыка, которого нет ни в репозитории, ни у другого клиента.
  for (const match of agentsContent.matchAll(/([^\n]*навык[а-яё]*\s+`([a-z0-9-]+)`[^\n]*)/gi)) {
    const [, sentence, name] = match;
    if (skillNames.has(name)) {
      continue;
    }
    if (/если клиент|клиентск|если доступен/i.test(sentence)) {
      continue;
    }
    errors.push(`AGENTS.md: навык ${name} упомянут в тексте, но отсутствует в каталогах навыков`);
  }
  return errors;
}

// Progressive disclosure: контракт skill может жить в references/, которые
// агент обязан прочитать по указателю из SKILL.md. Проверка контракта должна
// видеть тот же текст, что и агент, иначе вынос деталей ломает гейт.
function readSkillContent(absolutePath) {
  let content = fs.readFileSync(absolutePath, "utf8");
  if (path.basename(absolutePath) !== "SKILL.md") return content;
  const referencesRoot = path.join(path.dirname(absolutePath), "references");
  if (!fs.existsSync(referencesRoot)) return content;
  const entries = fs.readdirSync(referencesRoot, { withFileTypes: true })
    .sort((left, right) => left.name.localeCompare(right.name));
  for (const entry of entries) {
    if (entry.isFile() && entry.name.endsWith(".md")) {
      content += `\n${fs.readFileSync(path.join(referencesRoot, entry.name), "utf8")}`;
    }
  }
  return content;
}

function validateQaWikiPolicy(content) {
  return ["Внешняя Яндекс Вики аналитика имеет приоритет над QA-вики", "ORACLE_GAP",
    "После исследования, тестирования и явной приёмки задачи", "docs/onboarding/functionality.md",
    "При доставке каждой принятой задачи", "ссылки на проверенные сценарии", "slider-qa-docs/main", "non-current"]
    .filter((token) => !content.includes(token)).map((token) => `QA-вики: отсутствует ${token}`);
}

function main() {
const root = path.resolve(__dirname, "..");
const requiredFiles = {
  "agents/slider-ai-qa/skills/context-engineering/SKILL.md": [
    "WAITING_INDEX_FRESHNESS",
    "local_head == indexed_source_sha",
    "../graphify-first/SKILL.md",
    "QA_RUN_PREPARATION",
    "resolve-slider-autotests-path.sh",
    "context_gate_v1",
    "BLOCKED_CONTEXT_GATE",
    "фактическим tool receipts",
  ],
  "agents/slider-ai-qa/skills/graphify-first/SKILL.md": [
    "Graphify First", "project_path", "graph_stats", "query_graph",
    "context_gate_v1", "fallback_reason", "Типичные ошибки",
    "--ensure <имя-репозитория>", "FALLBACK_REQUIRED", "refresh-failed",
  ],
  "agents/slider-ai-qa/references/knowledge-promotion-contract.md": [
    "task evidence → knowledge observation",
    "methodology_gap",
    "product_specific",
    "PROMOTED требует",
    "regression_evidence",
  ],
  "agents/slider-ai-qa/skills/skill-review-loop/SKILL.md": [
    "knowledge-promotion-contract.md",
    "recurrence_key",
    "Product-specific truth",
    "PROMOTED",
  ],
  "agents/slider-ai-qa/prompts/coordinated-qa-pilot.md": [
    "context_gate_v1",
    "hash-bound receipts/evidence",
    "BLOCKED_CONTEXT_GATE",
    "query_intent",
    "relation_receipts",
    "get_neighbors",
    "SKIP(reason)",
  ],
  "agents/slider-ai-qa/roles/analyst.md": [
    "context_gate_v1",
    "tool receipts",
    "BLOCKED_CONTEXT_GATE",
  ],
  "agents/slider-ai-qa/roles/tester.md": [
    "context_gate_v1",
    "tool receipts",
    "BLOCKED_CONTEXT_GATE",
  ],
  "agents/slider-ai-qa/roles/reviewer.md": [
    "observation_channels",
    "Для pre-runtime review PLANNED допустим",
    "context_gate_v1",
    "tool receipts",
    "BLOCKED_CONTEXT_GATE",
  ],
  "agents/slider-ai-qa/skills/slider-qa-design-flow/SKILL.md": [
    "Controller обеспечивает подготовку и review test design",
    "отдельный Runtime",
    "product runtime остаётся",
    "$slider-test-design",
    "APPROVE DESIGN",
    "APPROVED_PENDING_PUBLICATION",
    ".reports/design/<task-id>/",
    "product runtime разрешён только как bounded characterization",
    "methodology_selection:",
    "selected_knowledge_ids:",
    "rejected_knowledge_ids:",
    "один объединённый запрос",
    "graphify-first",
    "context_gate_v1",
    "typed scoped",
    "отдельной инфраструктурной команды",
    "change_analysis_basis",
    "task ID сам по себе не attribution",
    "Graphify не заменяет exact Git diff",
    "expected product result",
    "доказанного независимого invariant/read-back",
    "QA_RUN_PREPARATION",
    "До source analysis",
    "scripts/yandex_wiki_read.py --mode resolve",
    "wiki:read",
    "без автоматического",
    "BITRIX_REQUIREMENT",
    "YANDEX_WIKI_REQUIREMENT",
    "FIGMA_DESIGN",
    "resolve-slider-autotests-path.sh",
    "Test Designer не запускает",
    "$slider-runtime-characterization",
    "runtime_characterization: AUTO",
    "Исполняемый pytest node",
    "methodology_criteria_applied",
    "unclassified_scenarios:",
    "постоянного pytest node",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/references/methodology-knowledge-contract.md": [
    "Методология не является product oracle",
    "5–8 candidate",
    "context_channel: graphify|direct-fallback",
    "artifact: qa-methodology-knowledge",
    "query_count:",
    "fallback_reason:",
    "fallback_reason",
    "Точное чтение cards",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/references/powerpoint-reference-contract.md": [
    "artifact: powerpoint-reference-knowledge",
    "один объединённый запрос",
    "Максимум один дополнительный запрос",
    "Аналоговая реализация никогда не является PowerPoint oracle",
    "parity_status: UNKNOWN|CANDIDATE",
    "PptxGenJS",
    "Проверь точные cards и provenance",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/SKILL.md": [
    "exact-content verification",
    "fallback_reason",
    "resolve-slider-autotests-path.sh",
    "не запускает и не изменяет framework",
    "references/powerpoint-reference-contract.md",
    "artifact `powerpoint-reference-knowledge`",
    "UNKNOWN|CANDIDATE",
    "не смешивается с reference selection",
    "figma_evidence_v1",
    "semantic test как visual automation",
    "figma:figma-design-to-code",
    "figma:figma-use",
    "slider_figma_get_node",
    "ACTIONABLE_REQUIREMENT",
    "HEADER",
    "MEDIA_SCENARIO",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/references/figma-visual-oracle-contract.md": [
    "figma_source_export",
    "reviewed_browser_baseline",
    "runtime_actual_and_diff",
    "figma_evidence_v1",
    "visual_automated:",
    "current_acceptance_run",
    "historical_invalid_runs",
    "`INCOMPLETE`",
  ],
  "agents/slider-ai-qa/skills/slider-qa-design-flow/references/manual-test-case-contract.md": [
    "design-manifest.yaml",
    "manual-test-cases.md",
    "candidate_revision",
    "candidate_hash",
    "result_criteria",
    "steps:",
    "step:",
    "action:",
    "expected_result:",
    "evidence:",
    "executable_scenario:",
    "BUG_REPRODUCER",
    "непроверенные не выдаются за PASS",
  ],
  "agents/slider-ai-qa/skills/slider-runtime-characterization/SKILL.md": [
    "Playwright выполняет только пользовательские действия",
    "CDP",
    "test_runtime_characterization.py",
    "scripts.runtime_probe_runner",
    "REGRESSION_CANDIDATE",
    "BUG_REPRODUCER",
    "CHARACTERIZATION_ONLY",
    "TESTABILITY_GAP",
    "PROBE_FAILURE",
    "unclassified_scenarios == 0",
    "product_verdict: NOT_ISSUED",
    "resolve-slider-autotests-path.sh",
    "не позднее 60 минут",
    "3–5 наиболее рискованных",
  ],
  "agents/slider-ai-qa/skills/slider-runtime-characterization/references/runtime-characterization-contract.md": [
    "case_id",
    "candidate_revision",
    "candidate_hash",
    "user_visible: required",
    "independent_readback",
    "CDP listener",
    "REGRESSION_CANDIDATE",
    "BUG_REPRODUCER",
  ],
  "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md": [
    "observation_channels",
    "evidence_refs текущего basis",
    "unclassified_scenarios: 0",
    "Self-tests не являются product evidence",
    "MUTATION_APPROVAL",
    "READINESS",
    "TEST DESIGN",
    "PRODUCT RUNTIME",
    "VERDICT + DELTA",
    "scripts/bitrix-iab-auth.mjs",
    "scripts/bitrix-task-read.py",
    "HTTP API reader",
    "scripts/yandex_wiki_read.py --mode readiness",
    "wiki:read",
    "без браузерного",
    "YANDEX_WIKI_REQUIREMENT",
    "FIGMA_DESIGN",
    "figma:figma-design-to-code",
    "figma:figma-use",
    "slider_figma_get_node",
    "figma_evidence_v1",
    "semantic coverage не заменяет visual automation",
    "current_acceptance_run",
    "INCOMPLETE",
    "Отсутствие текущей IAB/Playwright-сессии не blocker",
    "`CONNECTIVITY`, `AUTH` или `INCOMPLETE_CONTEXT`",
    "graphify-first/SKILL.md",
    "change_analysis_basis",
    "QA_RUN_PREPARATION",
    "После готовности контекста",
    "context-review",
    "не повторять для каждой карточки",
    "stage_merge_confirmation: CONFIRMED",
    "WAITING_STAGE_MERGE",
    "требование → white-box → предварительный test design → исследование UI →",
    "уточнение сценариев → автотесты → verdict",
    "hypothesis_ledger",
    "falsification_signal",
    "PRODUCT_BUG",
    "xfail(strict=True, raises=TypedDefect)",
    "FUNCTIONAL_PASS",
    "READY_FOR_MERGE",
    "Непосредственно перед передачей MR пользователю для слияния",
    "при `COMPLETED` и закреплённом вердикте `READY_FOR_MERGE`",
    "При подтверждённом дефекте генерации сохрани одну обезличенную тестовую презентацию до завершения доработки.",
    "До регистрации дефекта генерации исключи ошибки подготовки данных, сценария и автоматизации",
    "останови передачу",
    "FAIL/BLOCKED/REWORK_REQUIRED",
    "non-current coverage",
    "slider-qa-task-state.md",
    "единственным writer",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-design.md": [
    "$slider-qa-design-flow",
    "action: draft | revise | publish",
    "ровно одна задача",
    "runtime_characterization: AUTO",
    "Без разрешённого testing",
    "отдельном разрешении testing",
    "Actual анализируй по уже",
    "выбранным methodology cards",
    "$slider-runtime-characterization",
    "skills/slider-qa-design-flow/SKILL.md",
    "QA_RUN_PREPARATION",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-runtime-characterization.md": [
    "$slider-runtime-characterization",
    "candidate_revision:",
    "candidate_hash:",
    "deployment_evidence: AUTO",
    "обязательные исполняемые pytest",
    "primary_layer",
    "Product verdict не назначай",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/SKILL.md": [
    "До генерации сверь с оригиналом текст, форматирование и переносы строк.",
    "Воспроизведи способ ввода из ТЗ.",
    "Дополнительные сценарии проверяй отдельно от исходного обращения.",
    "references/frontend-interaction-and-rendering.md",
    "primary_layer: unit|component|api|ui|e2e",
    "execution: automated|manual",
    "references/test-pyramid-layer-contract.md",
    "existing_coverage:",
    "defect_regressions:",
    "unreachable_critical_actions:",
    "$slider-runtime-characterization",
    "executable_scenario:",
    "figma_evidence_v1",
    "semantic test как visual automation",
    "превращаются в постоянные автотесты",
    "санитизации",
    "TESTABILITY_GAP",
    "блокирующий приёмку",
  ],
  "agents/slider-ai-qa/skills/slider-ui-testing/SKILL.md": [
    "manual-only не является финальным статусом",
  ],
  "agents/slider-ai-qa/skills/qa-task-completion-validator/SKILL.md": [
    "нет постоянного автотеста",
  ],
  "agents/slider-ai-qa/skills/slider-test-design/references/frontend-interaction-and-rendering.md": [
    "FE-PRESSURE-27696",
    "FE-PRESSURE-24182",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md": [
    "context-review",
    "context_review",
    "delta-review",
    "observation_channels",
    "каждый USED имеет evidence_refs текущего basis",
    "$slider-qa-loop",
    "stage_merge_confirmation: CONFIRMED",
    "WAITING_STAGE_MERGE",
    "automation_approval: IMPLEMENT",
    "требование → white-box → предварительный test design → исследование UI",
    "hypothesis_ledger",
    "falsification_signal",
    "PRODUCT_BUG",
    "xfail(strict=True, raises=TypedDefect)",
    "FUNCTIONAL_PASS",
    "READY_FOR_MERGE",
    "knowledge_retrieval_v1",
    "knowledge_delta_v2",
    "figma_evidence_v1",
    "current_acceptance_run",
    "historical_invalid_runs",
    "INCOMPLETE",
    "INTAKE_READY → ORACLE_READY",
    "5–10 атомарных требований",
    "concurrency smoke",
    "60 секунд",
  ],
  "agents/slider-ai-qa/references/slider-qa-task-state.md": [
    "schema_version: 5",
    "coordination_plan:",
    "independent-reviewer",
    "READY_FOR_TESTING_AFTER_DEPLOY",
    "INTAKE_READY",
    "FIRST_RUNTIME_EVIDENCE",
    "AGGREGATE_READY",
    "kind: HEADER",
    "PRODUCT_BUG",
    "current: true",
    "valid: true",
    "BLOCKED_MERGE_CONFLICT",
    "stage_regression",
    "ACTIVE",
    "PAUSED",
  ],
  "configs/schemas/slider-qa-task-state.schema.json": [
    "slider-qa-task-state.schema.json",
    "oracle_decisions",
    "concurrency_smoke",
    "aggregate",
  ],
  "scripts/validate-slider-qa-task-state.mjs": [
    "SLIDER QA TASK STATE INVALID",
    "aggregate требует PASS concurrency smoke",
    "разрешён ровно один current aggregate",
    "finding",
    "confirmed oracle",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-stage-coverage-audit.md": [
    "mode: stage-coverage-audit",
    "QA_RUN_PREPARATION",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-verified-audit.md": [
    "mode: verified-audit",
    "QA_RUN_PREPARATION",
  ],
  "agents/slider-ai-qa/prompts/slider-qa-released-sync.md": [
    "mode: released-sync",
    "QA_RUN_PREPARATION",
  ],
  "agents/slider-ai-qa/README.md": ["QA-LAUNCH.md", "внутренние профили", "prompts/slider-qa-task-full-cycle.md"],
  "README.md": [
    "agents/slider-ai-qa/prompts/slider-qa-runtime-characterization.md",
    "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md",
  ],
};

const forbiddenReferences = [
  "scripts/qa_orchestrator",
  "qa-orchestrator-agent-routes",
  "targeted-run-manifest",
  "targeted-feature-qa.md",
  "task-isolated-qa-batch.md",
  "editor-build-safe.sh",
  "editor-build-resource-gate.md",
  "EDITOR BUILD RESOURCE BLOCKED",
];

function fail(message) {
  console.error(`AGENT PROMPT CHECK: FAIL — ${message}`);
  process.exitCode = 1;
}

function checkSliderDiagramIntegrationContract() {
  const requiredSliderDiagramFiles = [
    "agents/slider-diagram-autotests/README.md",
    "agents/slider-diagram-autotests/feature-audit-loop.md",
    "agents/slider-diagram-autotests/prompts/feature-audit-loop.md",
    "docs/slider-diagram-autotests/README.md",
    "docs/slider-diagram-autotests/workspace-map.md",
    "docs/slider-diagram-autotests/qa-process.md",
    "docs/slider-diagram-autotests/windows-pilot.md",
    "docs/slider-diagram-autotests/windows-pilot-result.example.yaml",
    "docs/slider-diagram-autotests/windows-local-setup.md",
    "docs/slider-diagram-autotests/feature-audit-process.md",
    "configs/codex-hooks.slider-diagram.json",
    "configs/hosts/slider-diagram.windows.example.json",
    "scripts/codex-hooks/Invoke-CodexHook.ps1",
    "scripts/codex-hooks/README.md",
    "scripts/codex-hooks/lib/config.js",
    "scripts/codex-hooks/lib/git.js",
    "scripts/codex-hooks/lib/path-policy.js",
    "scripts/codex-hooks/lib/report.js",
    "scripts/codex-hooks/run-codex-hook.js",
    "scripts/sync-gitlab-credential.ps1",
    "scripts/tests/codex-hooks/config.test.js",
    "scripts/tests/codex-hooks/git.test.js",
    "scripts/tests/codex-hooks/path-policy.test.js",
    "scripts/tests/codex-hooks/report.test.js",
  ];

  for (const relativePath of requiredSliderDiagramFiles) {
    if (!fs.existsSync(path.join(root, relativePath))) {
      fail(`не найден ${relativePath}`);
    }
  }

  const agents = fs.readFileSync(path.join(root, "AGENTS.md"), "utf8");
  for (const marker of [
    "slider-ai",
    "slider-diagram",
    "SCOPE_CLARIFICATION_REQUIRED",
    "project-specific write boundaries",
  ]) {
    if (!agents.includes(marker)) {
      fail(`AGENTS.md не содержит project route: ${marker}`);
    }
  }

  const readme = fs.readFileSync(path.join(root, "README.md"), "utf8");
  for (const marker of [
    "agents/slider-ai-qa/",
    "agents/slider-diagram-autotests/",
  ]) {
    if (!readme.includes(marker)) {
      fail(`README.md не содержит project entrypoint: ${marker}`);
    }
  }

  const gitignore = fs.readFileSync(path.join(root, ".gitignore"), "utf8");
  const localHookIgnores = gitignore
    .split(/\r?\n/)
    .filter((line) => line === ".codex-hook-local/");
  if (localHookIgnores.length !== 1) {
    fail(".gitignore должен содержать .codex-hook-local/ ровно один раз");
  }
  const localCodexIgnores = gitignore
    .split(/\r?\n/)
    .filter((line) => line === ".codex/");
  if (localCodexIgnores.length !== 1) {
    fail(".gitignore должен содержать .codex/ ровно один раз");
  }

  const windowsPilot = fs.readFileSync(
    path.join(root, "docs/slider-diagram-autotests/windows-pilot.md"),
    "utf8",
  );
  for (const marker of [
    '$RemoteName = "origin"',
    "git remote get-url $RemoteName",
    "gitlab.example.internal",
    "git check-ignore -q .codex/config.toml",
    "git status --short --untracked-files=all",
    "WINDOWS_WORKTREE_DIRTY_BLOCKED",
  ]) {
    if (!windowsPilot.includes(marker)) {
      fail(`Windows pilot не содержит marker: ${marker}`);
    }
  }

  const windowsPilotResult = fs.readFileSync(
    path.join(
      root,
      "docs/slider-diagram-autotests/windows-pilot-result.example.yaml",
    ),
    "utf8",
  );
  for (const marker of [
    "remote_alias:",
    "remote_host_verified:",
    "local_codex_config:",
  ]) {
    if (!windowsPilotResult.includes(marker)) {
      fail(`Windows pilot result не содержит marker: ${marker}`);
    }
  }

  const operationalWindowsResult =
    ".reports/slider-diagram/windows-pilot/result.yaml";
  const trackedResult = spawnSync(
    "git",
    ["ls-files", "--error-unmatch", operationalWindowsResult],
    { cwd: root, encoding: "utf8" },
  );
  if (trackedResult.status === 0) {
    fail(`${operationalWindowsResult} не должен быть tracked`);
  }
  const ignoredResult = spawnSync(
    "git",
    ["check-ignore", "-q", operationalWindowsResult],
    { cwd: root, encoding: "utf8" },
  );
  if (ignoredResult.status !== 0) {
    fail(`${operationalWindowsResult} должен быть ignored`);
  }

  const agentLayer = fs.readFileSync(
    path.join(root, "scripts/check-agent-layer.sh"),
    "utf8",
  );
  const hookWaves = agentLayer.match(
    /node --test scripts\/tests\/codex-hooks\/\*\.test\.js/g,
  ) || [];
  if (hookWaves.length !== 1) {
    fail("check-agent-layer.sh должен запускать ровно одну SliderDiagram hook wave");
  }

  const operationalFiles = [
    "AGENTS.md",
    "README.md",
    "agents/slider-diagram-autotests/README.md",
    "agents/slider-diagram-autotests/feature-audit-loop.md",
    "agents/slider-diagram-autotests/prompts/feature-audit-loop.md",
    "docs/slider-diagram-autotests/README.md",
    "docs/slider-diagram-autotests/workspace-map.md",
    "docs/slider-diagram-autotests/qa-process.md",
    "docs/slider-diagram-autotests/windows-pilot.md",
    "docs/slider-diagram-autotests/windows-pilot-result.example.yaml",
    "docs/slider-diagram-autotests/windows-local-setup.md",
    "docs/slider-diagram-autotests/feature-audit-process.md",
    "configs/codex-hooks.slider-diagram.json",
    "configs/hosts/slider-diagram.windows.example.json",
    "scripts/check-agent-layer.sh",
    "scripts/check-agent-prompt-regression.js",
    "scripts/codex-hooks/Invoke-CodexHook.ps1",
    "scripts/codex-hooks/README.md",
    "scripts/codex-hooks/run-codex-hook.js",
    "scripts/codex-hooks/lib/config.js",
    "scripts/codex-hooks/lib/git.js",
    "scripts/codex-hooks/lib/path-policy.js",
    "scripts/codex-hooks/lib/report.js",
    "scripts/sync-gitlab-credential.ps1",
    "scripts/tests/codex-hooks/config.test.js",
    "scripts/tests/codex-hooks/git.test.js",
    "scripts/tests/codex-hooks/path-policy.test.js",
    "scripts/tests/codex-hooks/report.test.js",
  ];
  const forbiddenOperationalPatterns = [
    {
      pattern: /C:\\Users\\User/i,
      message: "содержит hard-coded Windows home",
    },
    {
      pattern: /\/Users\/formacepht\/slider\/api-tests/,
      message: "возвращает operational api-tests path",
    },
    {
      pattern: /docs\/slider-diagram-autotests\/feature-audit-status\.csv/,
      message: "возвращает tracked feature-audit tracker",
    },
    {
      pattern: /docs\/slider-diagram-autotests\/reports\//,
      message: "возвращает tracked feature-audit reports",
    },
  ];
  const mainChartsNegativeGuardFiles = new Set([
    "configs/codex-hooks.slider-diagram.json",
    "scripts/check-agent-prompt-regression.js",
    "scripts/tests/codex-hooks/config.test.js",
    "scripts/tests/codex-hooks/git.test.js",
    "scripts/tests/codex-hooks/path-policy.test.js",
    "scripts/tests/codex-hooks/report.test.js",
  ]);
  if (operationalFiles.some((relativePath) => relativePath.startsWith(".codex/"))) {
    fail("operational forbidden scan не должен читать .codex/");
  }

  for (const relativePath of operationalFiles) {
    const absolutePath = path.join(root, relativePath);
    if (!fs.existsSync(absolutePath) || !fs.statSync(absolutePath).isFile()) {
      continue;
    }
    const content = fs.readFileSync(absolutePath, "utf8");
    for (const { pattern, message } of forbiddenOperationalPatterns) {
      if (pattern.test(content)) {
        fail(`${relativePath} ${message}`);
      }
    }
    if (
      content.includes("main-charts")
      && !mainChartsNegativeGuardFiles.has(relativePath)
    ) {
      fail(`${relativePath} содержит operational main-charts requirement`);
    }
  }
}

for (const [relativePath, tokens] of Object.entries(requiredFiles)) {
  const absolutePath = path.join(root, relativePath);
  if (!fs.existsSync(absolutePath)) {
    fail(`не найден ${relativePath}`);
    continue;
  }
  const content = readSkillContent(absolutePath);
  for (const token of tokens) {
    if (!content.includes(token)) {
      fail(`${relativePath} не содержит обязательный контракт: ${token}`);
    }
  }
}

const staleWorkflowRules = [
  "одним QA Designer/Operator",
  "Работать одним оператором",
  "один `QA Operator`",
  "Не создавай Supervisor, workers",
  "Для изменений используй отдельные feature branches",
  "только в отдельной branch/worktree от `develop`",
  "создай или подтверди отдельную branch/worktree",
  "Один Test Designer",
  "Supervisor, workers, verifier и subagents не создаются",
  "выполняется тем же Test Designer",
  "не создана безопасная ветка",
  "OpenCode допускается только как необязательный",
  "Ограниченные модели OpenCode могут временно выполнять",
];

function collectActiveAgentFiles(directory) {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const absolutePath = path.join(directory, entry.name);
    if (entry.isDirectory()) return collectActiveAgentFiles(absolutePath);
    return entry.isFile() && /\.(md|yaml|yml|json)$/.test(entry.name)
      ? [absolutePath]
      : [];
  });
}

for (const absolutePath of collectActiveAgentFiles(
  path.join(root, "agents/slider-ai-qa"),
)) {
  const relativePath = path.relative(root, absolutePath);
  const content = fs.readFileSync(absolutePath, "utf8");
  for (const staleRule of staleWorkflowRules) {
    if (content.includes(staleRule)) {
      fail(`${relativePath} содержит устаревшее workflow-правило: ${staleRule}`);
    }
  }
}

const qaLoopPath = path.join(
  root,
  "agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md",
);
const qaLoop = fs.readFileSync(qaLoopPath, "utf8");
for (const relativePath of TASK_RUNNER_POLICY_PATHS) {
  const content = readSkillContent(path.join(root, relativePath));
  for (const error of validateTaskRunnerPolicy(relativePath, content)) fail(error);
}
if (qaLoop.includes("slider-qa-design-flow")) {
  fail("slider-qa-loop не должен маршрутизировать manual-only Design Flow");
}
if (qaLoop.includes("qa-methodology-knowledge")) {
  fail("slider-qa-loop не должен автоматически загружать methodology knowledge");
}

function requireOrderedMarkers(content, markers, label) {
  let previousIndex = -1;
  for (const marker of markers) {
    const markerIndex = content.indexOf(marker);
    if (markerIndex === -1) {
      fail(`${label} не содержит структурный маркер: ${marker}`);
      return;
    }
    if (markerIndex <= previousIndex) {
      fail(`${label} нарушает порядок фаз около маркера: ${marker}`);
      return;
    }
    previousIndex = markerIndex;
  }
}

requireOrderedMarkers(
  qaLoop,
  [
    "## Входное условие: подготовка пользователя",
    "## Фаза 0. QA_RUN_PREPARATION",
    "## Фаза 1. READINESS",
    "## Фаза 2. МОДЕЛЬ ПОВЕДЕНИЯ + НАБЛЮДЕНИЕ + ГИПОТЕЗА + TEST DESIGN",
    "## Фаза 3. PRODUCT RUNTIME",
    "## Фаза 4. VERDICT + DELTA",
  ],
  "slider-qa-loop",
);

const fullCyclePromptPath = path.join(
  root,
  "agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md",
);
const fullCyclePrompt = fs.readFileSync(fullCyclePromptPath, "utf8");
requireOrderedMarkers(
  fullCyclePrompt,
  [
    "## 0. Подготовка source snapshot",
    "## 1. Полный контекст задачи",
    "## 2. Модель реализации и поведения",
    "## 3. Раннее наблюдение runtime",
    "## 4. Гипотезы",
    "## 5. Test design",
    "## 6. Контролируемые эксперименты",
    "## 7. Permanent automation",
    "## 8. Verdict и delivery",
  ],
  "slider-qa-task-full-cycle",
);

const manualCaseContractPath = path.join(
  root,
  "agents/slider-ai-qa/skills/slider-qa-design-flow/references/manual-test-case-contract.md",
);
const manualCaseContract = fs.readFileSync(manualCaseContractPath, "utf8");
if (manualCaseContract.includes("expected_results:")) {
  fail("manual test case contract не должен разделять steps и expected_results");
}

for (const relativePath of FLOW_POLICY_PATHS) {
  const content = readSkillContent(path.join(root, relativePath));
  for (const error of validateFlowPolicy(relativePath, content)) {
    fail(`${relativePath}: ${error}`);
  }
}

const routerPath = path.join(root, "configs/codex-skill-router.directions.json");
const router = JSON.parse(fs.readFileSync(routerPath, "utf8"));
const designDirection = router.directions.find(({ id }) => id === "qa-design");
const designDiscoveryPath = path.join(
  root,
  ".agents/skills/slider-qa-design-flow",
);
const designSkillPath = path.join(
  root,
  "agents/slider-ai-qa/skills/slider-qa-design-flow",
);

if (!designDirection) {
  fail("router не содержит qa-design");
} else {
  const skills = designDirection.skills.map(({ skill }) => skill);
  if (skills.length !== 0 || designDirection.explicit_invocation_required !== true) {
    fail("qa-design должен оставаться справочным направлением без автоподсказки навыка");
  }
}
let designDiscoveryExact = false;
if (
  fs.existsSync(designDiscoveryPath)
  && fs.lstatSync(designDiscoveryPath).isDirectory()
  && !fs.lstatSync(designDiscoveryPath).isSymbolicLink()
) {
  designDiscoveryExact = compareSkillDirectory(
    designSkillPath,
    designDiscoveryPath,
  ).ok;
}
if (!designDiscoveryExact) {
  fail(
    "discovery mirror slider-qa-design-flow должен быть real directory "
      + "с exact canonical manifest и содержимым",
  );
}

// Справочник должен быть достижим из canonical и discovery skills и сохранять
// все шесть закреплённых первоисточников, а не только упоминание библиотеки.
for (const skillsRoot of ["agents/slider-ai-qa/skills", ".agents/skills"]) {
  const referencePath = path.join(root, skillsRoot,
    "slider-runtime-characterization/references/react-query-reference.md");
  for (const skill of ["context-engineering", "slider-ui-testing", "slider-runtime-characterization", "slider-qa-loop"]) {
    const entryPath = path.join(root, skillsRoot, skill, "SKILL.md");
    const entry = fs.readFileSync(entryPath, "utf8");
    const links = [...entry.matchAll(/\]\(([^)#]+react-query-reference\.md)(?:#[^)]*)?\)/g)];
    if (links.length !== 1 || path.resolve(path.dirname(entryPath), links[0][1]) !== referencePath) {
      fail(`${entryPath}: справочник React Query недостижим или продублирован`);
    }
  }
  const reference = fs.existsSync(referencePath) ? fs.readFileSync(referencePath, "utf8") : "";
  const sources = [...reference.matchAll(/https:\/\/unpkg\.com\/@suspensive\/react-query-5@3\.21\.3\/skills\/([^\s)]+\/SKILL\.md)/g)]
    .map((match) => match[1]).sort();
  const expected = ["react-query/SKILL.md", "react-query/declarative-queries/SKILL.md",
    "react-query/mutations/SKILL.md", "react-query/prefetching/SKILL.md",
    "react-query/ssr-hydration/SKILL.md", "compositions/suspensive-react/SKILL.md"].sort();
  if (JSON.stringify(sources) !== JSON.stringify(expected)) {
    fail(`${referencePath}: нужны ровно шесть закреплённых upstream SKILL.md`);
  }
}

for (const entry of ["prompts/slider-qa-task-full-cycle.md", "roles/reviewer.md"]) {
  const entryPath = path.join(root, "agents/slider-ai-qa", entry);
  const content = fs.readFileSync(entryPath, "utf8");
  const links = [...content.matchAll(/\]\(([^)#]+react-query-reference\.md)(?:#([^)]*))?\)/g)];
  const target = path.join(root, "agents/slider-ai-qa/skills/slider-runtime-characterization/references/react-query-reference.md");
  if (links.length !== 1 || path.resolve(path.dirname(entryPath), links[0][1]) !== target
      || links[0][2] !== "выбор-и-учёт-диагностических-каналов") {
    fail(`${entry}: полный цикл должен ссылаться на единый контракт каналов`);
  }
}

const scanRoots = ["agents/slider-ai-qa", "docs/slider-ai/slider-autotests"];
const deprecatedIdentityAllowed = new Set([
  "docs/slider-ai/slider-autotests/qa/memory/entries.jsonl",
]);
const uiDirection = router.directions.find((direction) => direction.id === "ui-qa");
if (!uiDirection?.skills?.some(({ skill }) => skill === "slider-test-design")) {
  fail("ui-qa router не подключает slider-test-design");
}
for (const scanRoot of scanRoots) {
  const pending = [path.join(root, scanRoot)];
  while (pending.length) {
    const current = pending.pop();
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const absolutePath = path.join(current, entry.name);
      if (entry.isDirectory()) {
        pending.push(absolutePath);
        continue;
      }
      if (!entry.isFile() || !/\.(md|json|ya?ml)$/.test(entry.name)) continue;
      const content = fs.readFileSync(absolutePath, "utf8");
      const relativePath = path.relative(root, absolutePath);
      if (
        content.includes("api-tests")
        && !deprecatedIdentityAllowed.has(relativePath)
      ) {
        fail(`${relativePath} содержит deprecated identity api-tests`);
      }
      for (const token of forbiddenReferences) {
        if (content.includes(token)) {
          fail(`${path.relative(root, absolutePath)} содержит устаревшую ссылку: ${token}`);
        }
      }
    }
  }
}

for (const relativePath of COMPLETION_POLICY_PATHS) {
  for (const error of validateCompletionPolicy(readSkillContent(path.join(root, relativePath)))) fail(`${relativePath}: ${error}`);
}
for (const relativePath of [...COMPLETION_POLICY_PATHS, "agents/slider-ai-qa/references/qa-batch-contract.md"]) {
  for (const error of validateProductBranchPolicy(fs.readFileSync(path.join(root, relativePath), "utf8"))) fail(`${relativePath}: ${error}`);
}

// Общие правила QA-вики обязаны оставаться доступны из рабочих навыков.
const wikiPolicy = fs.readFileSync(path.join(root, "docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md"), "utf8");
for (const error of validateQaWikiPolicy(wikiPolicy)) fail(error);
for (const relative of ["agents/slider-ai-qa/skills/sdet-reverse-engineering-docs/SKILL.md",
  "agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md"]) {
  if (!fs.readFileSync(path.join(root, relative), "utf8").includes("qa-docs-ownership-policy.md")) {
    fail(`QA-вики: ${relative} не ссылается на канон публикации`);
  }
}
const wikiDeliveryPath = "agents/slider-ai-qa/skills/slider-qa-loop/references/phases.md";
const wikiDelivery = fs.readFileSync(path.join(root, wikiDeliveryPath), "utf8").split("## Обновление QA-вики по функциональности")[1] ?? "";
for (const token of ["При доставке каждой принятой задачи", "страницу", "docs/onboarding/functionality.md",
  "ссылки на проверенные сценарии", "файлы и якоря ссылок", "slider-qa-docs/main"]) {
  if (!wikiDelivery.includes(token)) fail(`QA-вики: ${wikiDeliveryPath} не закрепляет «${token}» в доставке`);
}

checkSliderDiagramIntegrationContract();

const skillsRoot = path.join(root, ".agents/skills");
const skillNames = new Set(
  fs
    .readdirSync(skillsRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name),
);
for (const error of validateSkillsList(
  fs.readFileSync(path.join(root, "AGENTS.md"), "utf8"),
  skillNames,
)) {
  fail(error);
}

if (!process.exitCode) {
  console.log("AGENT PROMPT CHECK: PASS");
}
}

module.exports = {
  validateQaWikiPolicy,
  COMPLETION_POLICY_PATHS,
  validateCompletionPolicy,
  validateProductBranchPolicy,
  FLOW_POLICY_PATHS,
  TASK_RUNNER_POLICY_PATHS,
  validateFlowPolicy,
  validateTaskRunnerPolicy,
  validateSkillsList,
  readSkillContent,
};
if (require.main === module) main();
