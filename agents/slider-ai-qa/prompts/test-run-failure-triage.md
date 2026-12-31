---
kind: prompt
id: test-run-failure-triage
name: Test Run Failure Triage
description: Test Run Failure Triage
owner_skill: qa-flaky-test-hunter
flow_id: full-test-scenario-run
---

# Test Run Failure Triage

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

Используй этот prompt после `full-test-scenario-run`, когда полный прогон
`$SLIDER_AUTOTESTS_ROOT` уже дал `failed_or_blocked_scenarios`,
`classification_summary`, JUnit/Allure/pytest logs или другой run report.

Цель: разобрать отчёт о прогоне, сгруппировать падения, назначить явные роли,
отделить продуктовые дефекты от проблем автотестов/fixtures/framework/env,
выполнить разрешённые исправления в текущей разрешённой постоянной ветке `slider-autotests`, проверить
исправления и обновить run evidence/gaps без скрытого изменения продуктового
кода.

## Inputs

Минимальный вход:

- report path из `full-test-scenario-run`, например
  `.reports/full-test-scenario-run/{YYYY-MM-DD}/executive-summary.md`;
- raw results, если есть:
  `.reports/full-test-scenario-run/{YYYY-MM-DD}/raw-results.md`;
- JUnit XML, Allure results, pytest stdout/stderr или CI log;
- целевой env: `stage`, `olddev`, `local`, `ci`;
- режим: `triage-only`, `triage-and-repair`, `repair-branch-ready`,
  `report-only`.

Если отчёта нет или он неполный, не угадывай причины. Верни `BLOCKED` и список
недостающих артефактов.

## Mode behavior

| Mode | Когда использовать | Обязательный результат |
| --- | --- | --- |
| `triage-only` | Нужно понять причины без правок | failure_clusters, role_assignment, next actions |
| `triage-and-repair` | Падения похожи на test/framework/fixture/data issue | failure_story_ledger, targeted patches, targeted verification, docs sync |
| `repair-branch-ready` | Уже есть подтверждённая ветка и понятный repair plan | failure_story_ledger -> patch -> targeted run -> grouped run -> report |
| `report-only` | Нужно только оформить выводы по готовым логам | classification, failure_story_ledger, unresolved_failures, gaps |

Если пользователь не указал режим, выбери `triage-and-repair`, но не начинай
правки до branch gate и root-cause evidence.

## Context Intelligence

Перед triage выполни context gate:

1. Для `slider-web-control-plane`, `slider-autotests` и затронутых product
   repositories используй `graphify-first`: реестр, freshness, query и receipts;
   затем точные исходники и diff либо заранее зафиксированный scoped fallback.
2. Context7 - используй для актуальной документации, если repair касается API
   `pytest`, `pytest-playwright`, Playwright, HTTPX, Pydantic v2, Allure,
   MCP/Codex/OpenAI SDK. Если меняются только agent-facing Markdown или
   классификация отчёта, запиши `context7_skip_reason`.
3. AGENTS.md, `agents/slider-ai-qa/README.md`,
   `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md` и applicable role/skill
   файлы должны быть учтены перед исправлениями.
4. `qa-flaky-test-hunter` обязателен для nondeterministic/flaky candidates.
5. `slider-api-testing` обязателен для API/helper repairs.
6. `slider-ui-testing` обязателен для UI/Playwright или UI MCP repairs.
7. `qa-impact-analysis` используй, если падение указывает на affected product
   behavior или coverage impact.
8. `qa-task-completion-validator` используй перед итоговым PASS/PASS WITH GAPS.

Финальный отчёт обязан содержать:

```yaml
context_intelligence:
  graphify_receipts:
  context7_libraries_queried:
  context7_skip_reason:
  fallback_reason:
  confidence:

evidence:
  source_evidence:
  runtime_evidence:
  test_evidence:
  conversion_statuses:
```

## Branch isolation для slider-autotests

Этот prompt может менять tests, fixtures, runtime scripts, technical docs,
CI, `impact_mapping.json` или inventory в `$SLIDER_AUTOTESTS_ROOT`.
До первой записи в `slider-autotests` подтверди текущую разрешённую постоянную
ветку. По умолчанию используй `main`; не создавай branch/worktree автоматически.

Перед первой правкой в `slider-autotests` выполни и зафиксируй:

```bash
git -C "$SLIDER_AUTOTESTS_ROOT" status --short --branch
git -C "$SLIDER_AUTOTESTS_ROOT" branch --show-current
```

- Текущая разрешённая постоянная ветка по умолчанию — `main`.
- До пользовательского `APPROVE`/`ACCEPTED` не выполняй commit/push.
- Delivery в постоянную ветку выполняется только после явного approval.
- Если рабочее дерево dirty и изменения не твои, остановись с `BRANCH BLOCKED`.
- Если правки вернули на доработку, повторная проверка идёт по diff к
  сохранённому pre-change SHA, а не переписывается с нуля.

Финальный отчёт обязан содержать:

```yaml
branch_gate:
  base_branch:
  slider_autotests_branch:
  branch_status:
  merge_status:
  approval_gate:
  rework_diff_basis:
```

## Stop gates

Останавливайся и возвращай `BLOCKED`, если:

- нет run report, JUnit/Allure/raw log или `failed_or_blocked_scenarios`;
- невозможно подтвердить, какой full-run породил отчёт;
- ни Graphify, ни разрешённый scoped fallback не дают нужных доказательств для affected area;
- Context7 нужен для API library repair, но недоступен;
- `slider-autotests` dirty перед правками и изменения не принадлежат текущей задаче;
- текущая ветка не разрешена для repair в `slider-autotests`;
- отсутствует `"$SLIDER_AUTOTESTS_ROOT/.venv/bin/python"`; используй
  `VENV BLOCKED`, системный Python и pip запрещены;
- root cause не подтверждён evidence;
- падение требует изменения product source repo;
- runtime blocked из-за network/browser/credentials/provider/env;
- артефакты содержат секреты, JWT, cookies, Authorization headers, passwords;
- исправление требует destructive side effects или privileged actions.

Используй статусы: `BLOCKED`, `SKIP(reason)`, `manual-only`,
`blocked-by-env`, `PASS WITH GAPS`.

## Failure taxonomy

Классифицируй каждый сценарий и каждый cluster:

| Class | Когда ставить | Разрешённое действие |
| --- | --- | --- |
| `product_bug` | Stable fail, evidence указывает на продуктовый дефект | баг-репорт/evidence, продуктовый код не менять |
| `test_bug` | Неверный oracle, selector, assertion, outdated expectation | repair в `slider-autotests` branch |
| `framework_error` | Import/config/runner/plugin/allure/pytest error | repair framework scripts/config в branch |
| `fixture_or_data` | Нет test data, auth user, fixture state, rate limit policy | repair fixture/data guard или `BLOCKED BY ENV`; skip только для доказанно неприменимого сценария |
| `env_blocked` | Нет browser, DB, credentials, provider, network, sandbox | `blocked-by-env`, env gap, без product verdict |
| `flaky_infra` | Main run/rerun расходятся без понятного product evidence | `qa-flaky-test-hunter`, повторные targeted runs |
| `known_xfail` | Known issue под documented xfail | подтвердить актуальность ссылки/причины |
| `xpass_review` | Known issue неожиданно прошёл | review xfail, не удалять молча |
| `needs_human_oracle` | Нужна ручная проверка/визуальный oracle | manual-only steps и reason |
| `noise_or_duplicate` | Повтор того же root cause или нерелевантный шум | связать с основным cluster |

Не называй flaky/env/data/test failure продуктовым багом без runtime/source/test
evidence.

Запреты lifecycle-классификации:

- `unknown failure != xfail`: неизвестное падение не получает `xfail`,
  `known_xfail` или новый marker без подтверждённого contract evidence.
- `flaky != known_issues`: flaky не становится known issue и не получает
  `xfail`; после evidence gate возможен только `quarantine`.
- XPASS всегда возвращает `XPASS REVIEW REQUIRED`. Не удаляй `xfail`, не
  переводи scenario в `prod_regression` и не закрывай cluster без review decision.

## Role assignment

Роли - это явные режимы работы или отдельные sub-agent assignments. Они не
являются скрытой автоматической маршрутизацией. Основной Codex-сеанс всегда
консолидирует выводы, patch, проверки и итоговый отчёт.

Обязательная таблица `role_assignment`:

| Роль | Когда назначать | Deliverable |
| --- | --- | --- |
| `@analyst` | Нужно сгруппировать failures, связать source/runtime/test evidence, проверить impact | failure_clusters, root-cause hypotheses, affected docs/tests |
| `@tester` | API/helper/model/fixture failures | targeted API repair, pytest evidence, docs/mapping sync |
| `@ui-tester` | UI runtime, console/network/screenshots, MCP диагностика | read-only runtime diagnosis, sanitized evidence |
| `@ui-test-author` | Подтверждён `test_bug`/selector/fixture issue в UI automation | pytest-playwright или `tests/ui_mcp` patch |
| `@documentalist` | Нужны bug report, gaps, traceability, manual-only package | pre-acceptance delta или принятые `slider-qa-docs`/run evidence |
| `@archivist` | Есть user `APPROVE` и нужно зафиксировать snapshot/baseline | snapshot/memory capture/final evidence package |

Пример строки:

```yaml
role_assignment:
  - cluster: ui-editor-console-timeout
    owner_role: "@ui-tester"
    support_roles: ["@ui-test-author", "@documentalist"]
    reason: "runtime console/network evidence needed before test repair"
    deliverable: "sanitized UI evidence + repair/no-repair decision"
```

## Process

### 0. Readiness

- Прочитай входной report и связанные raw artifacts.
- Зафиксируй `report_path`, run date, target env, command matrix, commit/branch
  если они есть.
- Проверь, что это не request на полный прогон. Если полного прогона ещё не
  было, передай задачу в `full-test-scenario-run`.

### 1. Ingest run report

Собери таблицу всех non-pass scenarios:

```yaml
scenario:
  nodeid:
  group:
  original_status:
  rerun_status:
  log_excerpt:
  artifact_paths:
  first_seen:
  suspected_layer:
  test_layer: prod_regression|stage_delta|known_issues|quarantine|unclassified|unknown
  conversion_status:
```

Не копируй большие логи в отчёт. Сохраняй путь, короткий excerpt и evidence
summary.

### 2. Cluster failures

Группируй по root-cause signature:

- одинаковый exception/import/fixture failure;
- одинаковый endpoint/status code;
- одинаковый UI locator/console/network симптом;
- одинаковый env/provider blocker;
- одинаковая flaky pattern.

Сделай `failure_clusters` до любых правок.

### 3. Build failure story ledger

Для каждого cluster собери короткий `failure_story_ledger`. Это не полный
feature-audit всего приложения, а мост от упавшего теста к пользовательскому
поведению и честному oracle.

```yaml
failure_story:
  cluster:
  affected_user_behavior:
  user_story:
  expected_behavior:
  oracle_source: requirements|qa-docs|runtime|source-code|human-needed
  oracle_evidence:
  current_failure:
  risk_to_user:
  retest_scope:
  retest_status: not-run|passed|failed|blocked|manual-only
```

Правила:

- не выводи `expected_behavior` только из текущей реализации, если есть
  требования, QA-docs, Bitrix/wiki/Figma, runtime evidence или human oracle;
- если oracle не найден, ставь `oracle_source: human-needed` и не меняй
  assertions как будто поведение уже подтверждено;
- `product_bug` возможен только если пользовательское поведение, expected
  behavior и failure evidence согласованы между source/runtime/test evidence;
- для `test_bug` явно покажи, какой oracle был ошибочным или устаревшим;
- для `env_blocked` и `flaky_infra` фиксируй affected behavior, но не делай
  product verdict без устойчивого воспроизведения.

### 4. Assign roles

Заполни `role_assignment` для каждого cluster. Если роль не нужна, явно укажи
`not assigned` и причину.

### 5. Minimal reproduction

Не запускай полный suite до repair. Сначала воспроизведи минимальный node или
малую группу:

```bash
cd "$SLIDER_AUTOTESTS_ROOT"
./.venv/bin/python -m pytest <nodeid> -v --tb=short
```

Для UI failures добавляй traces/screenshots только по необходимости и не
коммить runtime artifacts без запроса.

Для flaky candidates:

```bash
cd /Volumes/SliderCS/slider/slider-web-control-plane
./.venv/bin/python scripts/qa_flaky_triage.py \
  --history-dir "$SLIDER_AUTOTESTS_ROOT/.history-junit"
```

Если JUnit history отсутствует, сделай несколько targeted reruns и запиши
`SKIP(reason)` для history-based triage.

### 6. Root-cause decision

Для каждого cluster выбери один класс из taxonomy и укажи:

- affected user behavior и expected behavior из `failure_story_ledger`;
- evidence for;
- evidence against;
- confidence;
- allowed action;
- owner role.

Если confidence низкий, не патчь тесты. Оставь follow-up или manual-only gap.

### 7. Repair policy

- `product_bug`: не менять продуктовые repos. Создать bug report/follow-up,
  приложить source/runtime/test evidence, указать affected scenarios.
- `test_bug`, `framework_error`, `fixture_or_data`: можно patch в
  `$SLIDER_AUTOTESTS_ROOT` только после branch gate.
- `env_blocked`: обновить run evidence/gaps, не ставить product verdict.
- `flaky_infra`: использовать `qa-flaky-test-hunter`; запрещены `time.sleep()`
  и `page.wait_for_timeout()` как основной фикс. Отключение теста только с
  tracking issue и documented reason.
- `known_xfail`: проверить, что причина ещё валидна.
- `xpass_review`: не удалять `xfail` молча; сначала подтвердить product/source
  behavior и получить review decision. До решения статус
  `XPASS REVIEW REQUIRED`.
- AI/provider quality: semantic PASS допустим только при явном rubric,
  evaluator threshold или human oracle. Иначе `needs_human_oracle`.

### 8. Verification

После repair прогоняй последовательно:

1. targeted node(s), которые падали;
2. affected group: API/helper, UI/Playwright, UI MCP, Editor/AI/assets SDET,
   Security, AI transport, AI quality;
3. collect-only, если менялись pytest discovery/fixtures/marks;
4. полный `full-test-scenario-run` только если это нужно для acceptance или
   пользователь запросил полный повторный прогон.

Фикс flaky считается устойчивым только после повторных targeted runs. Для
финальной уверенности по flaky ориентир - 10+ последовательных зелёных CI/local
прогонов или `PASS WITH GAPS`, если такой объём сейчас невозможен.

Обнови `retest_status` в `failure_story_ledger` после каждого targeted/group
run. Если retest невозможен, укажи `blocked`, `manual-only` или `SKIP(reason)`
с конкретной причиной.

### 9. Docs, mapping and inventory sync

После любых изменений в `slider-autotests` в tests, fixtures, runtime scripts,
technical docs, `impact_mapping.json`, inventory или CI:

- обнови связанные mapping/inventory/docs artifacts; или
- явно запиши `SKIP(reason)` в итоговом отчёте.

Не возвращай agent-facing process docs в `slider-autotests`. До приёмки task evidence
живёт в `.reports/`; после `APPROVE` принятые gaps обновляются в
`/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/`. Управляющие contracts
остаются в `slider-web-control-plane`, framework-facing technical docs — в
`$SLIDER_AUTOTESTS_ROOT/docs/`.

### 10. Final report

Итог должен быть action-oriented: что упало, кто разбирал, что исправлено, что
не исправлено, что нужно от пользователя.

Skill Review observation обязателен: если prompt/role/skill/process мешал
triage или наоборот заметно помог, зафиксируй это в `skill_review_observation`.

```yaml
failure_triage_repair:
  status: PASS|PASS WITH GAPS|BLOCKED|REQUIRES USER DECISION
  input_reports:
    report_path:
    raw_results:
    junit:
    allure:
  role_assignment:
    - cluster:
      owner_role:
      support_roles:
      deliverable:
  failure_clusters:
    - id:
      scenarios:
      taxonomy_class:
      root_cause:
      confidence:
      evidence:
      action:
  failure_story_ledger:
    - cluster:
      affected_user_behavior:
      user_story:
      expected_behavior:
      oracle_source:
      oracle_evidence:
      current_failure:
      test_layer:
      conversion_status:
      risk_to_user:
      retest_scope:
      retest_status:
  repair_plan:
    applied:
    deferred:
    rejected:
  changes:
    codexcli:
    slider_autotests:
    product_repos: read-only
  verification:
    targeted_runs:
    grouped_runs:
    collect_only:
    full_run_follow_up:
  unresolved_failures:
    - cluster:
      reason:
      next_action:
      owner:
  docs_mapping_inventory_sync:
    updated:
    skip_reason:
  docs_ownership_sync:
    ownership_model: slider-qa-docs/slider-autotests/slider-web-control-plane
    acceptance_status:
    accepted_snapshot_baseline:
    slider_qa_docs:
      action:
      reason:
      target_paths:
    slider_autotests:
      action:
      reason:
      source_paths:
    codexcli:
      action:
      reason:
      source_paths:
  qa_control_baseline_check:
    codexcli_checked:
    slider_autotests_checked:
    slider_qa_docs_checked:
    accepted_snapshot:
    gitlab_runtime_checked:
    docs_ownership_sync:
    result: synced|stale|blocked|skip
    stale_docs:
  branch_gate:
    base_branch:
    slider_autotests_branch:
    branch_status:
    merge_status:
    approval_gate:
    rework_diff_basis:
  context_intelligence:
    graphify_receipts:
    context7_libraries_queried:
    context7_skip_reason:
    fallback_reason:
    confidence:
  evidence:
    source_evidence:
    runtime_evidence:
    test_evidence:
    conversion_statuses:
  skill_review_observation:
    needed: yes|no
    reason:
    evidence:
    candidate_owner: prompt|role|skill|docs|none
```

## Короткий launch prompt

```text
Разбери отчёт полного прогона Slider AI slider-autotests и выполни Test Run Failure Triage.
mode=triage-and-repair
input_report=.reports/full-test-scenario-run/{YYYY-MM-DD}/executive-summary.md
raw_results=.reports/full-test-scenario-run/{YYYY-MM-DD}/raw-results.md
primary_workspace=$SLIDER_AUTOTESTS_ROOT
knowledge_workspace=/Volumes/SliderCS/slider/slider-web-control-plane
target_env=stage
Цель: ingest report -> failure_clusters -> role_assignment -> minimal rerun ->
failure_story_ledger -> root-cause taxonomy -> разрешённый repair в отдельной
ветке slider-autotests -> targeted/group verification с retest_status ->
docs_mapping_inventory_sync или SKIP(reason) -> итоговый report без изменения
product source repos.
```

## Artifact cleanup

Перед финальным commit заполни `artifact_cleanup`: временные отчёты остаются
только в `.reports/`, полезный результат перенесён каноническому владельцу,
завершённые plans/task docs удалены либо имеют `reason` и `remove_after`.
