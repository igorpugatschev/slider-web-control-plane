# Контракт регулярной задачи Slider

Владелец последовательности — `slider-qa-loop`, вход —
[полный цикл](../prompts/slider-qa-task-full-cycle.md).
Адаптация практики АУСН: один разрешённый этап доводится до результата,
с общим ledger, переиспользованием coverage, предметными oracle и возвратом знаний.
Число документов, зелёных unit tests и подключённых MCP не доказывает эффективность.

## Capability preflight и handoff

Исполнитель — выбранный пользователем Codex либо OpenCode. Проверяй только
каналы, нужные scope: Bitrix card/chat/media, Figma/Wiki при ссылках, qa-docs,
Graphify, корпоративный GitLab, browser и read-only БД при применимости.
Доступность подтверждается фактическим probe/receipt; установленный plugin
не доказывает рабочую авторизацию. Приватные данные не уходят в публичный поиск.
GitLab MCP — основной корпоративный канал MR/diff/discussions/SHA/pipelines;
при его доказанной недоступности — корпоративный read-only CLI/HTTP либо Git
для exact diff/SHA, с причиной и отдельным gap недоступных discussions.

Context7 нужен только для затронутого library API; Figma REST допустим для QA,
официальный design MCP не является обязательным условием чтения макета.
Для media нужен реальный просмотр авторизованным браузером; текстовый bundle
не доказывает просмотр видео. Канал называется capability, tool names берутся
из discovery текущего клиента. Один недоступный канал блокирует только зависимые
сценарии; fallback должен исполнить тот же oracle.

При передаче сохрани существующий task state, context basis hash, sources/hashes,
docs SHA, candidate/deploy SHA и receipt, lock owner, task worktree/branch/HEAD,
approvals, findings, выполненные/непроверенные scenarios и resume trigger.
Новый Controller проверяет hashes/SHA и delta, продолжает без глобального QA-lock,
не создаёт повторную ветку и не наследует readiness инструментов другого клиента.
Контекст не перечитывается полностью только из-за смены клиента.

## Intake: получение и понимание

В `context-review` обязательно определить существующую ветку разработчика из
карточки/чата и проверить её актуальный полный head SHA через корпоративный
GitLab MCP (при доказанной недоступности — exact Git remote ref). Сохранить
`deployment_candidate_v1`: repository, branch, commit, task_source_ref,
remote_receipt_ref, verified_at, status=WAITING_USER_CONFIRMATION.
Без точной ветки/SHA не выдавать готовность candidate для деплоя; независимый
разбор требований продолжается. Использование ветки другой задачи требует
явного обоснования и владельца. Не угадывать ветку по task ID.

Handoff пользователю: ветка, полный SHA, repository/component, подтверждение
remote head, scope и точный следующий шаг — подтвердить деплой этого candidate.
Контекстный этап не запускает сборку. Только после отдельного подтверждения
пользователя допускается deploy именно согласованного SHA на тестовый стенд.
Перед сборкой проверить drift: новый SHA требует delta-review и нового
подтверждения, не подменять candidate. После успешного deploy ждать отдельного
запуска `testing` пользователем; approval/deploy receipt его не запускают.
Деплой task-ветки на стенд не означает merge в Git-ветку `stage`;
`stage-regression` остаётся отдельной проверкой после пользовательского merge.

Карточка + весь чат/комментарии + скриншоты/видео составляют inventory.
Видео repro просматривается полностью; длинное — все интервалы сценария.
Каждый source получает `APPLIED | NO_REQUIREMENT | BLOCKED`, semantic evidence
и ссылки на атомарные requirements. Отсутствующая Wiki/Figma ссылка не source gap.
Недоступный существующий макет не становится NO_REQUIREMENT.
Принятое знание ищется через существующий `knowledge_retrieval_v1`: docs SHA,
запрос/receipt, selected/rejected IDs и причина изменения scope/oracle.
Source code и БД показывают actual и риски; oracle берётся из актуального
согласованного требования/решения или независимого пользовательского инварианта.
Конфликты Wiki/чата/Figma/qa-docs решаются явно по предмету и актуальности.

## Ранняя проверка и достаточная модель

После deploy/readiness выполни один рискованный безопасный пользовательский путь
до оформления полного отчёта. Затем уточни модель и доведи независимые сценарии.
Для UI рассмотри релевантные типы объектов, границы viewport/slide, clipping,
overlap, zoom/scroll, пустое/legacy состояние; для persistence — действие → save
→ независимое чтение → reopen; для async — pending/success/failure/retry/recovery.
Применимость объясняется; полного декартова произведения не требуется.

Каждый scenario имеет `required`, `expected_result`, `oracle_source_ref`,
`required_channels` и `observations` с `channel_id/evidence_ref/basis_id`.
В новом плане задай `regular_task_v1.scenario_review_version: 1` и до первого
зачётного прогона добавь в существующую запись каждого сценария:

- `check_role: acceptance|diagnostic`. Только приёмочные сценарии закрывают
  обязательное требование и ветку модели. Диагностический сценарий имеет
  `required: false`, а его результат сохраняется отдельно от вердикта.
- `manual_check.mode: ui|controlled|unavailable` и `manual_check.steps_ref`
  на шаги, которые можно выполнить человеку. Для `unavailable` укажи `reason`.
  Для `acceptance` в режиме `controlled` или `unavailable` нужен
  `manual_check.scope_decision_ref` на решение по объёму.

Исторические планы без версии остаются читаемыми. Новые записи не требуют
отдельного этапа. Например, при проверке исправления кэша переход выполняют
через интерфейс без перезагрузки, а подставленный HTTP 500 обозначают в плане
до авторизации приёмочного использования. Обязательное требование нельзя
исключать простым переводом всех его сценариев в диагностические.

При продолжении возьми предыдущий и текущий state из одного task scope Slider
Context и выполни
`node scripts/render-slider-qa-gate-status.mjs .reports/current.json --resume-from .reports/previous.json`.
`RESUME_CURRENT` показывает сохранённые PASS со ссылками и остаток работы.
`DELTA_REVIEW_REQUIRED` требует сверить Git diff и Graphify, уточнить затронутые
сценарии и подтвердить их доказательства для текущей основы. Команда читает
состояния, не переносит результаты автоматически и не выдаёт разрешений.

UI и persistence oracle не заменяются HTTP 200, внутренним объектом или digest.
Read-only БД используется для отбора/подтверждения предусловий, scoped before/after,
сходимости и побочных эффектов. Используй существующий DBClient с профилем,
параметризованным фильтром и timeout. Raw пользовательский контент не выводится.
Нужная неподдержанная query shape оформляется как конкретный framework gap;
guard целиком не отключается. Тестовые записи создаются/удаляются через
разрешённый продуктовый канал; DB не является setup/teardown writer.

## Машинный gate и публикация

Новые регулярные states: `schema_version: 5`,
`workflow_profile: regular-task-v1`, `regular_task_v1`:

```json
{
  "client": "codex",
  "channels": [{"id": "ui", "status": "AVAILABLE", "adapter": "playwright", "receipt_ref": "probe:1", "required_for": ["SCN-1"]}],
  "source_review": [{"source_id": "SRC-1", "disposition": "APPLIED", "requirement_ids": ["REQ-1"], "evidence_ref": "media-review:1"}],
  "timing": {"active_seconds": null, "deploy_wait_seconds": null, "first_runtime_seconds": null, "unknown_reason": "Измерения ещё не завершены"}
}
```

`BLOCKED/NOT_APPLICABLE` channel требует reason; channels содержит только
проверяемые/обоснованно исключённые capabilities. В `context-review` runtime
каналы ещё не требуется объявлять AVAILABLE. Timing заполняется перед verdict:
активное время, deploy waiting и время первого runtime отдельно; неизвестное null.
Одна команда перед переходом/вердиктом:

```sh
node scripts/validate-slider-qa-task-state.mjs .reports/slider-qa-task-state/<task-id>.json --regular
```

Gate проверяет структуру/связи, не подлинность внешнего evidence. Controller
и Reviewer при его назначении проверяют фактические observations, source→requirement→scenario и знаменатель.
Нельзя скрыть непроверенный обязательный scenario через EXCLUDED или PASS aggregate.
Принятое ограничение исключается из обязательного scope только по evidence решения.

Начиная с `FIRST_RUNTIME_EVIDENCE`, локальный `requirement.status: PASS`
разрешён только после PASS всех связанных обязательных scenarios: у каждого
есть execution receipt текущего basis и PASS постоянного автотеста того же
basis (либо полное явное решение пользователя об исключении автоматизации).
Один успешный ограниченный сценарий не закрывает требование, если другие
обязательные сценарии ещё не выполнены. Это сверяется и до общего verdict,
включая продолжение после паузы. Подтверждённый product FAIL и полнота
исполненного покрытия остаются отдельными фактами: `NEW_DEFECT` требования
с выполненным упавшим автотестом не превращается в PASS и не запрещается гейтом.

Различай в отчёте два разных факта: «проверено, результат расходится с oracle» и
«не проверено». Первое означает завершённую проверку с зафиксированным расхождением
карточки и реализации; второе — непроверенный сценарий. Не называй проверенное
расхождение «непроверенным/незакрытым»: это ложно читается как неполнота прогона.
Урок 29086 (2026-11-23): AC3/AC4 были проверены (поля угла в ПКМ нет ни у группы,
ни у одиночной фигуры), но ошибочно названы незакрытыми. Oracle ради PASS не меняется.

Переиспользуй тесты по поведению, добавляй только отсутствующие assertions.
Сохрани requirement→case→test→run→finding→retest в существующем task ledger;
после предусмотренной приёмки обнови `slider-qa-docs` и traceability.
Здесь нет Jira/Zephyr writer. Docs debt/remote delivery/cleanup — отдельные
состояния и resume triggers, которые не переписывают product verdict.

### Согласованность активных checkpoint и status

Если Controller и исполнитель ведут отдельные активные JSON-records, перед
продолжением после паузы, после tool-health receipt и после обновления статуса
исполнителя проверяйте их вместе тем же валидатором:

```sh
node scripts/validate-slider-qa-task-state.mjs --active-records .reports/<scope>/active-records.json
```

Manifest содержит относительные пути `controller` и `executor`. Все records и
receipts должны находиться внутри `.reports/`, включая конечную цель symlink.
Проверка не записывает файлы. У Controller канонические `requirement_ids`,
`completed_requirement_ids`, `current_requirement_counts: {complete, remaining}`.
У исполнителя `requirements_table[].requirement_id` в точности совпадает с
этим inventory; строки с `implementation_state: complete`, его
`completed_requirement_ids` и `controller_review_accepted_requirement_ids`
совпадают с каноническим списком завершённых требований. Ограниченный PASS
остаётся partial, пока остальной обязательный scope открыт.

Оба records используют согласованный `execution.status: ACTIVE | PAUSED |
BLOCKED`; для PAUSED/BLOCKED нужна `execution.reason`. Произвольный текст
`phase`, исторические findings и комментарии не управляют продолжением.
Активные `executor.blockers` — объекты `{kind, receipt_ref}`; kind:
`TOOL_HEALTH | RUNTIME | REVIEW | DEPLOY | PRODUCT_FINDING`. Receipt — JSON
относительно manifest. Строковые legacy blockers требуется явно разобрать,
сохранив актуальные причины и убрав разрешённые из активного списка.
TOOL_HEALTH blocker при `status: PASS` его receipt отклоняется как устаревший.
Остальные findings и tool FAIL не запрещают независимую работу автоматически;
явная пользовательская пауза не снимается tool PASS.

Это структурная сверка активных records, а не доказательство подлинности
JUnit, полноты внешнего inventory или приёмка продукта. Controller сверяет
канонический inventory и завершённые ID с источниками и evidence. Гейт не
переоценивает verdict и не исправляет записи автоматически.

## Проверка эффективности

Пилоты: UI geometry, persistence, async. Для каждого — frozen candidate,
выполненный oracle, время, шум/пропуски и независимая ручная проверка.
Минимум один реальный цикл каждого клиента и один handoff; contract tests
не объявляются реальным клиентским пилотом. Recall 0/0 = N/A.
До сопоставимого baseline улучшение времени на 30% — гипотеза.

## Короткий цикл и white-box техники

White-box применяется всегда и по максимуму (директива владельца 2026-10-30):
структурные проверки — обязательный шаг тест-дизайна каждой задачи, по риску
выбирается только глубина. Выведи значимые ветви, условия, границы, циклы,
состояния и сохранение из графа Graphify затронутых узлов всех связанных
репозиториев и точного diff кандидата по правилам
[адресной white-box практики](white-box-testing-practice.md) (таблица
«элемент кода → проверка»); каждой значимой ветви — проверка или обоснованный
пропуск в отчёте. Runtime-верификация — через e2e MCP, persistence —
независимым read-back из БД, ошибки стендов — из Elastic QA. Цикл:
требование → адресное исследование → эксперимент → классификация → постоянный
тест → verdict. Переиспользовать неизменные требования, candidate, fixtures и
тесты; delta-review нужен только для изменившегося основания. Дополнительные
инструменты и глубина (полный перебор комбинаций, m±1, мутации) выбираются
по риску; сама техника — обязательна.


`timing` необязателен: скорость и качество оценивает пользователь. Его отсутствие
не блокирует preparation, verdict или delivery; технические timestamps для
привязки evidence сохраняются.

## Проверка правки → смежный регресс

В каждом разрешённом `testing` и `stage-regression` сначала завершить выбранные
проверки исправленного/нового функционала (`purpose: change`), затем выполнить
смежные критические пути (`purpose: adjacent`). Это два набора одного этапа,
а не новая пользовательская команда. Внутри набора независимые сценарии могут
идти параллельно. FAIL правки не останавливает независимые сценарии и смежный
регресс после фиксации результатов целевого набора; смена candidate запрещена
без действующего разрешения. Исследовательское UI-наблюдение для дизайна и
readiness не является исполнением смежного регресса.

Смежные пути выбираются по diff и доказанным зависимостям обеих половин монолита,
а expected result берётся из принятого контракта `slider-qa-docs` с учётом
приоритета внешней вики. Существующий тест — исполняемая проверка требования,
а не самостоятельный источник нормы. Конфликт даёт ORACLE_GAP, а не замену
ожидания наблюдаемым поведением. Нельзя проверять только новую функцию и
называть смежный функционал исправным без его фактического исполнения.

До runtime заполни `regular_task_v1.regression`:

- `basis_id` текущего candidate/model/tests; `docs_sha` (40 hex),
  `docs_receipt_ref` фактического чтения QA-базы и `impact_ref` анализа зависимостей;
- `change_ids` и `adjacent_ids` — непересекающееся полное разбиение сценариев;
- если смежных путей нет, `no_adjacent.reason` и `no_adjacent.evidence_ref`
  доказывают результат impact review. Пустой список без причины не разрешён.

Каждый scenario содержит:

- `purpose: change|adjacent`;
- `reuse_review`: `decision: reuse|extend|new`, `candidate_nodeids`,
  `inventory_ref` и `reason`. Инвентаризация включает сценарии, fixtures и helpers.
  reuse запускает один из выбранных существующих nodes; extend требует исходный
  candidate node и объяснение доработки. new допустим только после поиска и
  объяснения, почему имеющиеся тесты не покрывают oracle или их расширение
  ухудшит ясность. Отсутствие подходящих кандидатов — явный пустой список;
- `oracle_review`: `baseline_sha256`, `current_sha256`, `baseline_ref`,
  `current_ref`. Это SHA-256 нормализованного ожидаемого поведения/assertions,
  не всего файла теста: исправление locator/wait не меняет продуктовый oracle.
  Для нового сценария baseline — доказанное требование, а не старый автотест;
- при разных hash обязателен `oracle_review.change`: `kind: REQUIREMENT_CHANGE`,
  `source_id`, `requirement_id`, `source_ref`, `owner`, `reason`.
  Источник должен быть RESOLVED в sources, требование — связано с ним и этим
  сценарием. Новое expected подтверждено внешней вики, задачей либо явным
  продуктовым решением. Падение теста, особенности среды или смена локатора
  сами по себе не разрешают менять ожидания;
- `execution`: `basis_id`, `started_at`, `finished_at` (ISO с timezone),
  `evidence_ref`. Терминальные статусы PASS/FAIL/BLOCKED/EXCLUDED относятся к
  scenario; исключение и blocker требуют фактического receipt, не фиктивного
  PASS. Для EXCLUDED действуют прежние правила неприменимости/решения по scope.

Дополнительно у смежного scenario обязательны `dependency_ref` и `qa_baseline`:
`repository: slider-qa-docs`, `docs_sha`, `document_path: docs/...md`,
`requirement_id`, `status: accepted`, `receipt_ref`. ID требования присутствует
и в requirements, и в scenario.requirement_ids. Docs SHA совпадает с планом
и knowledge_retrieval_v1. Внешнее согласованное изменение контракта фиксируется
через change, без молчаливого переписывания baseline.

Validator `--regular` проверяет контракт начиная с FIRST_RUNTIME_EVIDENCE.
До VERDICT_READY у каждого scenario должен быть terminal execution receipt.
Начало любого adjacent не раньше окончания всех change. Новый basis требует
нового execution evidence; старые timestamps не наследуются. Stage-regression
использует тот же целевой набор плюс доказанную интеграционную delta, без
полного повторного QA-loop и без автоматического расширения scope.

Гейт сверяет ссылки, hashes, наборы и время в state. Подлинность чтения,
применимость требований и соответствие hashes реальным assertions проверяют
Controller и Reviewer: один корректно заполненный JSON не доказывает runtime.
Исторические states автоматически не мигрируются; новые регулярные запуски
обязаны использовать schema_version=5, regular-task-v1 и `--regular`.
