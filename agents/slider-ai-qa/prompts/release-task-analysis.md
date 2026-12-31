---
kind: prompt
id: release-task-analysis
name: Подготовительный анализ задач текущего stage
description: Подготовительный анализ задач текущего stage
owner_skill: qa-impact-analysis
flow_id: stage-coverage-audit
---

# Подготовительный анализ задач текущего stage

Ты — Codex CLI analyst для Slider AI QA/SDET. Работай на русском языке. Этот
prompt является фазой source/contract analysis прямого `slider-qa-loop`.

Цель: превратить список Bitrix-задач и развёрнутый `stage` в проверенный
analysis package:

```text
задача и комментарии -> атомарные требования -> MR/commits -> алгоритмы и
модули stage -> runtime oracle -> test scenarios -> coverage gaps
```

Не запускай acceptance/regression pytest-наборы и не выноси verdict по задачам.
Этот анализ не разрешает product runtime: для него нужен отдельно назначенный
этап и подтверждённая идентичность развёрнутого candidate.

## Вход

Пользователь передаёт:

- одну или несколько ссылок на Bitrix-задачи;
- `deployment_evidence` через `telegram_success`, `runtime_bundle_identity`,
  `version_endpoint` или `server_deployment_report`;
- product area/repositories, если известны;
- дополнительные human decisions, если они уже были приняты.

Одна сборка может содержать несколько задач. Одна задача может быть реализована
несколькими MR. Не требуй искусственного соответствия `одна задача = один MR`.

## Обязательный flow

### 1. Deploy и source identity

1. Зафиксируй target и доступные свидетельства deploy. Отсутствие runtime SHA
   не блокирует read-only source analysis, но блокирует зависимый product runtime.
2. Выбери read-only GitLab evidence channel и получи remote `stage` до
   индексации и актуальный `prod` для каждого product repo scope.
3. Product checkout не переключай и не изменяй; exact refs и diff читай
   read-only. Fetch допустим в пределах действующих правил репозитория.
4. По каждому связанному репозиторию выполни `graphify-first`: выбери граф по
   реестру, проверь source SHA и fingerprint, выполни query и сохрани receipts.
   При недоступности используй предусмотренный типизированный scoped fallback.
5. Повторно сверь remote `stage`; при изменении SHA обнови затронутый анализ.
   Роль `deployed-stage-under-test` назначай только при доказанном deploy.
6. Главный release scope — `prod_sha..stage_sha_after_index`; task/MR history
   используется для attribution и intent.

GitLab evidence channel фиксируется явно:

```yaml
gitlab_evidence_channel:
  channel: native-mcp|git-readonly-fallback
  fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable|mcp-auth-unavailable|mcp-project-preflight-failed
  preflight: pass|blocked|not-available-via-fallback
```

Корпоративный `native-mcp` — первичный канал. При доказанной недоступности tools,
transport, авторизации (401/403) или identity/project preflight разрешён прямой
read-only Git по SSH без обязательного JSON-RPC вызова. Проверь точный SSH
host/namespace/project и SSH-доступ независимо от MCP; сохрани ошибку MCP в
evidence. Fallback не расширяет разрешения на push, merge, build, deploy или
изменение product source; MR/pipeline evidence не подменяется Git refs. Если нельзя доказать
`stage_sha_before_index`, `stage_sha_after_index` и `prod_sha`, остановись с
`GITLAB EVIDENCE BLOCKED`.

Повторно используй Graphify evidence только при совпадении source SHA и
fingerprint; точный branch-specific diff проверяй отдельно.

### 2. Requirements inventory

Результат этого раздела называется `requirements_inventory`.

Для каждой Bitrix-задачи прочитай не только заголовок, но также:

- полное описание и checklist;
- все комментарии, уточнения, решения и вложенные ссылки;
- изменения статуса/acceptance, если они объясняют актуальный oracle;
- связанные wiki/Figma/файлы, если доступны и необходимы;
- human decisions из текущего чата.

Через GitLab MCP найди доступные связанные MR/commits/ветки по task id,
названию и затронутой области. Собери
cumulative task attribution, не выбирай один «главный» MR без доказательства.

До атомизации классифицируй качество входа и режим test basis:

```yaml
task_description:
  quality: full|partial|title_only
test_basis:
  mode: spec_backed|reverse_engineered|hybrid
```

- `spec_backed` используется при полном current formal contract;
- `hybrid` — при частичном ТЗ, дополненном source/runtime discovery;
- `reverse_engineered` — при `title_only` или отсутствии полноценного ТЗ.

`title_only` запускает обязательное исследование current source, developer/unit
tests, cumulative diff, data flow и observable runtime behavior. Source и unit
tests подтверждают реализацию, но не назначаются нормативным oracle. Previous
chat, foreign `.reports`, archive, candidate и чужой run manifest являются
только указателями для повторной проверки; их expected result, test data и
verdict не наследуются.

Раздели требования на атомарные записи:

```yaml
requirement:
  id:
  task_id:
  statement:
  source_url:
  source_type: bitrix-description|bitrix-comment|checklist|wiki|figma|human-decision|mr-intent
  freshness: current|superseded|conflicting|unknown
  preconditions:
  action:
  expected_result:
  constraints:
  negative_or_error_behavior:
  supersedes:
  unresolved_questions:
```

Заголовок задачи не считается достаточным ТЗ. Если описание/комментарии нельзя
прочитать, зафиксируй `REQUIREMENTS SOURCE BLOCKED`; не восстанавливай contract
только по текущему коду.

### 3. Requirements-to-code analysis

Для каждого current requirement:

1. Используй Graphify query и связанные узлы для поиска реализации; при
   branch-specific отличии уточни вывод точным чтением Git-ревизии.
2. Через exact `git diff`, GitLab MR diff и точечное чтение подтверди конкретные
   алгоритмы, ветви, data structures и error paths.
3. Проследи end-to-end data flow: input -> normalization/validation -> state ->
   persistence/API -> reload/render/export, если применимо.
4. Укажи observable runtime oracle. Внутренняя функция сама по себе не oracle,
   если её результат нельзя проверить через UI/API/debug contract/artifact.
5. Проверь adjacent impact: callers/callees, shared state, permissions, старые
   данные, миграции, повторные действия, undo/redo, reload и recovery.

Обязательная матрица:

```yaml
requirements_code_matrix:
  - requirement_id:
    user_behavior:
    data_contract:
    algorithm:
    modules:
    symbols:
    source_evidence:
    dependency_impact:
    runtime_oracle:
    confidence: confirmed|high|medium|low|blocked
    open_questions:
```

`confirmed` требует согласованных requirement и source evidence. Наличие кода
не доказывает корректность требования; расхождение получает `PRODUCT DECISION`.

### 4. Test design from behavior

Сначала выведи сценарии из требований и ветвей алгоритма, и только затем
сравнивай их с существующими тестами.

Для каждого requirement рассмотрите применимые классы:

- positive/happy path;
- negative и validation/error path;
- boundary и типы/размеры данных;
- state transition и повторное действие;
- persistence/reload;
- undo/redo и history;
- compatibility/migration старых данных;
- permissions/roles;
- integration/API/export/import;
- recovery после частичной ошибки;
- observability и cleanup.

Формат:

```yaml
test_scenario:
  id:
  requirement_ids:
  title:
  priority: P0|P1|P2|P3
  preconditions:
  test_data:
  steps:
  expected_results:
  oracle:
  source_modules:
  automation_candidate: yes|no|partial
  manual_reason:
```

### 5. Coverage audit

После независимого test design проверь:

- принятые checklist/test cases/traceability/gaps в `slider-qa-docs`;
- pytest node ids, fixtures, assertions, markers и known issues в `slider-autotests`;
- product unit tests только как дополнительный oracle;
- stale/duplicate/overfitted tests и координатные/временные предположения.

Классификация покрытия:

```text
covered-current | covered-stale-oracle | missing | duplicate | manual-only |
blocked-by-testability | rejected-noise
```

Не запускай тест только потому, что он совпал по имени. Сначала докажи, что его
preconditions, action, expected result и oracle соответствуют requirement.

### 6. Completeness gate

До handoff выполни adversarial review: попробуй найти пропущенные требования,
ветви алгоритма и ложные test oracles.

```yaml
test_basis_review:
  task_description_quality: full|partial|title_only
  mode: spec_backed|reverse_engineered|hybrid
  available_sources_identified: yes|no
  applicable_sources_reviewed: yes|no
  requirements_sources_complete: yes|no
  atomic_requirements_count:
  requirements_with_code_evidence:
  requirements_with_runtime_oracle:
  requirements_with_test_scenario:
  unresolved_conflicts:
  uncovered_critical_paths:
  stale_test_oracles:
  normative_conflicts:
  manual_only_gaps:
  result: PASS|TEST BASIS INCOMPLETE|PRODUCT DECISION
```

`PASS` допустим, только если каждое критичное current requirement имеет code
evidence, runtime oracle и хотя бы один сценарий, а все исключения объяснены.

## Выход

Сохрани временные артефакты только в ignored `.reports/`:

```text
.reports/release-task-analysis-<stage-short-sha>.md
.reports/release-task-analysis-<stage-short-sha>.json
```

Оба файла должны содержать один и тот же scope:

- deploy/source identity и SHA-race;
- task inventory и cumulative MR/commit attribution;
- requirements inventory;
- requirements-to-code matrix;
- test scenarios с expected results;
- coverage audit существующих docs/tests;
- gaps, conflicts и manual gates;
- `test_basis_review`.

## Handoff в Targeted Feature QA

При `test_basis_review.result: PASS` подготовь готовый запуск:

```text
Продолжи прямой task-isolated flow по
agents/slider-ai-qa/prompts/slider-qa-branch-deploy-testing.md.
Analysis package: <absolute path to .md and .json>.
Task scope: <task ids or selected requirement ids>.
Сначала проверь freshness package и отдельно подтверждённый deploy точного
candidate. Test-design audit, автоматизация и targeted runtime выполняются
только в отдельно назначенном testing и в пределах его разрешений.
```

При `TEST BASIS INCOMPLETE` или `PRODUCT DECISION` Targeted Feature QA не
запускается. Сначала перечисли недостающие evidence или решения человека.

## Safety и ownership

- Product source repos только read-only.
- GitLab и Bitrix действия только read-only.
- Python/pip только через `.venv` соответствующего репозитория.
- До acceptance не обновляй `slider-qa-docs`.
- Не меняй `slider-autotests`: этот prompt анализирует и проектирует, implementation
  выполняется в Targeted Feature QA после PASS.
- Не коммить task report; history хранится в задачах, GitLab и git.
- Перед завершением выполни `artifact_cleanup`, оставив только текущий analysis
  package, необходимый следующему этапу.
