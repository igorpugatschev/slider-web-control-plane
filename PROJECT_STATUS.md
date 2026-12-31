# QA control-plane — текущее состояние

Обновлено **09.10.2026**. Основание обновления — коммиты `c70b5d6`,
`fbec0cf` и `63831bd` и действующий [контракт репозитория](AGENTS.md).
Документ описывает продолжение работы управляющего слоя, а не историю
продуктовых задач. Перед продолжением сверяйте remote, рабочее дерево и
основание конкретной задачи; сведения ниже не подтверждают текущий runtime.

## Текущая цель и владельцы

Поддерживать переносимый QA/SDET-процесс с точным scope, независимым oracle,
воспроизводимым evidence и коротким адресным циклом проверок. Пользователь
выбирает клиент и модель, оценивает качество и скорость и принимает результат.
Делегирование разрешено только через native subagents; внешние API-вызовы
других моделей запрещены. OpenCode используется по явному запросу пользователя.

Control-plane обслуживает независимые маршруты Slider AI и SliderDiagram;
маршрут выбирается по задаче, а не по открытому checkout.

- `slider-web-control-plane` — правила, prompts, skills, инструменты и gates.
- `slider-autotests` — исполняемое покрытие и техническая документация Slider AI.
- `slider-qa-docs` — принятая командная QA-база Slider AI.
- Контракт SliderDiagram — [отдельный agent layer](agents/slider-diagram-autotests/).

## Действующий QA-процесс Slider AI

Дополнительный назначаемый маршрут —
[локальная интеграция → stage → olddev](docs/slider-ai/local-stage-regression.md):
успешные кандидаты объединяются обычными merge в disposable-клоне, общий регресс
выполняется до изменения удалённого stage. Локальные результаты раздельны со
стендовыми; product push и сборка olddev требуют отдельных команд на точный SHA.
Промпт для OpenCode —
[local-stage-regression](agents/slider-ai-qa/prompts/slider-qa-local-stage-regression.md).

Три этапа запускаются отдельно и завершаются остановкой:

1. **context-review** — требования, oracle, gaps, существующая ветка
   разработчика и точный candidate; handoff для согласования scope.
2. **testing** — после подтверждённого deploy проверки до отдельного `PASS` или
   `FAIL`; ошибка deploy даёт технический `BLOCKED_DEPLOY`.
3. **stage-regression** — после пользовательского merge и успешного deploy
   обновлённого stage на olddev регресс исправлений и затронутых критических
   путей.

Любая сборка olddev требует отдельной команды на конкретный candidate.
Deploy не запускает testing автоматически; merge в stage выполняет пользователь.
Продуктовые исходники остаются read-only. Карточки проходят QA по очереди.
Автотесты пишутся в ветке задачи в основном каталоге. При доработке ветка
остаётся в GitLab; при возврате в неё вливается свежий `origin/main`.

Минимальный состав — Controller (`SINGLE_WRITER`). Collector и независимый
Reviewer назначаются адресно; receipts обязательны для назначенных ролей.
Специальные checkpoints соответствующего scope сохраняются.
`process_effectiveness`, timing и `skill_effects` необязательны.
Краткий completion review обязателен; `knowledge_review` и `knowledge_handoff`
оформляются после verdict по необходимости, не блокируют его.

Адресная практика: **требование → исследование → эксперимент → классификация
→ постоянный тест → verdict**. Неизменные требования, fixtures и тесты
переиспользуются; изменившееся основание требует delta-review и нового evidence.
Обязательная программа KPI или измерительный пилот не вводится.

Основные entrypoints:

- [Короткие команды запуска](QA-LAUNCH.md).
- [QA-loop](agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md).
- [Branch/deploy контракт](agents/slider-ai-qa/references/qa-batch-contract.md).
- [Адресная white-box практика](agents/slider-ai-qa/references/white-box-testing-practice.md).

## Task state и доставка stage-regression

Новые states используют `schema_version: 5`. Product verdict, stage-regression,
пользовательская приёмка и Git-доставка фиксируются раздельно.

Для `mode: stage-regression` предусмотрены `stage_regression` и
`delivery.status: COMPLETE_REGRESSION`. Полный aggregate не требуется и не получает
фиктивный PASS; `verdict: null`, исторический product verdict остаётся в
исходном checkpoint. Доставка требует текущего targeted evidence,
подтверждённого merge/deploy и совпадения SHA, действующих approvals,
`acceptance: ACCEPTED`, разрешения `COMMIT_MERGE_PUSH`, cleanup и подтверждения
`main`/remote SHA. `FAIL` stage-regression останавливает доставку; deploy error
или merge conflict оформляются техническим task-level blocker до регресса.

Полный [контракт state и regression-gate](agents/slider-ai-qa/references/slider-qa-task-state.md#отдельный-контракт-stage-regression).
Прежнее расхождение short-launch regression и aggregate delivery-gate исправлено
в `c70b5d6`; обход через свободное поле delivery note больше не является
требуемым маршрутом новых regression states.

## Принятый snapshot Редактора

В [машиночитаемом списке принятых snapshot-ов](configs/slider-ai/accepted-editor-snapshots.json)
на 09.10.2026 записан frontend `accepted-stage`:

`a542b6cbaba45bfdc22cbb5fe030e0468dc85a31`.

Основание записи — акт приёмки 28746 и build receipt; коммит обновления —
`fbec0cf`. Актуальное значение `last_accepted_stage_sha` для `slider-web-editor`
в том же файле — `9a27803d6158a4ba618dd550cb5ff6c1594dc6e1` (принято
15.10.2026). Оба значения сохранены при переводе файла на нейтральное имя после
удаления инструмента, который его обслуживал. Это принятый snapshot, а не
проверка текущего olddev, remote stage, backend или свежести индекса в новой
сессии. Перед runtime нужна отдельная сверка версии. Текущую очередь, verdict и
active-ветки получать из states/evidence конкретных задач; устаревшие
task-checkpoints здесь не ведутся.

## Карты и проверки управляющего слоя

Единая финализация:

```bash
node scripts/finalize-control-plane-change.mjs
```

Порядок: agent-flow codemap → Markdown docgraph → основная codemap → gates.
Все производные карты доставляются вместе с содержательной правкой. После
финальной генерации tracked-файлы не изменяются до commit.

Read-only проверка актуальности:

```bash
node scripts/finalize-control-plane-change.mjs --check --fast
```

Проверка 09.10.2026 на основании `63831bd`: **PASS** — agent-flow codemap,
Markdown docgraph (без битых ссылок), основная codemap, launch guides и prompt
checks. Это проверка управляющего слоя, не product runtime и не полный
cross-repo gate. Свежий результат финализации последующих правок сообщается
в delivery-отчёте, а не переносится сюда как заранее выполненная проверка.

Tracked pre-commit работает read-only; после clone подключается командой
`./scripts/install-git-hooks.sh`. При изменении связанных QA-репозиториев
применяется `./scripts/check-agent-layer.sh --cross-repo`; для данного
документного обновления их файлы не меняются.

## Следующие шаги и ограничения

1. Следующую пользовательскую задачу начать с выбора маршрута и актуального
   контекста, затем применить отдельный запуск нужного этапа.
2. На реальном stage-regression проверить применение `COMPLETE_REGRESSION`;
   контрактные проверки не заменяют runtime evidence и пользовательскую приёмку.
3. Процессные наблюдения разбирать по необходимости; открытые предложения —
   в [current-summary](docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md).
4. Локальные особенности клиента и сети смотреть в [ENVIRONMENT.md](ENVIRONMENT.md).

Этот статус не даёт approvals на deploy, runtime, product merge или delivery
автотестов. Исторические результаты доступны в Git; accepted QA-материалы
принадлежат командной базе, активные receipts — ignored `.reports/`.

`artifact_cleanup`: устаревшие task-checkpoints и списки завершённых правок
удалены из этого документа; архивные копии и новые task reports не создавались.
