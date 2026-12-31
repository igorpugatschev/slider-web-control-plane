---
name: editor-assets-sdet
description: "Editor assets SDET: анализ Flask build artifacts, sourcemap/runtime evidence, unit oracle mapping, docs/tests/report цикл для Slider AI Editor. Используй этот навык, когда анализируешь build artifacts, sourcemap и runtime evidence Редактора или связываешь автотесты с unit oracle."
---

# Editor Assets SDET

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

## Назначение

`editor-assets-sdet` — самостоятельный execution skill для анализа текущих
артефактов Редактора из Flask `BUILD_OUT_DIR`:

```text
assets/source map/runtime evidence -> test basis -> test cases -> coverage
-> slider-autotests candidates/changes -> verification -> report
```

Это не developer review продуктового кода. Продуктовые source repos и Flask
output используются только как read-only evidence.

## Когда использовать

- После сборки Редактора в
  `/Volumes/SliderCS/slider/flask-slider-webeditor/frontend/editor-static/assets`.
- Когда изменились `index.css`, `index.js`, `index.js.map`, worker JS/map или
  похожие build artifacts Редактора.
- Когда нет стабильных UI-локаторов и нужно извлечь проверяемое поведение из
  sourcemap, runtime console, test-stand debug menu и unit-test oracle.
- Когда нужно обновить принятую командную QA-базу, test cases, coverage,
  automation
  backlog или `slider-autotests` проверки по задаче Редактора.

## Inputs

- `mode`: `scan-only`, `docs-sync`, `test-design`, `automation-update`,
  `full-editor-assets-sdet`.
- `task_id`: задача, ветка, commit или краткое имя проверки.
- `editor_url`: olddev URL открытого Редактора.
- `BUILD_OUT_DIR`: путь к Flask assets.
- `changed_files`: список файлов задачи или `AUTO`.

Если `changed_files=AUTO`, определить scope через:

```bash
git -C /Volumes/SliderCS/slider/flask-slider-webeditor status --short frontend/editor-static/assets
```

Не использовать `git add .` и не stage-ить Flask-файлы.

## Context Intelligence

До анализа прочитай `AGENTS.md`, `agents/slider-ai-qa/README.md`,
`skills/context-engineering/SKILL.md`, `skills/graphify-first/SKILL.md`,
`references/devtools-js-snippets.md`.

Порядок источников:

1. Graphify source-bound граф проверяемого candidate для связей и impact
   по graphify-first: SHA/content, query receipts и точное чтение.
2. Git/GitLab и точечное чтение для exact branch diff и содержимого artifacts;
   причина fallback должна быть зафиксирована.
3. Context7 для актуальных Playwright, pytest, sourcemap, browser/runtime API
   или MCP/Codex SDK при изменении tests/helpers/tooling. Иначе записать
   `Context7: SKIP(external docs not needed)`.
4. Olddev runtime evidence имеет приоритет над предположениями из bundle;
   product unit tests служат read-only свидетельством намерения реализации,
   а не независимым product oracle, и не редактируются.

Локальный Editor build без отдельного назначения не используется; merge в `stage`
выполняет пользователь. Freshness artifacts доказывается exact candidate SHA, Graphify SHA/content
freshness и runtime evidence. Не раскрывать cookies, tokens,
Authorization и персональные данные.

## Delivery branch для `slider-autotests`

Для task-specific изменений в режимах `automation-update` и
`full-editor-assets-sdet` используй ветку `codex/qa-<task-id>` в основном
каталоге проекта. Подготовка — `scripts/prepare-slider-autotests-task-branch.sh <task-id>`
из control-plane. Проверь состояние каталога из поля `worktree` вывода:

```bash
git -C "$SLIDER_AUTOTESTS_ROOT" status --short --branch
git -C "$SLIDER_AUTOTESTS_ROOT" branch --show-current
```

Зафиксируй полный branch contract:

```yaml
branch_gate:
  base_branch: <pre-change SHA текущей разрешённой ветки>
  slider_autotests_branch:
  branch_status: clean|dirty|blocked|not-needed
  approval_gate: pending|approved|rejected|not-needed
  merge_status: not-required|blocked|not-needed
  rework_diff_basis: <pre-change SHA>..HEAD|not-needed
```

Доставка в `main` — только после stage-regression и приёмки по AGENTS.
До применимого разрешения не выполняй delivery. Если задача возвращена
на доработку, повторную проверку начинай с `rework_diff_basis` к сохранённому
pre-change SHA. Для read-only режимов укажи
`slider_autotests_branch: not needed`.

## Tools

### asset-scanner

Цель: понять, какие build artifacts существуют, изменились и совпадают ли с
runtime olddev.

Собрать для каждого relevant file:

- relative path;
- exists/missing;
- byte size;
- sha256;
- mtime;
- source map hints;
- runtime URL;
- olddev status/size/hash, если доступно.

Классификация:

- `MATCH`: local Flask output совпадает с olddev runtime;
- `DEPLOY DRIFT`: local и runtime отличаются;
- `LOCAL ONLY`: есть локально, но не проверен на olddev;
- `MISSING`: expected file отсутствует;
- `OUT OF SCOPE`: файл не относится к текущей задаче.

### sourcemap-reader

Цель: восстановить test basis из `*.map`.

Для `index.js.map` извлечь:

- map metadata: `version`, `file`, `sources`, `sourcesContent`;
- top source groups;
- stores: `DebugStore`, `GlobalStateStore`, `LoadSlidesStore`, `SlideStore`,
  `ItemStore`, `GlobalSettingsStore` и похожие state owners;
- components: Header, Editor, Debug, Side menus, AI, templates;
- services/API modules;
- utility flows: copy/paste, drag/drop, table, image/media, export/preview,
  fonts/storage;
- console messages and source files;
- selectors/test ids and test-stand debug pages.

Для worker map извлечь:

- `onmessage`/`postMessage` contract;
- input/output payload shape;
- error paths;
- supported/unsupported image cases;
- caller modules in Editor.

Каждую находку записывать с confidence:

```text
confirmed-source | confirmed-runtime | inferred-high | inferred-medium | inferred-low
```

Если exact source недоступен или bundle закрывает нужную связь, прочитай
`references/artifact-recovery.md`: это условный резервный маршрут восстановления,
не обязательная установка декомпилятора при каждом анализе.

### runtime-console-prober

Цель: проверить, что source-map hypotheses проявляются или не ломаются в live
olddev runtime.

Использовать только reviewed snippets из
`references/devtools-js-snippets.md` или одноразовые probes после review.

Собрать:

- page health;
- console errors/warnings;
- window errors/unhandled rejections;
- network/resource failures;
- DOM invariants;
- available `data-testid`;
- test-stand-only debug menu availability and tabs;
- storage/font sync signals;
- safe flow observations.

Output обязательно redacted. Raw storage, cookies, JWT, emails, Authorization
headers и приватные ids не сохранять.

### unit-oracle-mapper

Цель: сопоставить unit-тесты разработчиков с независимым expected result.
Совпадение реализации с собственным тестом не доказывает продуктовую норму
и не заменяет QA runtime checks. При отсутствии нормы — ORACLE_GAP.

В `/Volumes/SliderCS/slider/slider-web-editor` найти:

- direct tests by filename;
- tests in same folder;
- imports of source modules;
- test config excludes/skips;
- scripts for targeted unit runs.

Output:

```text
source/module | unit test oracle | expected behavior | QA check | confidence
```

### qa-docs-synchronizer

Цель: синхронизировать принятую командную QA-базу.

Перед записью проверить ownership:

- `/Volumes/SliderCS/slider/slider-qa-docs/docs/test-cases/test-cases-and-data.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/functional-checklist.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/regression-checklist.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/onboarding/qa-docs-map.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/automation-backlog.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/gap-analysis.md`;
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/traceability/traceability-matrix.md`.

Обновлять владельца информации на месте. Новый документ создавать только если
существующие документы не подходят, и указать причину.

Каждая новая/обновленная проверка должна иметь:

- evidence source;
- preconditions;
- steps or API/UI action;
- expected result;
- test data;
- priority/risk;
- automation status;
- current coverage or gap.

### slider-autotests-runner

Цель: конвертировать проверяемые сценарии в `slider-autotests`, если режим и evidence
это требуют.

Перед изменением:

- docs gate пройден;
- expected result зафиксирован;
- side effects безопасны или есть cleanup;
- выбран уровень проверки: API, UI, MCP/DevTools, helper script, manual-only.

Минимальная verification: `git diff --check` на ветке задачи; task-specific
collection и runtime — только из control-plane через launcher:

```bash
node scripts/run-slider-qa-task-tests.mjs --task <ID> --owner <codex|opencode> \
  --worktree <корень-checkout> --evidence <JSON> -- ./.venv/bin/python -m pytest <target> -q
```

До первого запуска, включая collection, нужны context gate и source/deployed
SHA по AGENTS. Collection добавляет `--collect-only -q`, runtime — `-q` к
целевому pytest node. Если target неизвестен, сначала выясни его по inventory;
недостаток evidence запиши как gap, не обходи launcher прямым pytest.

### editor-assets-report-writer

Цель: оставить компактный report для QA решения.

Default path:

```text
.reports/editor-assets-audit/{YYYY-MM-DD}/executive-summary.md
```

Report sections:

1. Scope/mode.
2. Asset inventory and deploy match.
3. Source map intelligence.
4. Runtime findings.
5. Unit-test oracle.
6. Docs/test cases/coverage updates.
7. Test runs.
8. Manual-only gaps.
9. Automation backlog.
10. Risks/questions.
11. APPROVE/REJECT recommendation.
12. `docs_ownership_sync` и branch gate для `slider-autotests`.

## Mode Behavior

Режим выбирает состав работы, но не выдаёт разрешений. В context-review и
test-design runtime-console-prober не запускается; передай план в testing.
Runtime требует отдельно разрешённого testing и подтверждённого deploy.
Публикация в `slider-qa-docs` — только после приёмки и доставки автотестов в main.

### scan-only

Run:

- `asset-scanner`;
- `sourcemap-reader`;
- `runtime-console-prober`;
- `unit-oracle-mapper` summary;
- `editor-assets-report-writer`.

Do not modify docs/tests unless user explicitly asks.

### docs-sync

Run scan first, then:

- `qa-docs-synchronizer`;
- docs verification;
- report.

Do not modify `slider-autotests` tests.

### test-design

Run scan and docs ownership, then produce:

- test basis;
- test cases;
- test data;
- manual-only gaps;
- automation backlog.

No test implementation unless user switches to `automation-update`.

### automation-update

Run docs gate, then:

- update/add focused `slider-autotests` checks;
- targeted collection/runtime;
- report.

### full-editor-assets-sdet

Run all tools in order:

```text
asset-scanner -> sourcemap-reader -> runtime-console-prober
-> unit-oracle-mapper -> qa-docs-synchronizer -> slider-autotests-runner
-> editor-assets-report-writer
```

## Classification

Каждую проверку классифицировать:

- `automated-now`;
- `manual-now`;
- `console-probe`;
- `unit-oracle`;
- `candidate`;
- `blocked`;
- `noise`.

Release status:

- `PASS`;
- `PASS WITH GAPS`;
- `BLOCKED BY ENV`;
- `PRODUCT DECISION`;
- `FAIL`.

## Safety Rules

- Product repos read-only.
- No `git add .`.
- No Flask staging/commit unless user explicitly asks and selects files.
- No destructive git commands.
- Source discovery — только graphify-first с typed fallback.
- No local Editor build without explicit route; analyze exact approved candidate.
- No raw secrets in outputs.
- No unknown external scripts in DevTools.
- Product bug требует независимого ожидания и воспроизведения пользовательским
  путём на подтверждённом candidate; source map и unit test этого не заменяют.

## Verification Checklist

- [ ] Mode выбран и соответствует задаче.
- [ ] Candidate SHA, Graphify freshness и runtime artifact identity зафиксированы.
- [ ] `changed_files` зафиксирован или `AUTO` объяснен.
- [ ] Asset inventory собран.
- [ ] Deploy match/drift классифицирован.
- [ ] Source-map findings имеют evidence/confidence.
- [ ] Runtime findings sanitized.
- [ ] Unit-test oracle mapped or `SKIP(reason)`.
- [ ] Docs ownership checked before docs changes.
- [ ] Test cases/coverage/backlog updated when mode requires.
- [ ] `slider-autotests` changed only after docs gate.
- [ ] Targeted tests run or `SKIP(reason)`.
- [ ] Report path указан.
- [ ] `docs_ownership_sync` заполнен или указан `SKIP(reason)`.
- [ ] Для write-режима заполнены `slider_autotests_branch` и `approval_gate`.
