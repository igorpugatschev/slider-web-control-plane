---
name: slider-qa-loop
description: "QA задачи Slider AI: context-review требований и кода, testing подтверждённого candidate с test design и verdict, затем отдельный адресный stage-regression. Используй при ведении QA-задачи от контекста до verdict."
---

# Slider QA Loop

Для новой карточки пилот RAG включён по умолчанию (`RAG: ON`); `RAG: OFF` — контроль без RAG. При продолжении сохрани прежний режим. В OpenCode выполни `--enter-phase` до Graphify, Битрикса и исходников. Следуй разделу «Измерения пилота» в `docs/slider-ai/qa-knowledge-mcp.md`: при ON используй `rag_explore` и `rag_affected` с собственным `session_id`.
При старте и после compaction проверь `.reports/grace7-pilot/repeat/config.json`: если включён с даты `from`, выполни промты 15–16 из `grace7-pilot-prompts.md`; сохрани GRACE7, путь и gaps в handoff. Пауза карточки не выключает пилот.
## Основной маршрут Редактора

До выбора данных и автотестов пройди [выбор инструментов Редактора](references/editor-debug.md) по `config/editor_debug_capabilities.json`, включая ретест.
Перед назначением testing читай `docs/slider-ai/editor-qa-levels.md` от корня
control-plane: exact candidate на olddev → исследование, дефекты и стабильные
автотесты → пользовательский merge и сборка stage → приёмочный stage-regression
тем же целевым набором плюс риски интеграционной delta → приёмка и доставка.
Локальный стенд не использовать до отдельного распоряжения, включая Docker и
ранее назначенные маршруты ниже. Новый DOM/drag-харнесс не заменяет регресс.
В назначенном режиме оркестратора Controller сам runtime не выполняет:
делегирует, проверяет evidence, принимает ручные результаты и ведёт итоговый
state/verdict. Прямой исполнитель-контролёр может выполнять runtime сам.
Перед каждым возобновлением QA и перед `stage-regression` обязателен [расчёт остаточного покрытия](references/post-merge-and-build-failure.md#расчёт-остаточного-покрытия).
Сохрани расчёт в checkpoint до [выдачи задания и первого сценария](references/product-signal-first.md).
В OpenCode с `QA-LAUNCH.md` выполняй обязательный сбор из `QA-METRICS-REQUEST.md`; на выходе сверь квитанцию по `docs/agent-telemetry-qa-flow.md` и сообщи статус `metrics.collection`.
Пользовательская инструкция: `docs/slider-ai/qa-user-guide.md`.

## Назначенный локальный интеграционный маршрут

При `route: local-stage` следуй `docs/slider-ai/local-stage-regression.md` от корня
control-plane; промпт — `agents/slider-ai-qa/prompts/slider-qa-local-stage-regression.md`.
Явная команда пользователя на этот маршрут разрешает локальную подготовку/testing
списка задач и общий интеграционный регресс в disposable-клоне, с обычными merge
точных SHA и сохранением коммитов разработчиков. Это исключение из запрета product
batch ниже; исходный product-клон и ветки разработчиков остаются read-only.
Не смешивай локальные результаты со стендовыми verdict. Продвижение в удалённый
stage и сборка olddev требуют отдельных команд на конкретный candidate.
Первый назначенный пилот включает согласованный пакетный регресс olddev после
подтверждённого deploy; это исключение из целевого регресса ниже.
Если runtime уже ведёт OpenCode, продолжает его владелец без параллельного writer. Для входа, работы каждого навыка и выхода обязателен раздел «Контракт QA: вход, работа навыка и выход» в `docs/slider-ai/slider-autotests/slider-context-storage.md` от корня control-plane: общая БД, `list_stages` → `get_stage`, snapshot/permissions, intake с `scope_id`/`session_id`, сохранение результатов по мере получения, rebase с повторным review, checkpoint и complete/stop. `.reports/` и task-state schema 5 не остаются единственной копией контекста; ACK не даёт product PASS, приёмку, deploy/merge или разрешение следующего этапа.

## Готовность локального стенда Редактора

Перед целевым testing на локальном стенде подтверди на проверяемой версии
полный путь: вход → дашборд → создание обычной презентации → сохранение →
повторное открытие. Используй собственную тестовую презентацию текущего
аккаунта с различимым содержимым; после открытия проверь его сохранность.
Прямая ссылка в редактор и копия шаблона не заменяют этот пользовательский путь.

Зафиксируй SHA, окружение, ID созданной презентации и evidence результата.
Дождись завершения сохранения и открывай ID, возвращённый сервером; при
неоднозначном результате сопоставь отправленные данные, ответ и независимое
повторное чтение. Успешный HTTP-ответ сам по себе не доказывает сохранность.
После смены ветки или версии повторно подтверди готовность стенда до целевых
сценариев: конфигурация proxy также меняется вместе с исходниками.
Если путь не работает, останови зависимые сценарии с `BLOCKED` и точным
trigger продолжения; обход не считается подтверждением готовности стенда
или доказательством дефекта проверяемой задачи.

## Три отдельно запускаемых этапа

Каждый этап запускается отдельно, без наследования approvals; в OpenCode Controller фиксирует вход и выход по [правилам фаз](references/phases.md#границы-этапа-в-телеметрии).
1. `context-review`: собрать контекст, согласовать scope; искать риски и гипотезы параллельно тест-кейсам по доступному source монолита Editor + Flask.
   Записать их в `hypothesis_ledger`, не объявляя багами; handoff без сборки, runtime и следующего этапа.
2. `testing`: ошибка deploy даёт `BLOCKED_DEPLOY`; после успешного deploy
   проверить ветку до `FUNCTIONAL_PASS` или `FAIL` и выдать краткий отчёт. Любую сборку olddev,
   включая повторную и stage, запускать только по отдельной явной команде
   пользователя на конкретный candidate. Команда «тестируй» и прежние approvals
   этого не разрешают. Вариант деплоя по умолчанию — `olddev` (сборка стенда) —
   `scripts/editor-deploy.sh --target olddev --frontend-sha <frontend-sha> --backend-sha <backend-sha>`
   (`editor-build`). Вариант `local` (`scripts/editor-deploy.sh --target local`,
   evidence `deployment.target=local`, режим `native-local` или `docker-sandbox`) —
   только в крайнем случае по отдельному распоряжению пользователя.
   Без команды — WAITING_DEPLOY; использовать уже
   подтверждённый подходящий deploy можно. Ack/timeout не terminal evidence.
   Карточки выполняй по очереди: сохрани checkpoint и заверши или останови текущий этап перед началом следующей. Если нет явной паузы пользователя, продолжи разрешённую очередь без напоминания. Разрешения действуют только для перечисленных кандидатов; новый SHA или повторная сборка требуют отдельной команды. Не меняй стенд с pending build, не выполняй stage merge или delivery в main.
   До merge сведи актуальные результаты по сценариям и профилям. Перед передачей пакета рассчитай остаток. Повторяй только недостающее и затронутое.
   Подготовь MR (шаг 3) и [закрепи пакет и результаты](references/post-merge-and-build-failure.md#передача-регрессионного-пакета).
   **Непосредственно перед передачей MR пользователю для слияния** перечитай в `slider-context` последний запуск `testing` этой карточки.
   Передавай MR только при `COMPLETED` и закреплённом вердикте `READY_FOR_MERGE` для текущего кандидата. Иначе останови передачу и сообщи причину и следующий шаг.
   Приёмка следует за успешным `stage-regression` на подтверждённой сборке. Доставка в `slider-autotests/main` и публикация QA-документации требуют приёмки и прохождения проверок доставки.
   Решения `testing` ограничены: готовить MR, зафиксировать наблюдение отдельной задачей, запустить следующий deploy, приостановить очередь.
3. `stage-regression`: MR задачи (ветка задачи → `stage`) готовит QA-агент.
   Описание MR заполняется строго по формату из
   `docs/slider-ai/mr-description-format.md`: блок «Состав коммитов» перечисляет только
   диапазон `origin/stage..<branch>` — коммиты, которые реально вливаются,
   с SHA, датой, автором, заголовком и маркерами `[~]`/`[+]`/`[-]`/`[!]`;
   в «Как проверено» указывается проверенный SHA кандидата; в описании есть
     ссылка на задачу; исполнитель MR — всегда Игорь Пугачёв (`assignee`). Если MCP не поддерживает операцию или параметр, используй [MCP → API](references/mr-channel-fallback.md): разрешения, безопасный токен, проверка результата.
    Слияние выполняет пользователь; QA его не выполняет и не повторяет.
    Подтверждённый конфликт останавливает promotion: зафиксировать
    `execution.status: BLOCKED`, `technical_blocker: BLOCKED_MERGE_CONFLICT`,
    вернуть задачу разработчику; unit/build остаются `NOT_RUN`.
    Дождаться подтверждения merge и успешной сборки stage, сверить SHA/runtime/readiness.
   Сравни сборку с кандидатом. В остатке выдели обязательный пакет и дополнительные проверки затронутых путей с указанием изменения и риска.
   Выполни пакет единым прогоном на подтверждённой сборке `stage`, дополнения проверь адресно. Замерь время по `docs/agent-telemetry-qa-flow.md`.
   Полный повтор QA-loop/aggregate всех процессов запрещён без отдельного поручения.
   После успешного регресса и приёмки пользователем — gates доставки автотестов,
   merge/push в `slider-autotests/main` и [обновление QA-вики](references/phases.md#обновление-qa-вики-по-функциональности).
   Затем — cleanup только собственной task-ветки после проверки достижимости HEAD.

### Пост-мерж и отказ сборки stage
Пост-мерж флоу карточки (build receipt → тег `STAGE` → стадия «Тестируется»),
отказ сборки `stage`, revert и повторный цикл, а также подтверждение runtime
identity при отсутствии маркера —
`references/post-merge-and-build-failure.md`.

Пользовательская приёмка и автоматический verdict — отдельные факты.
Перед `FAIL` на testing или stage-regression свяжи вердикт с двумя наблюдаемыми
воспроизведениями на проверенном кандидате: `failure_revision_id` по разделу
«Перед записью продуктового FAIL» в `agents/slider-ai-qa/references/bug-report-contract.md`.
Невыполненные сценарии не становятся PASS; при `FAIL` регресса сохранить
active ветку и trigger. Merge conflict до регресса — `BLOCKED_MERGE_CONFLICT`.
Статусы Битрикса не менять.
Объём тестирования — требования задачи и доказанные зависимости; пять техник
тест-дизайна применять по смыслу, без декартова раздувания прогонов. Указывать
непроверенные сценарии и риски. Сборка и product merge не входят в delivery
разрешения для QA-репозиториев.

В `testing`: полное покрытие → `FUNCTIONAL_PASS`, успешная интеграция → `READY_FOR_MERGE`.
Подтверждённый дефект → `FAIL`. Итоговый `PASS` — только после `stage-regression`.
При пробелах и scenario `BLOCKED` сохраняй `IN_PROGRESS`. Блокеры задачи до verdict:
`BLOCKED_DEPLOY` или `BLOCKED_MERGE_CONFLICT`. Подготовь сообщение для Bitrix
с verdict, FE/BE SHA, сборкой, окружением, результатами и gaps; публикует пользователь.

## Назначение

Назначаемый пользователем маршрут Docker → stage
(`docs/slider-ai/sandbox-to-stage.md` от корня управляющего репозитория)
выполняется на `qa-mac`: context-review/testing и переносимые автотесты
в Docker, затем целевой stage-regression после пользовательского merge и
успешной stage-сборки. Команда «подготовь и протестируй в Docker» явно запускает
обе части; одиночный context-review заканчивается handoff без runtime.
Это исключение только из обязательности olddev-сборки до локального testing.
Docker требует своего image/source/runtime/readiness receipt, локального профиля
и того же launcher; не подменяет editor-build receipt stage. Исполнитель
сверяет проверенный commit тестов по checkpoint и закрывает необходимые stage-only
gaps адресно; неизменный полный локальный цикл не повторяет. Docker/stage verdict,
пользовательская приёмка и delivery — отдельные факты.

Controller отвечает за QA-задачу целиком и остаётся единственным writer итогового
task-state и verdict. В каждый момент по карточке работает один исполнитель.
Минимальный `coordination_plan` содержит Controller (`SINGLE_WRITER`).
Read-only `context-collector` и Reviewer (`independent-reviewer`) назначаются адресно: для
объёмного intake, спорного oracle или независимой проверки рискованного результата.
При их назначении участники различаются; collector передаёт hash-bound handoff
и не выполняет product runtime. До verdict нужны `COMPLETE` receipts только
назначенных ролей. Если collector не назначен, intake и delta-review выполняет
Controller через разрешённые каналы. Смена product candidate и зависимые шаги
runtime остаются последовательными; независимые проверки на подтверждённой
сборке проектируются асинхронно по контракту скорости и переносимости
`../slider-test-design/SKILL.md`.
В testing Controller ищет риски по требованиям, exact diff, зависимостям и покрытию:
позитивные и негативные пути, границы, состояния и сохранение данных. Для выбранных
достижимых гипотез явно вызывает `$qa-bug-hunt` внутри testing с общим
`hypothesis_ledger`, candidate и текущими разрешениями; отдельная команда
пользователя и отдельная фаза не нужны. Нет гипотез — фиктивный вызов не нужен;
непроверенные риски остаются явными. Находка не останавливает независимые
обязательные проверки; stage-regression остаётся адресным.

Новые task states сохраняют `schema_version: 5`; backend — `native-subagents`.
Прямые API-вызовы других моделей запрещены. OpenCode — только по прямому запросу
пользователя в указанной им ранее использованной сессии; модель настраивает
пользователь. Недоступность обязательного источника даёт `BLOCKED_CONTEXT_GATE`;
отсутствие необязательного участника не является блокировкой.

Controller ведёт `tool_health_receipts` для реально использованных каналов.
Для Chrome/Chromium обязательны автоматический preflight, точный симптом,
штатная recovery-попытка и evidence чистого повторного запуска. Ручное закрытие
пользователем окна crash recovery не считается успешным инструментальным
сценарием. После повторного сбоя исправь доказанный blocker узко и выполни
контрактную проверку; `AUTH_BLOCKED` не переименовывай в `PASS`.

Каноническая последовательность находится в
`../../prompts/slider-qa-task-full-cycle.md`, а единый state и gates — в
`../../references/slider-qa-task-state.md`. Один Controller ведёт один state и
ведёт одну карточку за раз. Отложенная карточка сохраняет свою ветку в GitLab.
Параллельные исполнители разрешены для работы вне карточек Битрикс.

Default skill chain:

```text
context-engineering
→ slider-test-design
→ slider-api-testing ИЛИ slider-ui-testing
→ $qa-bug-hunt для выбранных достижимых гипотез внутри testing
→ inline triage по фазе 3 при failure
→ компактный completion gate
```

## Режимы

| Mode | Цель | Prompt |
| --- | --- | --- |
| `context-review` | Проверка контекста до runtime независимо от merge | `slider-qa-task-full-cycle.md`, раздел 1 |
| `testing` | QA ветки до verdict; без автоматического перехода к delivery | `slider-qa-branch-deploy-testing.md` |
| `stage-regression` | Целевой регресс правок и смежных путей после пользовательского merge, затем delivery | `references/post-merge-and-build-failure.md` |
| `stage-coverage-audit` | Предварительный регресс ранее проверенной задачи | `slider-qa-stage-coverage-audit.md` |
| `verified-audit` | Регресс принятого контракта на dev | `slider-qa-verified-audit.md` |
| `released-sync` | Синхронизация доказанного release | `slider-qa-released-sync.md` |

Специализированные audit/sync/performance prompts запускаются только явно и не
расширяют default `testing` route.

## Входное условие: подготовка пользователя

Полный контракт подготовки входа, допустимые кандидаты и запреты —
`references/input-conditions.md`. Прочитай его до фазы 0, если задача пришла
без подтверждённого deploy, с неоднозначным SHA, в обход обычного маршрута или
с неполным контекстом.

Перед вердиктом проверь `related_tasks` и ссылки на другие карточки: работа
может вестись на ветке связанной задачи, а конфликт со `stage` быть намеренным
(линия MVP). Конфликт merge сам по себе не является вердиктом задачи.

Основной путь — существующая ветка разработчика с frozen SHA, одна задача
на runtime. См. ../../prompts/slider-qa-branch-deploy-testing.md и
../../references/qa-batch-contract.md. В slider-web-editor запрещено создавать
ветки, worktree или файлы. Ветка QA-задачи относится к `slider-autotests`.

`stage_merge_confirmation: CONFIRMED` нужен только для уже смерженного
legacy-пути `deploy_source: stage`. Отсутствие merge не блокирует branch QA.
До runtime обязательны точный source/deployed SHA и подтверждённый deploy.
До автоматизации и runtime согласуй минимально достаточное покрытие (`SCENARIO_APPROVAL`, `references/phases.md`):
требования → разногласия → сценарии по ролям. Отдели проверяемое действие от способа воспроизведения обращения.
Владение olddev сохраняется от начала сборки до окончания тестов; таймаут
запроса не доказывает остановку сборки и не разрешает следующий deploy.

Product source и ветки разработчиков read-only; merge в stage выполняет пользователь, автоматический revert запрещён.

Перед сменой задачи Controller сохраняет checkpoint: первая строка — scope anchor (список AC), task ID, stage/deployed
SHA, verdict, подтверждённые дефекты, terminal status всех обязательных
сценариев, активную ветку и commit автотестов, remote readback, cleanup и trigger
возобновления; phase timings (начало/конец каждой фазы) — в ignored receipt.
При FAIL ветка автотестов остаётся в GitLab до доработки и приёмки.

`context-review` использует тот же state и intake, заканчивается результатом
`READY_FOR_TESTING_AFTER_DEPLOY | NEEDS_CLARIFICATION | CONTEXT_BLOCKED`, не
product verdict. Не выполняет QA_RUN_PREPARATION, runtime, создание task-ветки,
автоматизацию или delivery даже при ON_PASS. Уже выполненный merge не мешает
этому режиму и не заменяет готовность контекста; повторный merge/revert не нужен.
Доступный точный MR/task SHA проверяется read-only по разделу 1 основного
prompt. После уточнений повторяется только delta-review.

Запуск может отдельно содержать:

```yaml
automation_approval: PROPOSE_ONLY | IMPLEMENT
delivery_approval: NONE | COMMIT_ONLY | COMMIT_MERGE_PUSH | ON_PASS
acceptance_approval: NONE | ACCEPTED | ON_PASS
runtime_workers: 1
```

`IMPLEMENT` разрешает работу в `slider-autotests`. Одна задача — одна ветка `codex/qa-<task-id>`.
В начале `testing` новой карточки, до исследования на стенде, переключи основной каталог: `scripts/prepare-slider-autotests-task-branch.sh <task-id>`.
Команда создаёт обычную ветку или возвращает существующую и вливает свежий
`origin/main`. Перед выходом без приёмки закоммить свои тесты и выполни эту
команду с `--park`: при возврате на доработку ветка останется в GitLab без слияния, основной каталог вернётся на `main`. При приёмке выполни слияние и доставку по правилам `AGENTS.md`, оставь основной каталог на `main`.

В `testing` до **первого task-specific pytest**, включая пробный и регрессионный
запуск, Controller последовательно: (1) фиксирует `context_gate_v1` с target/indexed SHA, доказательством свежести и
фактическими tool receipts по `graphify-first`; (2) создаёт или переиспользует
`codex/qa-<task-id>` указанным выше скриптом; (3) сверяет
source/deployed SHA. Task-specific pytest запускается только через
`node scripts/run-slider-qa-task-tests.mjs` из каталога на ветке задачи. Перед
дорогим runtime та же selection с `--dry-run` выполняет provenance/helper/
context/probe gates без `STARTED`; missing/stale helper bindings содержат
точные `source`, `symbol` и `sha256`. Framework unit/contract tests вне
продуктовой задачи этим launcher не ограничиваются.

Launcher читает ignored JSON evidence, например
`.reports/slider-qa-run/<task-id>.json`: `task_id`,
`context_gate_v1.{target_repository,target_sha,indexed_sha,freshness_evidence,
channel,tool_receipts[]}` и
`deployment.{component,mode,source_sha,deployed_sha}`. Receipt содержит
`tool`, `project_path`, `receipt_ref`; пустое поле или несовпадение SHA
блокирует запуск. Для `editor` дополнительно нужны
`deployment.status=success` и `deployment.receipt=build:<id>`; при
`deployment.mode=stage-auto-deploy` нужны `deployment.status=success`,
`deployment.build_receipt=build:<id>`, непустой `deployment.receipt` и
`deployment.evidence_ref` со ссылкой на подтверждение авто-деплоя стенда.
После авто-деплоя Flask stage на olddev следуй разделу «Обновление Flask на olddev» в `docs/slider-ai/editor-qa-levels.md`.
Для прочих сервисов достаточно `mode=stage-auto-deploy` и точного stage SHA.
Controller проверяет подлинность квитанций, на которые ссылается evidence.

Для назначенного локального testing допускается `mode=testing` и
`deployment.mode=docker-sandbox`: профиль `docker-local`, loopback origin,
image ID/receipt, source/deployed SHA и runtime/readiness evidence по указанному
выше маршруту. Launcher устанавливает BASE_URL/UI_BASE_URL песочницы.
Такой receipt не разрешён для mode=stage-regression и не подтверждает olddev.

```sh
node scripts/run-slider-qa-task-tests.mjs \
  --task <task-id> --owner <codex|opencode> \
  --worktree <корень-checkout> --evidence .reports/slider-qa-run/<task-id>.json [--dry-run] \
  -- .venv/bin/python -m pytest <task-tests>
```

Полная семантика параметров и условия delivery заданы в
`../../references/slider-qa-task-state.md#разрешения-и-delivery`; отсутствующие approvals — NONE, противоречивые требуют уточнения до QA.
`task` нормализуется в `tasks: [task]`; одновременно `task` и `tasks` запрещены.
Дублирующийся ключ, форма в скобках или висячая скобка (`mode: [context-review]`,
`mode: context-review]`) и Bitrix ID без разрешимого канонического URL требуют
`NEEDS_CLARIFICATION` до intake по
`../../references/slider-qa-task-state.md#нормализация-входа`.
Зависимые шаги исследовательского product runtime и смена candidate строго
последовательны; независимые запросы и проверки проектируй асинхронными.
`runtime_workers` задаёт лимит конкретного прогона, не всех задач и сессий.
Для конкурентного прогона фиксируй изоляцию и readiness на выбранном числе workers;
соблюдай явный пользовательский лимит. Smoke не разрешает новый scope или deploy.

## Доказательный QA-цикл

Каноническая последовательность для каждой задачи внутри scope (до первого теста — матрица `AC → тест → oracle → источник`):

```text
требование → white-box → предварительный test design → исследование UI →
уточнение сценариев → автотесты → verdict
```

Цикл итеративный, но порядок доказательств обязателен:

- source/runtime объясняют реализацию, но не заменяют product oracle; finding без ссылки на текущий AC — `OUT_OF_SCOPE`, не verdict;
- предварительный дизайн по обеим половинам монолита предшествует UI; наблюдение уточняет сценарии;
- гипотеза формулируется так, чтобы эксперимент мог её опровергнуть;
- finding классифицируется до conversion в баг или regression;
- первый безопасный executable probe должен появиться до повторного полного
  review test design, если этому не мешает недоказанный oracle;
- один подтверждённый дефект не останавливает независимые сценарии.

Первый сигнал, time-box, продолжение независимых проверок и завершение этапа — [обязательный контракт](references/product-signal-first.md).

## Общие инварианты

1. Ровно один источник задач: `tasks` либо column `scope`; одновременное
   указание запрещено. Явные `tasks` допустимы для `testing` и `context-review` и
   проверяются независимо от текущего статуса карточки.
2. Column scope соответствует mode: `testing` → «Тестируется»,
   `stage-coverage-audit` → «Готово к проверке», `verified-audit` →
   «Проверено», `released-sync` → «Выпущено».
3. Для column scope получить полный immutable snapshot, включая карточки вне
   viewport; исключить `SliderDiagram` как `OUT_OF_SCOPE`, удалить дубликаты
   по task ID и сохранить исходный порядок.
4. Карточки Битрикс выполнять последовательно. Для каждой сохранять собственные
   requirements, oracle, evidence mapping, state и verdict. При паузе сохранить
   checkpoint и остановить этап до начала следующей карточки.
5. Для affected component продолжай только при source freshness frozen candidate:

   ```text
   candidate_source_sha == indexed_source_sha
   ```

   Сверь точный source и fingerprint по `graphify-first`; для stage-regression
   candidate — подтверждённый stage SHA, для branch testing — SHA ветки задачи.

6. Product source repositories всегда read-only.
7. Product bug, test bug, test-data limitation, framework failure,
   environment/deployment blocker и unknown oracle классифицируются отдельно.
8. Self-tests, source, unit, schema, HTTP 200 и CDP listener не заменяют
   product runtime oracle.
   Self-tests не являются product evidence.
9. Подтверждённый воспроизводимый баг получает независимое воспроизведение,
   bug report, manual package и короткую видеозапись наблюдаемого поведения,
   если дефект проявляется в UI и доступен канал записи. Видео показывает
   минимальные шаги и симптом, содержит task/environment/deployed SHA в
   сопроводительном evidence и не содержит секретов. Хранить его только локально
   как ignored evidence в `.reports/`, никогда не добавлять в Git, передать
   разработчику ссылкой и сохранить до повторной проверки исправления. После
   закрытия бага видео обязательно удалить по artifact lifecycle.
   Если запись невозможна, укажи причину (`typed reason`) и продолжи остальные проверки.
   При подтверждённом дефекте генерации сохрани одну обезличенную тестовую презентацию до завершения доработки.
   До автоочистки проверь доступ разработчика к копированию. До регистрации дефекта генерации исключи ошибки подготовки данных, сценария и автоматизации по `agents/slider-ai-qa/references/bug-report-contract.md`.
   Для дефекта, требующего состояния, которое нельзя подготовить средствами UI
   (например legacy-настроек), подготовить воспроизводимую Postman-коллекцию:
   авторизация с пользовательскими credentials из локальных variables,
   получение token и создание/проверка предусловия через документированный API.
   Credentials, token и готовые payload с чувствительными данными не коммитить.
   Видео такого дефекта должно показывать применение или открытие подготовленного
   предусловия и весь пользовательский сценарий до симптома, а не только итоговый
   экран.
10. Permanent test требует `MUTATION_APPROVAL` (= `automation_approval: IMPLEMENT`);
    merge — `MERGE_APPROVAL` (= разрешённый delivery по state contract).
    Current accepted contract в `slider-qa-docs` требует
    `ACCEPTANCE_APPROVAL` (= `acceptance_approval`, отдельно от Git approval);
    интегрированное покрытие и подтверждённые findings
    при `FAIL/BLOCKED/REWORK_REQUIRED` публикуются как non-current knowledge
    после отдельного docs delivery approval.
11. На одну root cause разрешена одна recovery, затем точный blocker.
12. Правки, сделанные скриптом или потоковой заменой по подстроке, проверяются
    отдельно: сборка/компиляция затронутых файлов и точная проверка самого
    определения или цели (grep по имени функции, а не только по месту вызова).
    Массовая замена задевает совпадающие фрагменты в других местах, и в diff
    цели это не видно.
13. Воспроизводимый дефект реально используемого инструмента, context/runtime-
    канала, harness или управляющего скрипта исправлять и проверять в приоритетном
    порядке, приостановив зависимую продуктовую работу до `PASS` инструмента.
    Зафиксировать симптом, root cause, минимальную правку, регрессионную или
    контрактную проверку и новый tool-health receipt. Это не разрешает
    спекулятивные или несвязанные улучшения. Если исправление невозможно,
    сохранить `BLOCKED` с точным trigger; после `PASS` вернуться к задаче.

## Фазы 0-4

Детальные шаги, stop-gates и evidence каждой фазы — `references/phases.md`.
Читай его перед запуском фазы 0 и возвращайся к нужному разделу при переходе
между фазами и перед verdict.

## Фаза 0. QA_RUN_PREPARATION

Подготовка запуска: context gate, ветка задачи, SHA и receipt. Детали —
`references/phases.md`.

## Фаза 1. READINESS

Readiness, источник и свежесть контекста. Детали — `references/phases.md`.
Выбор и учёт диагностических каналов — [контракт выбора](../slider-runtime-characterization/references/react-query-reference.md#выбор-и-учёт-диагностических-каналов).

## Фаза 2. МОДЕЛЬ ПОВЕДЕНИЯ + НАБЛЮДЕНИЕ + ГИПОТЕЗА + TEST DESIGN

Модель, наблюдение, гипотезы и test design. Детали — `references/phases.md`.

## Фаза 3. PRODUCT RUNTIME

Селекторы и структуру DOM подтверждай дампом на том же стенде; не переноси
селекторы с другого окружения и не бери копию элемента из preview/thumbnail-контейнеров.
Детали и примеры — `references/phases.md`.

Для выбранной диагностики применяй [Debug Редактора](../browser-runtime-evidence/SKILL.md#debug-редактора). Контролируемые эксперименты и stop-gates — `references/phases.md`.

## Фаза 4. VERDICT + DELTA

Verdict, delta и delivery. Перед финальным ответом выполняй completion review;
BLOCKED и пауза сохраняют checkpoint, ретроспективу, compaction и незавершённые
обязательства. Детали — `references/phases.md`. После доставки автотестов, принятой QA-документации и cleanup
выполни ретроспективу по `docs/agent-telemetry-evaluation.md` (от корня control-plane), применив `qa-retrospective-performance`. Отдельный запрос ретроспективы запускает тот же навык; это не gate приёмки.
## Анализ связанных репозиториев (обязательно)

- Модель поведения строится по **всем связанным репозиториям**, а не только по
  ветке задачи: фронтенд, бэкенд (flask), конвертер и при необходимости
  framework/автотесты. Для каждого узла и ребра указывается репозиторий,
  `file:line` и символ.
- Для Редактора единица анализа — один репозиторий-монолит:
  `slider-web-editor` + `flask-slider-webeditor` всегда вместе (билд копируется в
  дерево flask, деплой — единый candidate frontend+backend SHA). Граф и
  исходники читаются по обеим половинам; модель без любой из них —
  `INCOMPLETE_SOURCE_MODEL`, а не завершённый анализ.
- Источник — Graphify по каждому репозиторию: ensure, query_graph,
  get_node/get_neighbors/shortest_path, затем точные исходники и Git diff.
  При недоступном/неполном графе typed scoped fallback фиксируется до чтения.
- Бэкенд-контракт обязателен в карте, если тестируемое поведение его использует:
  endpoint → request/response → валидация → коды и тела ошибок → персистенция.
  Анализ только фронта или только ветки считается неполным.
- Вывод по одному репозиторию не закрывает причину, которая живёт на другой
  стороне (пример: правило `variants`, определение style/weight и группировка
  семейств найдены только в бэкенде).

## Классификация замечаний

Ожидание определяется текущим согласованным требованием и независимым
пользовательским инвариантом. Source описывает реализацию и риск, а не норму.
PRODUCT_BUG требует воспроизводимого нарушения на подтверждённом candidate:
неверный бизнес-результат, геометрия UI, потеря сохранения, права, async effects
допускают finding при HTTP 200. Предусмотренный 4xx не является багом сам по себе.
IMPLEMENTATION_SPECIFIC — только принятое ограничение с decision/source evidence;
неизвестное ожидание — ORACLE_GAP/BLOCKED. Старые находки не переписываются
автоматически: сохранить previous evidence и выполнить адресный retest.

## Регулярный маршрут

Новый обычный запуск использует `workflow_profile: regular-task-v1` и
единый evidence contract
`agents/slider-ai-qa/references/regular-task-contract.md`. Валидатор запускается с `--regular`;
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

White-box обязателен в каждой задаче и применяется по максимуму (директива
владельца 2026-10-30); по риску — только глубина, сама техника не опциональна.
Ветви, условия, границы, циклы, состояния и сохранение выводи из графа
Graphify затронутых узлов всех связанных репозиториев и точного diff по
правилам и таблице «элемент кода → проверка» из
`agents/slider-ai-qa/references/white-box-testing-practice.md`; каждой
значимой ветви — проверка или обоснованный пропуск; runtime — e2e MCP,
persistence — read-back из БД, ошибки стендов — Elastic QA.

## Предварительная проверка и адресные повторные прогоны

До дорогого прогона проверь только необходимые для целевого сценария условия:
доступ и авторизацию, source/deployed SHA, ветку задачи и `.venv` проекта,
исходную фикстуру и целевые ресурсы, штатную достижимость действия, фокус и
выделение. Подтверди один короткий пользовательский путь до проблемного шага;
не запускай для этого полный регресс. Перед долгой операцией зафиксируй в evidence
[признак данных рабочей копии и готовность интерфейса](references/phases.md#проверка-перед-долгой-операцией).
Если пользователь разрешил сборку,
до её запуска read-only проверь доступность базового образа в используемом
Docker daemon и канала получения terminal результата. Недоступная проверка
не означает успешную готовность; сохрани точный симптом и разрешённый fallback.
При делегировании сначала получи от выбранного исполнителя результат одного
короткого разрешённого действия; зависание не подтверждает его работоспособность. Контроль terminal/review/продолжения — `scripts/qa-execution-ledger.mjs` по `docs/slider-ai/execution-ledger.md`; running/idle не означают готовность.

Переиспользуй успешную предварительную проверку при неизменных SHA, окружении
и данных; при изменении перепроверь только затронутое условие. Не ослабляй
проверки, уже обязательные в runner, и не выводи секреты в receipts.

Перед повторным прогоном классифицируй падение: продукт, тест/критерий проверки,
данные или окружение. В существующем task evidence кратко запиши failed step,
симптом, гипотезу причины, внесённое изменение и ожидаемый различающий результат.
Не более двух адресных диагностик harness без новой гипотезы; после второй —
TEST_HARNESS/TESTABILITY_GAP. Повторяющийся симптом после одной recovery требует разбора причины до нового прогона; увеличение timeout без гипотезы не годится.
Исправляй подтверждённую причину и повторяй только затронутый сценарий; расширяй
прогон при изменении общего helper либо доказанном риске для соседних сценариев.
При подтверждённом продуктовом FAIL сохраняй доказательства и gaps, не меняй
oracle ради зелёного результата. Независимое подтверждение дефекта допускается
с явно указанной целью; успешный неизменённый сценарий повторять не нужно.

## Типичные ошибки (gotchas)

- `ack`/timeout вебхука не доказывает сборку: нужен terminal build receipt с
  exact SHA от пользователя (`build:<id>`); по ack ждать сообщения, не testing.
- Команда «деплой» без варианта (`local` или `olddev`) — не разрешение:
  локальный receipt не доказывает сборку стенда, стендовый не заменяет локальный.
- Зелёный status не доказывает свежесть графа: нужны source SHA/content
  fingerprint и реальные tool receipts по graphify-first.
- Успешный deploy не запускает testing и не разрешает следующий deploy.
  Разрешение привязано к конкретному SHA и не переносится на новый head.
- `stage` может содержать задачи, которых не было в QA-прогоне. Фиксируй
  `tested_stage_sha` и список не-QA задач, иначе вывод о регрессе ложный.
- HTTP 200 при неверном пользовательском результате — PRODUCT_BUG. Наоборот,
  предусмотренный 4xx сам по себе дефектом не является.
- При FAIL/BLOCKED сохрани ветку в GitLab для следующего цикла; в `main` она
  попадёт после приёмки.
