# Единое состояние QA-задачи Slider AI

Один ignored JSON-файл является источником истины для intake, oracle,
вертикальных волн, runtime evidence, findings, запусков и verdict.
Трассировка и acceptance receipt не ведут собственные counters.

Схема: `configs/schemas/slider-qa-task-state.schema.json`.

В v5 до `ORACLE_READY` обязателен `knowledge_retrieval_v1`. Он хранит полный
SHA `slider-qa-docs`, результат `MATCHED/NO_MATCH/BLOCKED`, запросы к
каноническим knowledge artifacts с receipts фактически выбранного канала, выбранные stable IDs
и отклонённые ID с причиной. `NO_MATCH` требует `reason`; `BLOCKED` оставляет
контекст незавершённым. Docs SHA и выбор IDs входят в `context_basis_id`:
изменение требует delta-review до runtime.

```bash
node scripts/validate-slider-qa-task-state.mjs \
  .reports/slider-qa-task-state/<task-id>.json
```

## Фазы

```text
PREPARING → INTAKING → INTAKE_READY → ORACLE_READY → FIRST_RUNTIME_EVIDENCE → WAVE_COMPLETE
→ AGGREGATE_READY → VERDICT_READY → DELIVERY_READY
```

Переход означает выполненный gate. Не создавать отдельный state на каждую
волну или review.

Новые states используют `schema_version: 5` и `mode: context-review | testing`.
V1–V4 сохраняются для чтения и проверки исторических receipts; при продолжении
нового цикла мигрируй в v5, без автоматического признания контекста готовым.
V1 не разрешает delivery. Для возобновления перенеси v1/v2 в v3,
дополни approvals, execution, acceptance/delivery и текущий `task.basis_id`;
не считай старые runs автоматически current. `basis_id` — hash manifest из
product SHA, требований, oracle decisions и SHA + diff fingerprint тестов.
Runs хранят тот же `basis_id` и фактические `workers`.

`execution.status`: ACTIVE | ANALYZING | PAUSED | BLOCKED | COMPLETE;
PAUSED/BLOCKED требуют `execution.reason`. Для `BLOCKED` также обязателен
`execution.technical_blocker: BLOCKED_DEPLOY | BLOCKED_MERGE_CONFLICT`.
Другие diagnostic statuses не переводят task-level execution в `BLOCKED`.
Фаза обозначает достигнутый gate,
а не обещание фоновой работы. В PREPARING/INTAKING разрешены незавершённые
источники и null SHA; до INTAKE_READY обязательны ID/hash/status inventory.
Intake разрешён без merge. В `context-review` фаза не выше ORACLE_READY;
product sync/runtime требуют `mode: testing` и CONFIRMED merge.

## Нормализация входа

Параметры запуска читаются как строгий список ключей, значение — без скобок.
Дублирующийся ключ (`mode: context-review` и ниже `mode: testing`), форма в
скобках (`mode: [context-review]`) и висячая скобка (`mode: context-review]`)
возвращают `NEEDS_CLARIFICATION` до intake. Выбирать первое, последнее или
«наиболее вероятное» значение запрещено, как и подставлять default вместо
противоречивого.

`tasks` принимает канонический task URL или Bitrix ID. ID без разрешимого
канонического URL требует канонизации выбранным intake-каналом; если канал этого
не может, вернуть `NEEDS_CLARIFICATION` с запросом URL, не останавливаясь на
середине intake. Сам ID не является attribution изменений.

`NEEDS_CLARIFICATION` из этого раздела не является product verdict: он не
создаёт context_review READY, не запускает QA_RUN_PREPARATION и не открывает
runtime. После ответа пользователя повторяется только delta-review.

## Предварительный режим и продолжение

Контекст проверяется до QA_RUN_PREPARATION: `PREPARING → INTAKING →
INTAKE_READY → ORACLE_READY`. Затем в `testing` выполняется подготовка stage
и runtime-readiness, после чего продолжаются существующие runtime-фазы.
Один state сохраняется между запусками; второй реестр требований не создаётся.

```yaml
schema_version: 5
mode: context-review
coordination_plan:
  backend: native-subagents
  assignments:
    - {id: controller, role: controller, participant_id: controller, scope: full-cycle, write_mode: SINGLE_WRITER}
  receipts: []
context_review:
  status: PENDING # READY_FOR_TESTING_AFTER_DEPLOY | NEEDS_CLARIFICATION | CONTEXT_BLOCKED
  inventory_complete: false
  evidence_ref: <ссылка на проверку контекста>
  reviewed_basis_id: <contextBasisId(state) после review>
preparation:
  status: PENDING # CURRENT только после полного QA_RUN_PREPARATION в testing
```

Controller отвечает за QA-задачу целиком и остаётся единственным writer итогового
task-state и verdict; это не запрещает другим сессиям согласованные правки файлов.
Минимальный `coordination_plan` содержит Controller (`SINGLE_WRITER`).
Read-only `context-collector` и Reviewer (`independent-reviewer`) назначаются адресно: для
объёмного intake, спорного oracle или независимой проверки рискованного результата.
При их назначении участники различаются; collector передаёт hash-bound handoff
и не выполняет product runtime. До verdict нужны `COMPLETE` receipts только
назначенных ролей. Если collector не назначен, intake и delta-review выполняет
Controller через разрешённые каналы. Последовательны смена candidate и зависимые
шаги; независимые проверки выполняются конкурентно при изоляции данных.
Отдельная bug-hunt фаза не создаётся. Controller вызывает `$qa-bug-hunt` для
выбранных достижимых гипотез внутри testing, используя общий `hypothesis_ledger`
и действующие разрешения, без отдельной команды пользователя.

Новые task states сохраняют `schema_version: 5`; backend — `native-subagents`.
Прямые API-вызовы других моделей запрещены. OpenCode — только по прямому запросу
пользователя в указанной им ранее использованной сессии; модель настраивает
пользователь. Недоступность обязательного источника даёт `BLOCKED_CONTEXT_GATE`;
отсутствие необязательного участника не является блокировкой.

`contextBasisId` экспортируется из валидатора. Он вычисляет SHA-256 из task ID,
источников, атомарных требований и oracle decisions; не включает product SHA,
pytest status или время запуска. При изменении hash/source/expected result
нужен delta-review и новый reviewed_basis_id, а не повтор всего intake.
Готовность требует непустой scope, resolved sources, полного inventory,
CONFIRMED oracle либо EXCLUDED с причиной и evidence_ref решения владельца.
`evidence_ref` каждого oracle указывает конкретное требование/ответ, не код.
BLOCKED source и AMBIGUOUS oracle запрещают готовность. Для статусов вопросов
и блокировки обязательна `reason`. Готовность требований не равна product PASS
и не удостоверяет готовность реализации (отдельный `code_review`).

Предварительный режим не допускает waves, runtime evidence, runs, product
verdict, preparation CURRENT или изменения acceptance/delivery. Переданный
ON_PASS не расширяет эти границы. Product SHA может быть null. Начинать
testing можно с тем же контекстом, в том числе если merge был выполнен ранее.
До runtime обязательны CONFIRMED merge, preparation CURRENT с evidence_ref
и product SHA. Полученные позже вопросы не запрещают независимые waves,
но требуют NEEDS_CLARIFICATION и запрещают PASS до разрешения.
До первого probe при согласованном контексте и успешной preparation зафиксируй
`runtime_entry: {context_basis_id: <reviewed_basis_id>, evidence_ref: <receipt>}`.
Этот исходный допуск сохраняется и при вопросе уже из первого probe; текущее
состояние становится NEEDS_CLARIFICATION без переписывания истории допуска.
Если новый delta-review изменил basis, перед следующими probes обнови entry
receipt по новой готовности. До runtime допускается только технический
`execution.status: BLOCKED` с `BLOCKED_DEPLOY` или
`BLOCKED_MERGE_CONFLICT`; он оформляется без product verdict и не разрешает
выполнение проверок.

При resume сначала проверь изменяемое live-состояние. Изменение source hash,
oracle или test diff инвалидирует зависимые строки/targeted evidence;
обнови basis, пометь прежний aggregate `current: false`. Независимые проверки
сохраняются с доказанной applicability; полный intake/review не повторяется
без source delta. Не переписывай hash прежнего run для имитации свежести.

## Intake и denominator

`INTAKE_READY` требует полного source inventory: каждый checklist item,
комментарий, attachment/media, Wiki/Figma source и пользовательское уточнение
имеют ID, hash и `RESOLVED|BLOCKED`. Заголовок получает `kind: HEADER`,
`actionable: false` и не входит в denominator.

Детальный design выполняется волнами. В текущую wave допускаются только
требования с oracle decision, source nodes, test technique, runtime path и
automation decision. Полный source inventory не требует заранее написать
детальный test design всего scope.

## Oracle, waves и runs

`PRODUCT_BUG` и `KNOWN_XFAIL` разрешены только при `CONFIRMED` oracle и
runtime evidence. Ориентир wave — 5–10 атомарных требований (1–4 допустимы для
малого scope/остатка/отдельного риска); wave завершается
targeted run. Каждое actionable requirement получает terminal status:
`PASS|KNOWN_XFAIL|NEW_DEFECT|ORACLE_BLOCKED|NOT_AUTOMATABLE|EXCLUDED`.

`AGGREGATE_READY` требует terminal status всего denominator и PASS concurrency
smoke. Для serial run указывать `workers: 1`. Для новых задач укажи
`qa_contract_version: 4` в v5. В testing сведи актуальные targeted runs
по `scenario.run_id`, без повторного aggregate. `FUNCTIONAL_PASS` требует
успешной проверки требований, `READY_FOR_MERGE` дополнительно требует
проверки интеграции. Формат `regression_package`, `integration` и checkpoint —
[передача пакета](../../../docs/slider-ai/slider-autotests/slider-context-storage.md#передача-пакета).
Исторические состояния сохраняют требование одного current valid aggregate.
`ORACLE_GAP`, `TESTABILITY_GAP`, `TEST_HARNESS` и scenario
`BLOCKED` сохраняют задачу `IN_PROGRESS`, но не создают product verdict.

Для PASS каждый обязательный actionable status — PASS, EXCLUDED с причиной
или KNOWN_XFAIL с доказанной non-blocking классификацией. NEW_DEFECT запрещает
PASS; ORACLE_BLOCKED/NOT_AUTOMATABLE без иного выполненного oracle запрещают
полную приёмку. KNOWN_XFAIL содержит `known_issue_ref`, `same_symptom: true`,
`in_fix_scope: false`, `worsened: false`, `blocking: false`; совпадение имени
или pytest XFAIL недостаточно. `runs.aggregate.status` — классифицированный
product result, raw counts/exit code сохраняются отдельно без переименования.

## Разрешения и delivery

`approvals` хранит исходное решение пользователя, не выводится из PASS:

```yaml
approvals:
  stage_merge_confirmation: CONFIRMED
  automation_approval: IMPLEMENT
  delivery_approval: NONE
  acceptance_approval: NONE
  runtime_workers: 1
acceptance: {status: PENDING}
delivery: {status: AWAITING_DELIVERY_APPROVAL}
```

- `IMPLEMENT` = MUTATION_APPROVAL только для task-owned тестов, не product code.
- Сохранение собственных коммитов в `origin/codex/qa-<id>` перед паузой
  учитывай в checkpoint как состояние ветки. Это не меняет `delivery.status`.
  Явный запрет пользователя на push сохраняет силу.
- `NONE` и `COMMIT_ONLY` не разрешают merge в `main` или публикацию docs.
- `COMMIT_MERGE_PUSH`: разрешение на Git-доставку после приёмки; не является
  приёмкой. Для non-current docs нужно отдельное `delivery.docs_approval: true`.
- `ON_PASS`: полный delivery только если verdict PASS, scope закрыт,
  acceptance ACCEPTED и gates пройдены. При FAIL/BLOCKED сохранить ветку задачи.
  Здесь `BLOCKED` означает только технический task-level blocker
  deploy/merge conflict до product verdict; пользователь не обязан заранее
  знать итоговый diff.
- `acceptance_approval: NONE`: решение о приёмке ожидается;
  `ACCEPTED`: явное решение пользователя с `acceptance.evidence`;
  `ON_PASS`: явное предварительное разрешение принять только при полном PASS
  и `acceptance.gates_passed: true`. Это не одобрение нового Figma baseline.
- MERGE_APPROVAL возникает только из COMMIT_MERGE_PUSH или выполнившегося
  ON_PASS. Повторный вопрос при уже однозначном разрешении не нужен.
- Противоречащие параметры/текст: `approvals.conflict: true`, delivery закрыт
  до уточнения; исследование и разрешённая automation продолжаются.

Перед DELIVERY_READY: `delivery.preflight_passed: true` с evidence exact
project/branch, owned diff preview, rollback и разрешённого docs scope.
Figma gate требует human-approved baseline и технический review receipt.
Неизвестный обязательный visual gate не считается неприменимым.
После delivery фиксируй `delivery.status: COMPLETE`, `delivery.clean: true`,
commit/remote readback и docs sync evidence. До delivery owned dirty-state
допустим и не блокирует VERDICT_READY. Validator проверяет согласованность
полей, но не выполняет Git и не заменяет фактические receipts.

### Checkpoint перед сменой задачи

Product merge в `stage` и QA delivery имеют разные жизненные циклы. Merge нужен
для deploy на olddev и остаётся в `stage` при любом последующем verdict. `FAIL`,
технический task-level `BLOCKED` или пауза не разрешают Controller откатывать
product merge; они лишь закрывают автоматический `ON_PASS` delivery тестовой
ветки.

Перед переключением scope зафиксируй в task state и актуальном handoff:

- task ID и current phase;
- подтверждённый stage SHA и фактически deployed SHA/hash;
- product verdict и blocker/defect references;
- terminal status проверенных и непроверенных обязательных сценариев;
- repository, branch, commit и remote readback незавершённой автоматизации;
- cleanup тестовых данных и точный trigger возобновления.

Такой checkpoint не архивирует raw evidence: он хранит только минимальную точку
продолжения. Пока задача не принята, её ветка остаётся в GitLab отдельно от `main`.

Перед началом следующей карточки заверши или останови этап текущей. В state
укажи repository, branch, фактический каталог, base SHA и владельца.
`scripts/prepare-slider-autotests-task-branch.sh <ID>` работает в основном
каталоге, при возврате вливает свежий `origin/main` в ту же ветку. `--park <ID>`
публикует коммиты задачи и освобождает каталог.

`runtime_workers` ограничивает один конкретный прогон, не все сессии и задачи.
Значение 1 в примере не запрещает независимые прогоны и асинхронные проверки.
Для конкурентного прогона фиксируются фактический лимит, изоляция non-admin
аккаунтов, браузеров и данных. Явный пользовательский лимит нельзя превышать.
Readiness smoke подтверждает возможность выбранной конкурентности, а не расширяет
разрешение на product runtime или deploy.

## Сценарии и тестовые данные v4

Каждый product scenario хранится в `scenarios` и ссылается на actionable
`requirement_ids`. До aggregate все сценарии имеют terminal status
`PASS|FAIL|BLOCKED|EXCLUDED`, а каждое actionable requirement покрыто минимум
одним сценарием.

```yaml
scenarios:
  - id: SCN-FONT-PERSISTENCE
    requirement_ids: [REQ-FONT-1]
    priority: P1
    status: PLANNED
    test_data:
      class: persistent_fixture | disposable_copy | generated | external
      fixture_id: presentation-fonts-base
      owner: qa_account
      mutation_policy: read_only | copy_before_change | mutable
      cleanup: {mode: delete_copy, reason: null}
      parallel_safety: {isolated: true, namespace: run-id, collision_risk: null}
    test_design_basis:
      methodology_refs:
        - {id: K-OKKEN-FIXTURE-LIFECYCLE, applied_to: fixture lifecycle}
      practice_refs: []
      selection_reason: Исходная презентация сохраняется, изменяется только копия
```

`persistent_fixture` разрешает только `read_only` или `copy_before_change`.
`disposable_copy` требует cleanup `delete_copy|rollback`. При
`runtime_workers > 1` данные изолируются либо содержат явный `collision_risk`.
P0/P1 требуют `test_design_basis`; это основание выбора техники, а не источник
product oracle.

## Ответственность и необязательная ретроспектива

Скорость и качество решений оценивает пользователь; он ставит задачи и
принимает либо отклоняет результат. `process_effectiveness`, `timing` и
`skill_effects` необязательны и не являются gate продуктового verdict. Агент
отвечает за воспроизводимое evidence, честный scope и ограничения. Показывай
компактный gate status из единого state, не заводи отдельную ручную таблицу.

`knowledge_review` и `knowledge_handoff` выполняются после продуктового verdict
по необходимости и не являются его prerequisites. При обнаружении reusable
lesson используй контракт продвижения знаний: provenance, recurrence, владелец,
человеческое решение и regression evidence. Отсутствие урока не требует
фиктивного receipt; task-specific product truth не переносится в skills.
См. `knowledge-promotion-contract.md`.

Компактный status генерируется из state, а не ведётся отдельно:

```bash
node scripts/render-slider-qa-gate-status.mjs \
  .reports/slider-qa-task-state/<task-id>.json
```

## Статус пользователю

Использовать только `ACTIVE`, `ANALYZING`, `PAUSED`, `BLOCKED`, `COMPLETE`.
Сообщать о смене фазы и не реже чем раз в 60 секунд активной работы;
длительные команды получать неблокирующе. `ACTIVE` запрещён, если команда
или runtime фактически не выполняются. Сообщение о ходе работы не требует
повторного запуска проверок или опроса watchers.

## Отдельный контракт stage-regression

До runtime этот mode допускает ожидание merge/deploy с pending acceptance и
delivery; `stage_regression` заполняется только после автоматического deploy
обновлённого `stage` на olddev и выполнения регресса.
Для `mode: stage-regression` сохранять `stage_regression` отдельно от исходного
product verdict:

```yaml
stage_regression:
  status: PASS # FAIL
  basis_id: <текущее основание stage>
  evidence_ref: <evidence stage-regression>
  scope:
    - requirement_id: <ID проверяемого требования>
      status: PASS # FAIL
      evidence_ref: <наблюдение по требованию>
      run_id: <ID целевого прогона>
```

Для `mode: stage-regression` scope обязан покрывать и правки задачи, и смежные
критические пути, которые эти правки могли затронуть (общий код, общие
компоненты, соседний функционал); непроверенный путь указывается как gap, а не
как PASS. Полный aggregate не запускается и не маркируется PASS. Для доставки
`delivery.status: COMPLETE_REGRESSION` нужны текущий targeted run, подтверждённый
пользовательский stage merge, совпадение source/deployed SHA, действующие
approvals, `acceptance: ACCEPTED` с evidence и gates, разрешение
`COMMIT_MERGE_PUSH`, cleanup/clean-state/preflight, `delivery.evidence_ref`,
`delivery.branch: main` и `delivery.head_sha == delivery.remote_sha`.
Каждый `run_id` ссылается на targeted run с `current: true`, `valid: true`,
текущими `basis_id` и `product_source_sha`, разрешённым workers; status прогона
совпадает со строкой scope. Deploy receipt подтверждён. В state этапа регресса
`verdict: null`; исторический продуктовый результат хранится отдельно.
Доставка требует terminal phase не ниже `VERDICT_READY` и receipts назначенных
ролей. Текущий `PRODUCT_BUG` несовместим с PASS stage-regression; исторические findings
сохраняются в исходном checkpoint отдельно.
В контракте 4 `stage-regression` выставляет итоговый `verdict.status` по
переданному пакету и рискам интеграции. Укажи `testing_run_id`,
`integration_review_ref` и `regression_package`. Итоговый `PASS` требует
совпадения со `stage_regression.status`. `FAIL` сохраняет active task-ветку и останавливает
delivery. Ошибка deploy или merge conflict оформляются до регресса как
`BLOCKED_DEPLOY` или `BLOCKED_MERGE_CONFLICT`.
