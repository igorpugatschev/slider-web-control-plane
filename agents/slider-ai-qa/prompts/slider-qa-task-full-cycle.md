---
kind: prompt
id: slider-qa-task-full-cycle
name: 'Slider QA: полный доказательный цикл задачи'
description: 'Slider QA: полный доказательный цикл задачи'
owner_skill: slider-qa-loop
flow_id: task-full-cycle
---

# Slider QA: полный доказательный цикл задачи

В OpenCode с первого действия каждой фазы выполняй обязательный сбор из
`QA-METRICS-REQUEST.md` от корня control-plane. Закрывай фазу после результата
или остановки этапа, а не после отдельного прогона.

Используй `$slider-qa-loop` для одной или нескольких задач Slider AI: `mode: context-review`
проверяет контекст до runtime, `mode: testing` проверяет точную deployed-ветку
до stage; уже смерженная задача использует legacy stage-путь.
Это один цикл на scope и отдельный state каждой задачи, независимо от того,
выполнен ли merge заранее.
`$slider-qa-loop` — синтаксис Codex/Claude; клиент без него загружает навык по
имени `slider-qa-loop` своим механизмом навыков.

## Три отдельно запускаемых этапа

Для задач Редактора применяй [выбор данных и инструментов](../skills/slider-qa-loop/references/editor-debug.md)
на текущем этапе, включая ретест. Отдельной команды пользователя для выбора не нужно.

Каждый этап запускается отдельно; approvals предыдущего этапа не запускают следующий.
1. `context-review`: собрать/обновить контекст и согласовать scope. Завершить
   handoff; не запускать сборку, runtime или следующий этап автоматически.
2. `testing`: продолжить согласованный контекст. Ошибка deploy даёт технический
   `BLOCKED_DEPLOY`; после успешного deploy проверить ветку до отдельного
   `FUNCTIONAL_PASS` или `FAIL` каждой задачи и выдать краткий отчёт. Любую сборку olddev,
   включая повторную и stage, запускать только по отдельной явной команде
   пользователя на конкретный candidate. Вариант деплоя по умолчанию — `olddev`
   (сборка стенда); `local` (собственный локальный стенд) — только в крайнем
   случае по отдельному распоряжению пользователя. Команда «тестируй» и прежние approvals
   этого не разрешают. Без команды — WAITING_DEPLOY; использовать уже
   подтверждённый подходящий deploy можно. Ack/timeout не terminal evidence.
   После verdict текущей задачи сохрани checkpoint и продолжи разрешённую очередь;
   начни следующую карточку только после завершения или остановки текущего этапа.
   Не менять стенд при pending build. Не выполнять stage merge или delivery в main.
3. `stage-regression`: merge в stage выполняет только пользователь. Дождаться
   подтверждения merge и успешной сборки stage, сверить SHA/runtime/readiness.
   Однократно выполнить переданный пакет: исправленные замечания и правки задачи, а также
   смежные критические пути, которые эти правки могли затронуть (общий код,
   общие компоненты, соседний функционал). Полный повтор QA-loop/aggregate всех
   процессов запрещён без отдельного поручения; новый риск записать и предложить
   адресную проверку.
   После успешного stage-regression и приёмки пользователем — gates доставки автотестов,
   merge/push в `slider-autotests/main`, принятая QA-документация и cleanup
   только собственной task-ветки после проверки достижимости HEAD.

Пользовательская приёмка и автоматический verdict — отдельные факты.
Невыполненные сценарии не становятся PASS; при `FAIL` stage-regression
сохранить active ветку и точный trigger продолжения. Merge conflict до
регресса — технический `BLOCKED_MERGE_CONFLICT`. Статусы Битрикса не менять.
Объём тестирования — требования задачи и доказанные зависимости; пять техник
тест-дизайна применять по смыслу, без декартова раздувания прогонов. До первого
теста зафиксируй матрицу `AC → тест → oracle → источник`; исторические и
унаследованные сценарии без текущего AC помечай `OUT_OF_SCOPE`, а не finding.
Ручную визуальную проверку пользователя сохраняй как acceptance source и
связывай с verdict, иначе запись verdict блокируется. Указывать непроверенные
сценарии и риски. Сборка и product merge не входят в delivery разрешения для
QA-репозиториев.

## Вход

```yaml
tasks: [<Bitrix ID или URL>]
mode: context-review | testing | stage-regression
deploy_source: branch | stage
branch: <существующая ветка разработчика>
branch_commit: <полный SHA>
stage_merge_confirmation: UNCONFIRMED | CONFIRMED
stage_deployment_evidence: AUTO | <сообщение о deploy на olddev>
automation_approval: IMPLEMENT
delivery_approval: NONE | COMMIT_ONLY | COMMIT_MERGE_PUSH | ON_PASS
acceptance_approval: NONE | ACCEPTED | ON_PASS
runtime_workers: 1
```

Значение `mode` — без скобок. Дублирующийся ключ, форма `mode: [context-review]`
и висячая скобка `mode: context-review]` — не выбор варианта: верни
`NEEDS_CLARIFICATION` до intake и не начинай цикл по «наиболее вероятному»
значению. Bitrix ID принимается, но канонический CLI читает URL: если канал не
может канонизировать ID, запроси URL, а не останавливайся на середине intake.
Подробно — `../references/slider-qa-task-state.md#нормализация-входа`.

Для `deploy_source: stage` без `stage_merge_confirmation: CONFIRMED`
перед runtime верни `WAITING_STAGE_MERGE`. Для `deploy_source: branch`
предварительный merge не нужен: требуются frozen SHA и подтверждённый deploy.
Состав пакета и условия перехода к stage — `../references/qa-batch-contract.md`. `context-review` не требует merge/deploy и не выполняет
автоматизацию, preparation или delivery независимо от переданных approvals.

`automation_approval: IMPLEMENT` разрешает создать task-owned ветку текущего
scope `slider-autotests` от актуального `origin/main` и реализовать необходимые
task-neutral автотесты. Работай прямо в каталоге проекта:
`scripts/prepare-slider-autotests-task-branch.sh <task-id>`. При возврате команда
переиспользует ветку и вливает свежий `origin/main`. До приёмки сохраняй
собственные коммиты в этой ветке GitLab (`--park <task-id>`).
До первого task-specific pytest обязателен порядок из `slider-qa-loop`:
`context_gate_v1` → переключение на `codex/qa-<task-id>` → сверка deploy SHA.
Прогон выполняй через `scripts/run-slider-qa-task-tests.mjs`; прямой pytest
в обход launcher запрещён. Для не-редакторских сервисов push в `stage`
запускает автоматический deploy без отдельного build receipt; редактору нужен
успешный `build:<id>`.
Диагностика test-harness — не более двух адресных попыток; после второй без новой гипотезы фиксируй `TEST_HARNESS`/`TESTABILITY_GAP`, а не третий дорогой прогон.
Phase timings (начало и конец каждой фазы) обязательны в ignored receipt; без замеров процессное наблюдение невозможно.
Семантика approvals и defaults — в `../references/slider-qa-task-state.md`.
Связанные задачи имеют отдельную трассировку и verdict. Каждая задача имеет
собственную task-ветку в основном каталоге.

## Цель

Завершить полный доказательный цикл:

```text
требование → white-box → предварительный test design → исследование UI →
уточнение сценариев → автотесты → verdict
```

Результат — не объёмный отчёт, а проверенное поведение продукта, работающие
автотесты, точный verdict и синхронизированная QA-документация.

## Единое состояние и переходы фаз

Создай один ignored state `.reports/slider-qa-task-state/<task-id>.json` на
каждую задачу по
контракту `../references/slider-qa-task-state.md`. Он является единственным
источником counters для traceability, acceptance receipt и verdict.

```text
PREPARING → INTAKING → INTAKE_READY → ORACLE_READY → FIRST_RUNTIME_EVIDENCE → WAVE_COMPLETE
→ AGGREGATE_READY → VERDICT_READY → DELIVERY_READY
```

Проверяй переходы через `node scripts/validate-slider-qa-task-state.mjs
<state>`. Не создавай параллельные receipts с собственными значениями run.

## 0. Подготовка source snapshot

Этот блок выполняется в `testing` ПОСЛЕ раздела 1 и готовности контекста.
В `context-review` он не выполняется. Нумерация разделов сохранена для ссылок,
она не задаёт порядок исполнения.

1. Для branch QA подтвердить frozen candidate; для stage — пользовательский merge.
2. Один раз за run выполни `QA_RUN_PREPARATION`:
   - проверь clean-state затронутых product checkout и доказанных зависимостей;
   - для каждого затронутого source root выполни Graphify `--ensure <repo>`;
   - зафиксируй SHA/content fingerprint и реальные query receipts в `context_gate_v1`;
   - используй граф именно frozen candidate; не переключай checkout ради индекса.
   Полный freshness contract — `../skills/graphify-first/SKILL.md`.
   При недоступном или неполном графе запиши typed scoped fallback до чтения.
3. Product repositories используй только read-only.
4. Получи физический root `slider-autotests` только через resolver.
5. Если preparation блокирован хотя бы одним repository, останови подготовку
   stage/runtime с точным infrastructure blocker; intake остаётся доступен.

## 1. Полный контекст задачи

Соблюдай маршрутизацию из корневого `AGENTS.md`: Bitrix-карточку читай через
проектный CLI, Wiki — через проектный read-only REST reader, свойства Figma —
через REST. Эти каналы не зависят от клиента модели. Chat/media и визуальные состояния
дополняй браузерным evidence-каналом по матрице intake; исследовательский
UI-runtime выполняй в отдельном Google Chrome debug/CDP. Явные ограничения
пользователя на канал имеют приоритет. Yandex/Edge — только проверки
совместимости по тест-плану.

Собери единый `change_analysis_basis`:

- описание Bitrix;
- результат разработчика, если опубликован: сопоставь с требованиями и точным diff;
  отсутствие или недоступность отметь отдельно, не подменяя результат требованиями;
- все комментарии виртуализированного чата до стабильного низа;
- task attachments;
- изображения с привязкой к `message_id` и их визуальный анализ;
- видео с реальным просмотром начала, середины и конца, duration/resolution;
- связанные задачи отдельным deduplicated списком;
- Wiki и Figma links со статусом `RESOLVED` или точным `BLOCKED`;
- Wiki как основной функциональный oracle, если ссылка существует;
- Figma как semantic visual/interaction oracle без pixel-perfect;
- Bitrix comments/media как уточнения, regressions и история доработки;
- exact Git/GitLab diff и attribution, если доступна готовая task-ветка/MR;
- существующее accepted/non-current покрытие в `slider-qa-docs`;
- существующие тесты и helpers в `slider-autotests`.

Перед согласованием oracle сохрани `knowledge_retrieval_v1`: полный HEAD
`slider-qa-docs`, концептуальные запросы к четырём каноническим knowledge
artifacts, фактические receipts канала поиска, выбранные и отклонённые stable IDs с причиной.
Если подходящей принятой записи нет, укажи `NO_MATCH` и evidence; если поиск
недоступен, `BLOCKED` не разрешает `ORACLE_READY`. При смене docs SHA или
выбранного ID пересчитай context basis и выполни delta-review.

Не начинай product verdict, если supported requirements/design links не
классифицированы или `chat_scan.stabilized != true`. Каналы intake и глубина
media/link traversal определяются фазой READINESS skill; ограничения
пользователя на IAB имеют приоритет над fallback.

Сначала полностью инвентаризируй источники: каждый checklist item,
comment, attachment/media, Wiki/Figma link и уточнение пользователя получают
ID, hash и status. Заголовки имеют `kind: HEADER`, `actionable: false` и не
входят в denominator. Затем подробно прорабатывай только текущую вертикальную
волну; полный test design всех строк не задерживает первый runtime-result.

### Проверка контекста до runtime

Один первичный проход: полнота inventory → атомарные требования → сравнение
формулировок Wiki/Bitrix/Figma → ожидаемые результаты → вопросы владельцам.
Wiki задаёт функциональный oracle, Figma — visual/interaction expectation;
не устраняй конфликт молча приоритетом источника или текущим кодом. Для каждого
вопроса укажи цитаты/source ID, затронутые требования и что требуется решить.
Разрешение противоречия требует ответа аналитика/ответственного владельца с
provenance. Явно исключённый scope требует причины и такого же evidence.

Используй `context_review` по state contract. Готовность требует полного
inventory и отсутствия существенных неопределённостей всех обязательных строк;
редакционные неточности без влияния на expected result фиксируй отдельно.
Figma здесь проверяется на полноту состояний/описаний и согласованность, а не
на совпадение с runtime. Browser baseline и visual gate остаются в testing.
Не требуй полной карты кода и всего test design заранее, но начинай поиск
рисков и подготовку тест-кейсов при доступном source уже в context-review.

Если готовая task-ветка/MR доступна, дополнительно проверь её соответствие
требованиям read-only: exact repository/base/head SHA и diff attribution.
Не переключай канонический stage на task-ветку и не переиндексируй его ради
предварительного review. Relations — через Graphify с подходящими SHA/content;
точный branch-specific diff можно читать через Git/GitLab без утверждения,
что stage index описывает эту ветку. Недоступный source gate отмечается как gap
code review, но не блокирует независимое чтение требований.
Для Редактора анализируй обе части монолита, Editor и Flask; недоступную часть
фиксируй как gap неполной модели. По требованиям, exact diff, зависимостям и
существующему покрытию формируй проверяемые гипотезы в общем `hypothesis_ledger`
параллельно подготовке тест-кейсов, до runtime. Эти гипотезы перейдут в testing
без повторного intake; deploy и runtime требуют отдельных действующих разрешений.
В state сохрани `code_review`: status REVIEWED/UNAVAILABLE/NOT_REQUESTED,
reason, evidence_refs и candidate SHA при REVIEWED. Недоступность кода не
маскируй как проверенную реализацию. Source-only расхождения — замечания
реализации или гипотезы, не подтверждённые runtime bugs.

Для уже смерженной задачи используй доказанный MR/commit diff в stage;
повторный merge и автоматический revert не требуются. Для нескольких
компонентов (например Converter + Editor) фиксируй версии раздельно.

`context-review` заканчивается одним результатом готовности и списком вопросов,
без product PASS/FAIL, приёмки и delivery. Если выявлено однозначное отсутствие
обязательной реализации, укажи отдельно «требования готовы, реализация требует
доработки»; не выдавай готовность требований за рекомендацию принять продукт.

Для `testing` выполни delta-review исходных источников по ID/hash. Если review ещё
нет, сначала выполни его здесь, даже если merge уже CONFIRMED. При готовности
переходи к разделу 0, затем runtime-readiness и разделам 2–конец. Для stage-пути без merge
верни WAITING_STAGE_MERGE; при известном отсутствии deploy — WAITING_DEPLOY для
зависимых runtime-сценариев (source analysis доступен). Optional runtime marker
не становится обязательным gate. После ревёрта прежние runs не current.
Повторять полный intake/review без delta запрещено; уточнение меняет только
зависимые строки и последующий test basis.
Неизменённые источники сохраняют прежний provenance; невозможность проверить
изменения отражай как typed gap. Инструментальные улучшения, не блокирующие
текущую задачу, отложи в `skill_review_observation`.

## 2. Модель реализации и поведения

Сначала используй `graphify-first`, затем читай необходимые exact fragments.

Анализ охватывает **все связанные репозитории**, а не только ветку задачи:
фронтенд (Редактор), бэкенд (flask), конвертер. Для каждого узла и ребра укажи
репозиторий, `file:line` и символ; backend-контракт (endpoint → request/response
→ валидация → коды и тела ошибок → персистенция) обязателен, если поведение его
использует. Graphify query и необходимые get_node/get_neighbors/shortest_path
выполняются по каждому репозиторию отдельно; анализ только фронта или только ветки считается неполным.

Построй `source_behavior_map`:

```text
UI entry
→ handler/action
→ store/model/service
→ request/API
→ persistence/DB/JSON
→ hydration/reload
→ DOM/user-visible projection
→ error/recovery
```

Зафиксируй:

- классы, функции, методы и связи;
- целевые алгоритмы;
- входные данные и состояния;
- выходные данные и side effects;
- разрешённые и запрещённые переходы;
- типы объектов/режимы/роли;
- persistence и isolation boundaries;
- существующие unit/component/API/UI contracts.

Source показывает реализацию, но не подменяет expected result из требований.

При построении карты определить применимость __SLIDER_QA__ и TanStack
Query/Suspensive наравне с DOM/CDP/API/DB. Использовать
[выбор диагностических каналов](../skills/slider-runtime-characterization/references/react-query-reference.md#выбор-и-учёт-диагностических-каналов).
Не предполагать наличие Suspensive по одному пакету TanStack Query.

## 3. Раннее наблюдение runtime

До исчерпывающей матрицы тестов выполни небольшой набор безопасных
characterization probes по основным entry points и переходам.

Используй подходящие каналы:

- пользовательское действие в UI;
- DOM/accessibility tree;
- passive CDP и console/network;
- API response;
- persisted presentation JSON;
- DB read-back, если допустимо;
- reload/reopen;
- артефакты export/import.

Для выбранных гипотез заполнить `observation_channels` в существующем evidence
manifest: канал, цель, PLANNED/USED/NOT_APPLICABLE/UNAVAILABLE, причина,
evidence_refs и альтернатива. __SLIDER_QA__ и доступные query/mutation states
используются как read-only диагностика, не как пользовательское действие.
До выполнения статус PLANNED; USED ставить только после фактического наблюдения.
Недоступность вспомогательного канала не блокирует независимую UI/Network проверку.

Запиши actual behavior без преждевременного PASS/BUG. Первый исполняемый probe
должен появиться до повторного полного design review и не позднее 60 минут от
начала testing runtime-readiness, если oracle/runtime readiness не блокированы.
Ожидание ответов в context-review и merge/deploy в этот бюджет не входит. Для UI повторяй
реальный жест пользователя; DOM/CDP/API/DB служат read-back, а не заменой.

## 4. Гипотезы

Используй и дополни ранее начатый `hypothesis_ledger`. Каждая гипотеза должна быть опровержимой:

```yaml
hypothesis_id:
requirement_or_risk:
preconditions:
action:
expected_result:
observed_basis:
independent_readback:
confirmation_signal:
falsification_signal:
alternative_explanations: []
experiment:
status: PROPOSED
```

До product-bug classification проверь альтернативные данные, timing/render
convergence, locator/automation drift, auth/session isolation и правильность
oracle.

## 5. Test design

Используй `$slider-test-design` и QA methodology retrieval. Выбирай техники по
структуре риска:

- requirements-based testing;
- equivalence partitioning;
- boundary values;
- decision tables;
- state transitions;
- positive/negative testing;
- pairwise после обязательных risk seeds;
- metamorphic relations;
- persistence/reload;
- semantic visual checks;
- при наличии Figma: точный frame/version, матрица `viewport × state × data`,
  разделение visual/behavior/accessibility oracle и computed-style/DOM
  evidence спорных параметров; `figma_evidence_v1`, отдельные counters
  visual/behavior/accessibility по каждой группе и запрет считать semantic
  coverage visual automation;
- defect-based regression.

Для каждого сценария укажи requirement/risk, technique, primary layer,
expected result, independent evidence, automation fit и v4 test-data contract:
class, fixture_id, owner, mutation_policy, cleanup и parallel_safety. Для P0/P1
добавь `test_design_basis`; methodology provenance не заменяет product oracle.

Ориентир волны — 5–10 атомарных требований, не обязательный минимум:
для маленькой задачи, остатка или отдельного риска допустимы 1–4.
`oracle → source nodes → runtime → automation → targeted result → status`.
Следующую волну начинай после terminal classification предыдущей:
`PASS|KNOWN_XFAIL|NEW_DEFECT|ORACLE_BLOCKED|NOT_AUTOMATABLE|EXCLUDED`.

Распредели проверки по fastest sufficient layer:
`unit → component → API → UI → E2E → manual visual`. Не дублируй store rule
браузером без integration risk. Не объявляй coverage достаточным только по
числу tests; все значимые classes/transitions/boundaries должны иметь test,
terminal gap или доказанное исключение.

## Поиск рискованных сценариев при testing кандидата

В каждом обычном testing Controller строит risk-based scenario ledger в общем
 task state и slider-context текущей задачи: требование/инвариант, source refs,
риск, триггер, ожидаемый результат, существующее покрытие и приоритет.
Рассмотри позитивные и негативные классы, границы и экстремумы, переходы
состояний, сохранение/reopen, права, async/race и смежные пути по применимости.
Комбинации сокращай pairwise; обоснуй исключения, не расширяй task scope.

Для выбранных достижимых гипотез Controller явно вызывает $qa-bug-hunt как
внутренний шаг testing. Отдельная команда пользователя для вызова не нужна:
разрешённый testing включает поиск рисков и проверку гипотез. Это не новая
фаза и не альтернативная точка входа: вход только QA-LAUNCH.md.
Без подтверждённого candidate или независимого oracle runtime не запускать;
фиксировать WAITING_DEPLOY либо ORACLE_GAP/BLOCKED зависимого сценария.

Используй общий task state, candidate SHA, scenario/hypothesis IDs и evidence;
не создавай второй verdict или отдельную очередь задачи. Волны до трёх гипотез
— только способ планирования. Finding не завершает проверку остальных рисков.
Существующие доказанные сценарии переиспользуй; probe нужен только при пробеле
покрытия и не заменяет воспроизведение пользовательскими действиями.

Действуют текущие automation/delivery approvals. Внутренний вызов не даёт
нового deploy, product write, merge, push, приёмки или расширения scope.
Автотесты в пределах согласованного IMPLEMENT не требуют повторного approval;
write-set за его пределами требует отдельного разрешения. Результаты сохраняй
по мере получения; cleanup выполняй по lifecycle задачи, не удаляй evidence
активного FAIL/BLOCKED после отдельной волны.

До verdict у каждого выбранного риска есть terminal classification или явный
непроверенный сценарий с причиной, владельцем и trigger продолжения. Не выдавай
BLOCKED/неисполненное за PASS. В completion review укажи рассмотренные риски,
проверенные гипотезы, подтверждённые дефекты, отклонённые гипотезы, gaps и evidence.
Эффективность оценивай по фактическим результатам и затратам при наличии timestamps;
число probes или загруженный навык сами по себе успехом не являются.

## 6. Контролируемые эксперименты

Для каждой выбранной гипотезы выполни эксперимент с:

- отдельным non-admin аккаунтом при параллельном запуске;
- отдельным browser process/context;
- disposable presentation/data;
- точными действиями пользователя;
- machine-observable oracle;
- независимым read-back;
- повторяемым cleanup.

Классифицируй результат:

```text
MATCH
PRODUCT_BUG
TEST_BUG
AUTOMATION_DRIFT
TEST_DATA_LIMITATION
INFRASTRUCTURE
ORACLE_GAP
TESTABILITY_GAP
```

Одна находка не останавливает независимые сценарии. Разовое поведение не
становится багом. Подтверждённый product bug требует повторного runtime,
точного независимого oracle, пользовательского воспроизведения и manual package;
неизвестную root cause укажи отдельно, она не отменяет подтверждённый дефект.

## 7. Permanent automation

Перед записью нового теста через Graphify найди существующие сценарии,
fixtures и helpers в `slider-autotests`. Для каждого обязательного сценария
зафиксируй `reuse | extend | new` и причину по oracle: переиспользуй или
расширь подходящий тест, новый создавай только для непокрытого поведения.
Не начинай каждый task со своего временного UI-скрипта, если уже есть
исполняемый сценарий с нужным входом, network evidence и cleanup.

Конвертируй подтверждённый сценарий в постоянный тест, если есть:

- стабильный public seam;
- контролируемые данные;
- machine-observable oracle;
- диагностический evidence;
- безопасный cleanup;
- приемлемая стоимость сопровождения.

Для известного дефекта используй `xfail(strict=True, raises=TypedDefect)`.

В permanent automation сохранить полезные наблюдения выбранных каналов и
ожидания конкретной операции. Не подменять результат снимком QA API, query
success или принудительным обновлением кеша; durable state требует read-back.
Не используй `.first()`, `.nth()`, force click или DOM bypass для обхода
неоднозначности UI.

Независимые исследовательские product runtime-сценарии выполняй конкурентно при
доказанной изоляции. Последовательны смена candidate, зависимые шаги и конфликтующие
данные. `runtime_workers` ограничивает конкретный прогон, а не все задачи и сессии;
явный пользовательский лимит сохраняется. Во время разработки запускай targeted selectors. После завершения набора
выполни concurrency smoke на том же числе workers: отдельные non-admin
аккаунты и BrowserContext, login, navigation и короткий read-only сценарий.
При FAIL выбери serial либо доказанно допустимое меньшее число workers. Только
после успешного smoke используй выбранный параллелизм. В testing сведи адресные
результаты без повторного aggregate. После проверки интеграции зафиксируй
READY_FOR_MERGE. Итоговый PASS — только после stage-regression.

Для Figma scope перед delivery обязателен Independent Reviewer checkpoint:
frame-level inventory, `figma_source_export`, `reviewed_browser_baseline`,
`runtime_actual_and_diff`, critical CSS/property ledger, targeted run каждой
группы и один `current_acceptance_run`. Старые невалидные прогоны укажи только
в `historical_invalid_runs`. При незавершённом visual gate,
отсутствующем review receipt или `unclassified != 0` полная приёмка остаётся
`INCOMPLETE`; handoff с точными gaps разрешён. Dirty owned diff до разрешения
delivery — `AWAITING_DELIVERY_APPROVAL`, не незавершённый product gate.
Independent Reviewer проверяет техническую полноту; human approval нового
browser baseline требуется отдельно и не заменяется agent review.

## 8. Verdict и delivery

Controller, а при участии Reviewer также Reviewer, проверяет observation_channels:
нет оставшихся PLANNED; каждый USED имеет evidence_refs текущего basis;
NOT_APPLICABLE/UNAVAILABLE обоснованы и обязательные oracle проверены другим
разрешённым способом либо отражены как gap. Не требовать использования всех
инструментов. Проверка списка каналов не заменяет product evidence.

Верни один product-first verdict:

```yaml
qa_contract_version: 4
verdict: FUNCTIONAL_PASS | READY_FOR_MERGE | PASS | FAIL | IN_PROGRESS | BLOCKED
technical_blocker: null # BLOCKED_DEPLOY | BLOCKED_MERGE_CONFLICT до verdict
known_findings: []
acceptance: PENDING | ACCEPTED
delivery: AWAITING_DELIVERY_APPROVAL | READY | COMPLETE
tested: []
not_tested: []
bugs: []
residual_risks: []
hypotheses:
  confirmed: []
  refuted: []
  blocked: []
automation:
  added: []
  reused: []
  gaps: []
runs:
  targeted: []
  aggregate:
docs_delta: none | current | non-current
cleanup: clean | blocked
```

После приёмки и merge принятого покрытия в `slider-autotests/main` сформируй
`knowledge_delta_v2` и решение `UPDATE`, `MERGE`, `SUPERSEDE` или `SKIP`.
Публикуй только проверенный task-neutral результат в `slider-qa-docs/main`.
При `FAIL/REWORK_REQUIRED` или техническом blocker сохрани findings и retest
conditions в task-state и ignored `.reports/` до отдельной приёмки. Raw traces и
неподтверждённые гипотезы не публикуй.

Перед delivery проверь state gate, exact remote/project/branch, owned diff,
preview и rollback. `NONE` не разрешает доставку в `main` или публикацию docs. `ON_PASS` не
разрешает delivery при `FAIL` или техническом blocker; human acceptance и разрешение на Git
раздельны. Известные findings и новые дефекты классифицируй по фазе VERDICT
skill, не по одному pytest counter. Не повторяй aggregate ради delivery,
если SHA/dirty-diff fingerprint тестов и product basis не изменились.

Заверши `knowledge_delta_v2`, `qa_control_baseline_check`,
`artifact_cleanup` и `skill_review_observation`.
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
См. `../references/knowledge-promotion-contract.md`.

Controller отвечает за QA-задачу целиком и остаётся единственным writer итогового
task-state и verdict. В каждый момент по карточке работает один исполнитель.
Минимальный `coordination_plan` содержит Controller (`SINGLE_WRITER`).
При выдаче сценария и возобновлении применяй [контракт задания и checkpoint](../skills/slider-qa-loop/references/product-signal-first.md); он действует и в прямом режиме.
Read-only `context-collector` и Reviewer (`independent-reviewer`) назначаются адресно: для
объёмного intake, спорного oracle или независимой проверки рискованного результата.
При их назначении участники различаются; collector передаёт hash-bound handoff
и не выполняет product runtime. До verdict нужны `COMPLETE` receipts только
назначенных ролей. Если collector не назначен, intake и delta-review выполняет
Controller через разрешённые каналы. Последовательны смена candidate и зависимые
шаги; независимые проверки выполняются конкурентно при изоляции данных.
Поиск рискованных сценариев обязателен внутри testing. Controller явно вызывает
`$qa-bug-hunt` для выбранных гипотез по разделу «Поиск рискованных сценариев при testing кандидата», используя общий task state
и текущие разрешения; отдельная фаза и команда пользователя не нужны.

Новые task states сохраняют `schema_version: 5`; backend — `native-subagents`.
Прямые API-вызовы других моделей запрещены. OpenCode — только по прямому запросу
пользователя в указанной им ранее использованной сессии; модель настраивает
пользователь. Недоступность обязательного источника даёт `BLOCKED_CONTEXT_GATE`;
отсутствие необязательного участника не является блокировкой.

Для каждого использованного context/runtime-канала сохрани tool-health receipt.
Chrome/Chromium должен пройти автоматический preflight и чистый повторный старт
после recovery; ручное действие пользователя не доказывает автономность. Если
повторный сбой блокирует обязательный сценарий, выполни узкое исправление
инструментария и его контрактную проверку до продолжения product runtime.
Список карточек — очередь. Для каждой веди свой scope, verdict, acceptance и
delivery. При доработке сохрани ветку в GitLab, checkpoint и останови этап до
начала следующей карточки. Сразу после verdict подготовь готовое к копированию
сообщение для карточки Битрикс: вердикт, кандидат, сборка, ключевые результаты,
непроверенные сценарии; публикует пользователь.

Статус пользователю: `ACTIVE` только при реально выполняемой команде,
`ANALYZING` при разборе результата, `PAUSED` без активного хода, `BLOCKED` с
точным условием и `COMPLETE` после terminal результата. Сообщай о смене фазы
и не реже чем раз в 60 секунд активной работы. Длительные команды запускай
с неблокирующим получением результата, чтобы сохранять связь с пользователем.
Это не повод повторно опрашивать watchers, запускать update или продуктовые тесты.

## Финальный ответ и handoff

Перед финальным ответом выполни completion review по AGENTS.md#завершение-задачи:
ретроспектива обязательна без отдельного запроса, также при BLOCKED и паузе.
После доставки автотестов, публикации принятой QA-документации и cleanup выполни
[ретроспективный анализ телеметрии и качества работы](../../../docs/agent-telemetry-evaluation.md#ретроспектива-после-закрытия-qa-задачи).
До cleanup подготовь компактный санитизированный оценочный срез; не удерживай
сырой пакет задачи ради анализа. Это не новый gate приёмки, не повтор QA и не
разрешение автоматически менять verdict. Для ещё активного этапа — только
промежуточная оценка, отсутствие финального результата не является ошибкой.
Сохрани незавершённые обязательства; knowledge_review заполняй по необходимости после verdict. При compaction передай
последние ограничения, approvals и отозванные разрешения; восстановление требует
сверки с актуальными правилами, а не автоматического продолжения старых approvals.

## Регулярный маршрут

Новый обычный запуск использует `workflow_profile: regular-task-v1` и
[единый evidence contract](../references/regular-task-contract.md). Валидатор запускается с `--regular`;
исторический state мигрируется перед продолжением, не переписывая старый evidence.
Источник реализации не является oracle, HTTP 200 не отменяет функциональный баг.

## Candidate после context-review

В context-review получи из карточки/чата существующую ветку разработчика,
проверь актуальный полный remote SHA и сохрани deployment_candidate_v1
с receipt и статусом WAITING_USER_CONFIRMATION. Выдай candidate для деплоя
на стенд; сборку запускай только по отдельному подтверждению пользователя.
После успешного deploy жди отдельного запуска testing; не начинай его автоматически.
Деплой ветки на стенд не означает merge в Git-ветку stage.

## Короткий цикл и white-box техники

White-box применяется всегда и по максимуму (директива владельца 2026-10-30):
структурные проверки — обязательный шаг тест-дизайна каждой задачи, по риску
выбирается только глубина. Выведи значимые ветви, условия, границы, циклы,
состояния и сохранение из графа Graphify затронутых узлов всех связанных
репозиториев и точного diff кандидата по правилам
[адресной white-box практики](../references/white-box-testing-practice.md)
(таблица «элемент кода → проверка»); каждой значимой ветви — проверка или
обоснованный пропуск в отчёте. Runtime-верификация — через e2e MCP,
persistence — независимым read-back из БД, ошибки стендов — из Elastic QA.
Цикл: требование → адресное исследование → эксперимент → классификация →
постоянный тест → verdict. Переиспользовать неизменные требования, candidate,
fixtures и тесты; delta-review нужен только для изменившегося основания.
Дополнительные инструменты и глубина (полный перебор комбинаций, m±1,
мутации) выбираются по риску; сама техника — обязательна.

## Проверка правки и смежный регресс

В testing сначала завершить набор `change`, затем набор `adjacent` по принятому
контракту qa-docs и доказанным зависимостям. Для каждого сценария обязательны
`reuse_review` (reuse/extend/new с inventory и причиной), `oracle_review`
(сравнение ожиданий; изменение только с REQUIREMENT_CHANGE) и execution receipt.
Смежный сценарий связывается с qa_baseline и точным docs SHA. Нельзя ослаблять
ожидания ради PASS. Пустой смежный набор требует impact evidence и причины.
Канон полей и gates — `agents/slider-ai-qa/references/regular-task-contract.md`
от корня control-plane; валидатор запускается с `--regular`.
