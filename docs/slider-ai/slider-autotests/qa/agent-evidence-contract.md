# Agent evidence contract

Для сценариев с AI-действиями добавляйте в `evidence_refs` статистику
[токенов приложения](../../app-token-usage.md).
Она фиксирует расход каждой операции и полноту измерений отдельно от
продуктового результата.

## Назначение

Единый contract для evidence, который агент должен оставлять после
нетривиальных QA/SDET задач. Contract нужен, чтобы вывод агента можно было
проверить, повторить и конвертировать в тест, manual-only сценарий, backlog или
release verdict.

## Run manifest

Каждая Targeted Feature QA задача получает новый manifest в ignored-каталоге
`.reports/qa-harness/runs/<run_id>.json`. Его envelope содержит version,
payload и SHA-256 canonical JSON payload. Проверяемая сводка включается в
handoff:

```text
run_manifest:
  run_id:
  task_id:
  parent_run_id:
  state:
  execution_mode: analysis-only|test-design-only|readiness-only|targeted-runtime|triage-only|report-only|resume
  rollout_mode: shadow|strict
  schema_version:
  flow_version:
  payload_sha256:
  readiness_status: READY|SHADOW_WITH_VIOLATIONS|BLOCKED
  readiness_violations:
  unsafe_blockers:
  runtime_identity:
    python_version:
    interpreter_path:
    dependency_source:
    dependency_file_sha256:
    installed_distributions_sha256:
    installed_jsonschema_version:
    repository_shas:
    account:
    fixture:
    products:
    status: current|stale|blocked
  execution_result:
    status: NOT_RUN|PASSED|FAILED|BLOCKED
    evidence_refs:
  product_interpretation:
    status: NOT_EVALUATED|PASS_PROVISIONAL|BLOCKED|REJECTED
    basis:
  failure_summary:
    product_defect:
    test_defect:
    infrastructure:
    data:
    flaky:
    unknown:
  human_decision: APPROVE|REJECT|pending
```

Новый run не наследует assumptions, requirements, scenarios или verdict другой
задачи. Resume разрешён только при полном совпадении task/source/profile/scope
и `runtime_identity`; иначе resume блокируется и требуется новый run, исходный
manifest не изменяется. `task_id` является provenance, но не test selector или
regression identity. Значение
`adhoc-YYYYMMDD-functional-slug` хранится только в run evidence и не становится
permanent profile, selector, test data или lifecycle identity.

## Sandbox execution contract

### Локальный контракт изменённых helpers до runtime

`run-slider-qa-task-tests.mjs` перед первым pytest, probe и browser matrix
выполняет единый read-only preflight. Он одним ответом
`QA_PREFLIGHT_BLOCKED.errors[]` собирает ошибки привязки к каноническому
`task:slider-ai:<ID>` и активному QA-этапу, локальных контрактов helpers, а для
временного probe — task-owned package/envelope, SHA, run/task identity и точных
pytest node с browser-параметром. Пока есть хотя бы одна ошибка, launcher не
создаёт `qa-output` со статусом `STARTED` и не запускает pytest, browser matrix
или probe.

Проверка активного QA-этапа повторно подтверждает ранее провалидированный при
`start_qa_stage` контракт collection: provenance `slider-context-collection`,
закрепление source receipts и отсутствие запрещающих gaps. После успешного
preflight runtime-runner выполняет собственную авторитетную повторную проверку
package/envelope; предварительная проверка её не ослабляет.

В составе preflight launcher исполняет локальные контрактные тесты
новых/изменённых Python helpers и fixtures.
Сравнение выполняется с `origin/main`, включая untracked-файлы; тестовые
функции `test_*` не требуют отдельного unit-теста. Методы классов проверяются
по квалифицированному имени (`Helper.read`). Область — выбранные файлы волны,
их статические локальные Python imports и родительские `conftest.py`.
Посторонние незавершённые файлы не блокируют независимый стабильный пакет.

В evidence задаются реальные проверки и контрольные суммы, а не флаг PASS:

```json
{
  "helper_contracts": {
    "target_paths": ["tests/ui/test_example.py"],
    "bindings": [{
      "source": "tests/ui/test_example.py",
      "symbol": "_persisted_block",
      "sha256": "<SHA256 всего текущего source-файла>",
      "nodes": ["framework_tests/test_example_contract.py::test_raw_payload"]
    }]
  }
}
```

Для pytest launcher получает исходные файлы из выбранных `.py`/node аргументов;
для probe/matrix требуются явные `helper_contracts.target_paths`. Неопределённая
область или директория вместо точных файлов блокируют запуск. Дополнительные
файлы динамических imports необходимо включить в bounded `target_paths` и
проверить контролёром: AST discovery не доказывает полноту динамических связей.
Отдельный collect-only (`--collect-only` или `--co`) не исполняет контракты и
печатает `NOT_RUN_COLLECT_ONLY`; `-q` не является исключением.

Для пакетной работы через `slider-autotests/scripts/run_test_layer.py` тот же
preflight вызывается до разрешения волны контролёром. Из корня control-plane:

```bash
./.venv/bin/python scripts/qa_helper_preflight.py < .reports/helper-request.json
```

Файл запроса содержит `worktree` (физический root автотестов), `python`
(только `<worktree>/.venv/bin/python` или `.venv/Scripts/python.exe`),
`target_paths` (точные относительные Python-файлы волны), `evidence` (объект
выше) и `output` (собственный ignored-каталог результатов).
Контролёр сверяет `output/helper-contracts.json`, исходники и выбранный набор
перед допуском runtime. Сам прямой `run_test_layer.py` этим изменением не
перехватывается и не объявляется автоматически защищённым.

Контракты запускаются реальным pytest соответствующей venv. Требуются exact
collected nodes, положительные call/setup/teardown, отсутствие skip/xfail и
терминальный exit 0. Профиль вызовов подтверждает исполнение каждого связанного
helper во время теста/fixtures: посторонний `assert True` не закрывает binding.
Контрольные суммы всех статических зависимостей и контрактных модулей сверяются
до/после. Повторная неудачная попытка заменяет старый PASS на BLOCKED; receipt
сохраняет безопасные outcomes и returncode без traceback/пользовательских данных.

Входы контрактных тестов должны проверять реальные формы raw/projected данных,
фактическую сигнатуру вызова и отрицательные ответы. Для no-op обязательна
проверка `HTTP 200` с `success: false`: неизменность данных сама по себе не
доказывает успешность действия. Исполнение helper не доказывает семантическую
полноту контракта — независимые ожидания проверяет контролёр.

Автозагрузка сторонних pytest plugins отключена, ancestor-conftest ограничен
`framework_tests`, Python socket connect/DNS блокируются ещё до collection.
Это защита Python-процесса, **не OS sandbox**: автор отвечает за локальность
контрактов, отсутствие браузера/сети в subprocess и побочных действий.
Продуктовый verdict всегда остаётся `NOT_EVALUATED`.

До запуска runtime агент классифицирует команду:

```yaml
sandbox_execution_route:
  class: sandbox-safe|escalate-first|app-tool|manual-only
  reason:
  fallback_chain: []
  fallback_exhausted: false
execution_timing:
  phase_timing:
    source_gate_seconds:
    task_analysis_seconds:
    runtime_seconds:
    triage_seconds:
    handoff_seconds:
    rebaseline_seconds:
  sandbox_overhead_seconds: 0
```

На macOS локальный Chromium/pytest-playwright является
`escalate-first`, если запуск требует Mach-port. Сигнатуры
`MachPortRendezvous`, `bootstrap_check_in`, `Permission denied (1100)`,
browser `SIGTRAP` и `kill EPERM` доказывают `sandbox_route_mismatch`.
Они не становятся product/test failure и не меняют verdict.

`blocked-by-env` допустим только после исчерпания разрешённой
fallback chain. Ненулевой `sandbox_overhead_seconds` фиксируется
как process finding. Целевое значение для известных маршрутов равно `0`.

Начальные operational SLO для shadow rollout:

```yaml
operational_slo:
  sandbox_overhead_seconds: 0
  source_gate_without_full_reindex_seconds: 600
  three_task_analysis_wall_clock_seconds: 1800
  three_task_batch_existing_coverage_seconds: 3600
  three_task_batch_with_automation_changes_seconds: 5400
```

Эти пороги не меняют product verdict. Превышение создаёт
process finding с указанием медленной фазы. Full reindex, ожидание
deploy и получение product decision учитываются отдельно и не
скрываются внутри QA execution time.

Для прямого QA-контура достаточно task context, scenario ledger, runtime
evidence, triage, manual package и product verdict. Внутренний lifecycle не
является самостоятельным evidence; `PASS_PROVISIONAL` не является product
verdict.

`execution_result` и `product_interpretation` всегда фиксируются раздельно.
`PASS_PROVISIONAL` означает только агентскую интерпретацию evidence;
`APPROVED` требует внешнего `human_decision: APPROVE`. `failure_summary.unknown`
должен быть равен `0` до verdict. Cleanup debt блокирует следующий мутирующий
сценарий, но не переписывает уже полученное product observation.

Каждый evidence ref содержит `origin`, `authority`, `role`, `confidence`,
`freshness`, `artifact_status`, `scope_id`, `current_confirmation` и
`reference`. Previous chat, foreign `.reports`, foreign active candidate и
чужой run manifest не являются normative product oracle. Archive используется
только для discovery и никогда не получает normative authority. Current
re-verification создаёт отдельный evidence ref с `artifact_status: current`
или принятую canonical QA doc с `artifact_status: accepted`; оно не повышает
authority исходной записи с `artifact_status: archive|candidate`.

В `shadow` обычные violations наблюдаемы, но `unsafe_blockers` останавливают
опасное продолжение. Strict approval допустим только с content binding:
`migration_hash`, `pilot_run_ids`, `repository_shas`, `approved_by`,
`approved_at`; изменение любого связанного evidence аннулирует разрешение.
Сам manifest не публикует документацию, не меняет роль принятого snapshot-а и
не выполняет GitLab/Git write.

## Минимальный блок Context Intelligence

```text
context_intelligence:
  source_projects_queried:
    - /Volumes/SliderCS/slider/slider-web-control-plane
    - $SLIDER_AUTOTESTS_ROOT
  context7_libraries_queried:
    - pytest
    - Playwright
  context7_skip_reason:
  fallback_reason:
  confidence: high|medium|low
```

`context7_skip_reason` заполняется только если Context7 не нужен или недоступен:

- `external docs not needed`
- `unavailable`
- `no library/API/CLI change`

`fallback_reason` заполняется для direct file reads, `rg`, `git diff`, `git log`:

- `missing`
- `unavailable`
- `stale`
- `exact-content`
- `branch-specific`

## Source evidence

```text
source_evidence:
  project_path:
  branch_or_commit:
  files_or_symbols:
  routes_or_components:
  tests_found:
  inferred: yes|no
  confidence: high|medium|low
```

## Source behavior map и diagram impact

Каждый terminal result регулярного Slider QA flow содержит:

```yaml
source_behavior_map_sha256: "<sha256>"
diagram_impact:
  status: CURRENT
  matched_flow_ids: ["SM-EDITOR-TEMPLATE"]
  affected_transition_ids: ["TR-EDITOR-TEMPLATE-001"]
  unclassified_transitions: 0
  candidate_artifact: null
  acceptance_evidence: null
```

`matched_flow_ids` и `affected_transition_ids` берутся из canonical
`slider-qa-docs/docs/models/state-machines/catalog.md`. Scenario ledger
выводится из всех применимых transition branches; одна находка не завершает
классификацию остальных переходов. Terminal result запрещён при
`unclassified_transitions > 0`.

Допустимые значения `diagram_impact.status`:
`CURRENT|CANDIDATE_UPDATED|ACCEPTED_UPDATED|NEEDS_REFRESH|SKIP`.

Status-dependent rules:

- `CANDIDATE_UPDATED` требует непустой `candidate_artifact` под ignored
  `.reports/`; отсутствующий artifact или путь вне `.reports/` блокирует
  terminal result.
- `ACCEPTED_UPDATED` требует непустой `acceptance_evidence`, который ссылается
  на явный human product decision для того же source/runtime baseline. Без
  такого решения accepted publication запрещена.
- `SKIP` требует конкретную applicability-причину с catalog/source evidence,
  почему для scope нет применимого flow или transition; общие формулировки
  `not needed`/`not applicable` без evidence запрещены.
- Пустые applicable lists `matched_flow_ids` или `affected_transition_ids` не
  заменяют полную классификацию и не могут маскировать
  `unclassified_transitions > 0`. Если task/source scope содержит применимый
  flow или transition, соответствующий список обязан быть непустым. Пустые
  списки допустимы только для доказанного `SKIP` с конкретной причиной.

Source-derived delta остаётся candidate в ignored `.reports/`.
`ACCEPTED_UPDATED` и публикация в `slider-qa-docs` разрешены только после
явного human product decision; `acceptance_evidence` ссылается на это решение.
Diagram syntax/self-test и сам факт наличия диаграммы не являются product
evidence и не доказывают product verdict.

## QA-control baseline

```text
qa_control_baseline_check:
  codexcli_checked:
  slider_autotests_checked:
  slider_qa_docs_checked:
  accepted_snapshot:
  gitlab_runtime_checked:
  docs_ownership_sync:
  result: synced|stale|blocked|skip
```

`qa_control_baseline_check` связывает типы истины: правила в `slider-web-control-plane`,
исполняемое покрытие в `slider-autotests`, принятую командную базу в `slider-qa-docs`,
live-состояние Git/GitLab/runtime и принятые snapshot-ы.
`PASS`, `APPROVE` или `ACCEPTED` без этого блока допустимы только для простых
задач с явным `SKIP(reason)`.

## GitLab evidence

```text
gitlab_evidence:
  endpoint:
  channel: native-mcp|git-readonly-fallback
  fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable
  preflight: pass|blocked|not-available-via-fallback
  projects:
    - project:
      stage_ref: stage
      stage_sha_before_index:
      stage_sha_after_index:
      prod_ref: prod
      prod_sha:
      related_mrs:
      related_tasks:
      release_diff_range: prod_sha..stage_sha_after_index
  optional_pipeline_evidence:
  tools_used:
  mode: read|write
  write_actions: none|confirmed|blocked
  write_confirmation:
  redaction_status: clean|redacted|blocked
  secrets_redacted: yes|no
```

`native-mcp` является обязательным первичным channel. Read-only Git fallback
разрешён только при доказанной технической недоступности MCP tools/transport и
покрывает remote refs/source sync/exact diff. `401`, `403` или failed
identity/project preflight дают `GITLAB EVIDENCE BLOCKED` без fallback.

Для Targeted Feature QA дополнительно обязательны deploy, source-sync и
snapshot evidence:

```text
deploy_evidence:
  telegram_status: success|missing|blocked
  confirmed_by: user
  confirmed_at:
  olddev_smoke: passed|failed|blocked

release_source:
  - project:
    local_path:
    worktree_status:
    watcher_state:
    stage_sha_before_index:
    local_stage_sha:
    indexed_source_sha:
    stage_sha_after_index:
    prod_sha:
    release_diff_range: prod_sha..stage_sha_after_index
    prod_stage_relation: synced|prod-hotfix-gap|diverged|unknown
    stage_stable_during_index: yes|no|unknown
    result: synced|blocked|not-affected

accepted_snapshot:
  snapshot_role: deployed-stage-under-test|accepted-stage
  deployed_stage_shas:
  last_accepted_stage_shas:
  qa_status: candidate|accepted|rejected|blocked
  index_status: current|stale|failed
  watcher_state:
  telemetry_status:
```

Primary release scope — exact tree diff `prod_sha..stage_sha_after_index`.
MR/commits/tasks используются для intent и attribution. Локальный source и
Принятые snapshot-ы допустимы для verdict только при
`stage_sha_before_index == local_stage_sha == indexed_source_sha ==
stage_sha_after_index`.

`gitlab_evidence` фиксирует live `prod`/`stage` refs, MR/commit attribution и
optional pipeline/jobs. Этот блок не заменяет `source_evidence`,
`runtime_evidence` или `test_evidence` и не считается покрытием без conversion
status.

Если нужен GitLab write tool, агент сначала останавливается с
`GITLAB WRITE BLOCKED`. `write_actions: confirmed` допустим только после
явного подтверждения человека; иначе используется `none` или `blocked`.

## Expectations

Expectation фиксирует до runtime, какое доказательство закроет actionable
требование P0/P1. Это не тест и не oracle: expectation ссылается на
`oracle_decision_id` и сценарии, а доказательство получает из evidence ledger.
Схема: `configs/schemas/qa-expectations.schema.json`.

```text
expectations:
  - id: EXP-<REQ-ID>
    requirement_id:
    oracle_decision_id:
    priority: P0|P1|P2|P3
    statement:
    scenario_ids: []
    evidence:
      kind: runtime|test|source|manual
      min_records:
      relation: latest_seq
      required_fields: [status, basis_id, artifact_ref]
    status: pending|satisfied|waived
    waiver: null  # {owner, reason, trigger}
```

Правила:

- expectation создаётся до `FIRST_RUNTIME_EVIDENCE`;
- P2/P3 и `manual` требуют waiver с owner/reason/trigger
  (пропорциональная гранулярность);
- mental test pre-check проверяет, что требование и сценарии существуют в
  task-state текущего basis:
  `node scripts/qa-expectations.mjs precheck <file> --task-state <state>`;
- PASS недопустим при неудовлетворённом expectation; evidence чужого
  `basis_id` expectation не закрывает.

## Evidence ledger

Ledger — append-only JSONL журнал доказательств; одна строка = одна запись,
`seq` и `ts` назначает CLI. Контракт записи:
`configs/schemas/qa-evidence-ledger.schema.json`. Один писатель на ledger.

```text
{"schema_version":1,"seq":1,"ts":"...","task_id":"...","basis_id":"...",
 "requirement_id":"...","expectation_id":"...","kind":"runtime",
 "status":"PASS","artifact_ref":"...","summary":"...","author":"..."}
```

Правила:

- записи не редактируются и не удаляются; PASS, FAIL и BLOCKED одинаково
  являются evidence;
- `status: PASS` требует `artifact_ref`;
- `kind: waiver` и `status: WAIVED` требуют `waiver` {owner, reason, trigger};
- expectation закрывается только последней записью своего kind на текущем
  `basis_id`; старая PASS-запись не перекрывает поздний FAIL;
- `min_records` считается по числу PASS нужного kind.

Команды:

```bash
node scripts/qa-evidence-ledger.mjs append <ledger.jsonl> <record.json>
node scripts/qa-evidence-ledger.mjs verify <ledger.jsonl> [--expectations <file>] [--basis <hex>]
node scripts/qa-evidence-ledger.mjs query <ledger.jsonl> [--requirement ID] [--status STATUS]
node scripts/qa-evidence-ledger.mjs latest <ledger.jsonl> [--requirement ID]
```

## Runtime evidence

```text
runtime_evidence:
  target_url:
  environment:
  browser:
  account_type:
  actions:
  console_errors:
  network_5xx:
  screenshot_or_trace:
  status: PASS|FAIL|SKIP|BLOCKED BY ENV
```

## Test evidence

```text
test_evidence:
  collect_command:
  collect_result:
  run_command:
  run_result:
  added_or_updated_nodeids:
  skipped_or_xfailed:
  artifacts:
```

Длинный прогон (более нескольких минут: UI/E2E, полный `framework_tests`,
кросс-браузерный набор) запускается отдельным detached-процессом с логом и
маркером завершения:

```bash
nohup <команда> > /tmp/<task>-run.log 2>&1 < /dev/null &
```

Фоновый режим клиента (background-shell, встроенный task runner) не годится как
канал доказательства: при обрыве соединения прогон теряет сводку, а частичный
вывод вида `.F.........` без итоговой строки нельзя трактовать ни как PASS, ни
как FAIL. В evidence указываются путь к логу, маркер завершения и код возврата;
без них результат считается незавершённым и прогон повторяется.

## Синхронизация владения docs

```text
docs_ownership_sync:
  ownership_model: slider-qa-docs/slider-autotests/slider-web-control-plane
  acceptance_status: accepted|working|rejected|blocked
  accepted_snapshot_baseline: candidate-current|accepted-current|rejected|stale|blocked
  slider_qa_docs:
    action: updated|copy-needed|not-needed|blocked|skipped
    reason:
    target_paths:
  slider_autotests:
    action: updated|kept-technical|not-needed|cleanup-needed|skipped
    reason:
    source_paths:
  codexcli:
    action: updated|governance-only|not-needed
    reason:
    source_paths:
  stale_docs:
    - path:
      status: needs-refresh|legacy-archive|delete-after-salvage
      next_action:
```

`slider-qa-docs` является актуальной командной QA-базой знаний и обновляется
только после `APPROVE`/`ACCEPTED`. Текущий snapshot до verdict может
иметь role `deployed-stage-under-test`; он становится основанием публикации
только после перевода того же SHA в role `accepted-stage`. До приёмки
используйте `slider_qa_docs.action: blocked|skipped`, а не публикуйте
candidate/rejected/blocked находку как актуальную истину.

## Conversion status

Каждая находка получает один статус:

| Status | Meaning |
| --- | --- |
| `automated` | Есть deterministic pytest/pytest-playwright coverage |
| `manual-only` | Промежуточный ручной сценарий; требует явного решения пользователя, владельца и trigger permanent-автотеста |
| `blocked-by-testability` | Нужны test ids, fixtures, debug hook, stable API contract или test data |
| `blocked-by-env` | Проверка упёрлась в sandbox/browser/network/env limitation |
| `rejected-noise` | Наблюдение признано шумом или неподтверждённой гипотезой |

## Verdict rule

Финальный `PASS`, `APPROVE` или `ACCEPTED` допустим только если важные
утверждения имеют source/runtime/test evidence. Статусы `manual-only` и
follow-up risk не дают финальный verdict без постоянного автотеста либо явного
решения пользователя с владельцем и trigger.

Для Targeted Feature QA это правило применяется после `VERDICT_READY`:
`product_interpretation.status: PASS_PROVISIONAL` передаётся человеку, и только
явное решение пользователя создаёт внешний `APPROVED` или `REJECTED` verdict.

Если evidence неполный, эти статусы описывают coverage/acceptance gap, а не
итоговый product verdict:

- targeted/release workflow использует `PASS WITH GAPS`, `BLOCKED BY ENV`,
  `PRODUCT DECISION` или `FAIL`;
- stage acceptance workflow использует `ACCEPTED WITH FOLLOW-UP`,
  `BLOCKED BY ENV` или `REJECTED`;
- missing evidence фиксируется в `conversion_statuses`.

### Verdict-first interim report

Любой промежуточный отчёт по задаче начинается с компактного блока:

```text
VERDICT NOW: PASS | FAIL | NOT_YET
Technical blocker: <BLOCKED_DEPLOY | BLOCKED_MERGE_CONFLICT | нет>
Product signal: <новый дефект | подтверждённый дефект | нет>
Human confirmation: <received | requested | not needed>
Next decision required from Controller: <конкретное решение>
```

Только после этого блока идут технические детали, гейты, helper receipts,
логи и AC-реестр. Подтверждённый пользователем дефект является авторитетным
oracle и не откладывается до конца всех AC. Preflight/gate PASS не заменяет
продуктовый verdict. Инструментальный gap ограничен двумя адресными
попытками на гипотезу и 30 минутами; после этого фиксируется typed gap с owner
и trigger.

Первый сигнал и interim-verdict не завершают этап. В промежуточном отчёте
укажи доступный остаток и следующее независимое действие; продолжай его без
нового приглашения пользователя. Итоговый отчёт явно называет исполненный
scope либо внешний blocker каждого невыполненного сценария. Перед остановкой
сохраняется [completion_review](../slider-context-storage.md#проверка-остатка-перед-остановкой).
Ранний `FAIL` не превращает оставшиеся AC в выполненные; требование проверить
весь scope не означает требование получить `PASS` при наличии дефекта.

## Security rules

- Не включать JWT, cookies, passwords, SSH keys, API keys, Authorization headers.
- Не включать GitLab tokens, CI variables, plaintext credentials, приватные URL
  и raw job logs/MR discussions без очистки.
- Email допустим только если это явно тестовый аккаунт и он уже используется в
  QA-control docs.
- Raw browser traces и screenshots с приватными данными остаются локально.
- В git попадать должны только очищенные summaries.

## Формат отчёта о проверках (обязательный)

Отчёт — это **чек-лист для пользователя**, а не таблица и не лог. Пишем
пользовательским языком, короткими пунктами, без внутреннего жаргона.

Обязательные три блока (именно в этом порядке):

**Проверено** — что фактически проверено и работает. Пункт = одно действие
пользователя и его результат («Настройки стиля → пикер шрифтов открывается,
список семейств виден»).

**Не проверено** — что осталось без проверки и почему («визуальную сверку с
макетом не делали — нужен человек»).

**Требует дополнительной проверки** — что, как и кем проверить и что станет
результатом («после сборки stage прогнать тест X — агент», «сверить с макетом —
владелец»).

Правила формы:

- в каждом пункте статус из набора: `PASS`, `FAIL`, `BLOCKED`, `кандидат
  (требует подтверждения)`, `xfail`;
- технические детали (SHA, build id, endpoints, пути к evidence, ссылки на MR)
  идут отдельным коротким блоком после чек-листа, не внутри пунктов;
- «не проверено» не превращается в `PASS`; для отложенного указывается точный
  trigger проверки;
- таблицы «Действия → Ожидаемо → Факт» и длинные перечни — только как
  дополнение, если пользователь сам их запросил;
- кандидат всегда сопровождается пометкой, что подтверждения владельца нет, и
  отличается от подтверждённого дефекта прошлых циклов;
- отчёт заканчивается отдельным блоком **«Требуется решение от вас»**:
  нумерованный список конкретных решений с вариантами или явная строка
  «решений не требуется». Общие просьбы («подтвердите», «посмотрите») не
  считаются решением: указывается, что именно выбрать и что изменится после
  выбора;
- блок решений принадлежит только текущему этапу. На `testing` в нём нет
  приёмки задачи, delivery в `slider-autotests/main` и публикации
  QA-документации: при `PASS` кандидата предлагается подготовка MR ветки задачи
  в `stage`, фиксация наблюдения отдельной задачей и следующая задача очереди;
  приёмка и delivery возможны лишь после успешного `stage-regression`.
