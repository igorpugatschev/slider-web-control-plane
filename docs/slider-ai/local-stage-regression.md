# Локальная интеграция кандидатов → stage → olddev

Статус: локальный маршрут приостановлен до отдельного распоряжения пользователя.
Прежние назначения не возобновляют запуск. Основной путь —
[candidate на olddev → stage-regression](editor-qa-levels.md).

Назначается пользователем для перечисленных задач. Обычный branch-testing
остаётся доступен; этот маршрут разрешает product merge только локально в
отдельном disposable-клоне. Удалённый stage обновляет пользователь либо агент
по отдельной явной команде на конкретный проверенный candidate. Сборка olddev
также требует отдельной команды. Промпт —
[slider-qa-local-stage-regression](../../agents/slider-ai-qa/prompts/slider-qa-local-stage-regression.md).

## Основание и границы

Проверяем совместный результат до изменения удалённого stage. Подход следует
[GitLab Merge Trains](https://docs.gitlab.com/ci/pipelines/merge_trains/), но
локальная проверка не заменяет серверный CI. Пакет ограничен пятью задачами;
начинать следующий пакет после завершения текущего. Большой release не копить.
Предварительные успешные результаты отдельной задачи не доказывают PASS
композиции. Изменения общей логики проверять также на взаимодействие.

Runtime SHA сверяются до и после проверок, глобального task-lock нет. Не перехватывать живую сессию,
не освобождать её lock и не запускать второй стенд с теми же данными.
При передаче продолжить прежние task-state и ветку автотестов, не создавать
параллельный ledger. Graphify — сначала, затем точные source reads; индекс
stage не доказывает содержимое task-ветки.

## 1. Подготовка и предварительные проверки

По каждой задаче получить требования, актуальную ветку из Bitrix и полный SHA
из GitLab. Проверить dependencies и ранее полученные результаты по тому же
основанию: неизменные проверки переиспользовать, недостающие выполнить.
Противоречие требований — ORACLE_GAP, а не домысел по реализации.

Зафиксировать remote stage frontend/backend, source SHA задач и состояние
стенда. Исходные product-клоны остаются read-only: не переключать ветки и не
менять файлы. Для локального testing использовать disposable-клон с Git-историей
в ignored `.reports/qa-integration/<run>/editor/`; snapshot через git archive
не подходит для merge и проверки ancestry. Зависимости и `.env.local` локальные,
не копировать секреты в manifests или Git. Скрипты сохранять только в `scripts/`.

Запустить адресные проверки каждого кандидата локально. Сохранить отдельный
локальный результат и gaps; native-local либо docker-sandbox receipt не является
стендовым verdict. В интеграционный состав включать только успешных кандидатов
и все их обязательные зависимости. Остальные задачи остаются active и получают
свой FAIL/BLOCKED с trigger продолжения; очередь не обрывать на первом дефекте.

## 2. Локальный интеграционный кандидат

В disposable-клоне создать `codex/qa-batch-<run>` от зафиксированного remote stage.
Далее последовательно выполнять `git merge --no-ff <полный-task-SHA>` в порядке
зависимостей. Исходные коммиты разработчиков сохраняются; squash, rebase и
cherry-pick для сборки кандидата не применять. Включение ветки включает всех
её предков: проверить полный diff и выявить посторонние задачи до merge.
Конфликт — остановка интеграции и передача разработчику; молча править product
код, делать revert или менять ветку разработчика запрещено.

После каждого merge — быстрая сборка/затронутые unit и readiness smoke. Если
есть failure, локализовать его, не продолжать наращивать сломанный состав.
После последнего merge заморозить SHA и tree; проверить включение base и каждого
task SHA командой `git merge-base --is-ancestor <SHA> <candidate-SHA>`.
История source SHA должна быть достижима из candidate, одного совпадения файлов мало.

Manifest совместим с `scripts/lib/qa-batch.mjs`: `schema_version: 1`,
`route: local-stage`, `branch`, `base`/`candidate` с frontend/backend SHA,
`tasks` с `id`, `source_shas`, `depends_on`, `state_path`. Порядок tasks — порядок
интеграции. Сохранить в `.reports/qa-integration/<run>/batch.json`.

Проверка структуры состава из корня control-plane:

```bash
node scripts/validate-qa-batch.mjs .reports/qa-integration/<run>/batch.json
```

## 3. Общий локальный регресс

Проверить объединение сценариев всех задач, затронутые критические пути и
взаимодействия изменений. Общие setup/smoke не дублировать; независимые сценарии
можно выполнять параллельно в пределах ресурсов и изолированных данных.
У каждой задачи собственные oracle, результаты и ветка тестов. Карточки ведутся по очереди.
Task-specific pytest запускать только через `scripts/run-slider-qa-task-tests.mjs`.
При общем lock его scope и `batch_file` должны совпадать с manifest.
В evidence каждой задачи: `task_id`, `mode: testing`, `batch_basis`, `batch_file`,
`deployment.source_ref`, `source_sha`, `deployed_sha`, `backend_sha`, runtime identity
frontend/backend и evidence_ref. Native-local требует loopback base_url и local
receipt; Docker — image/source/runtime receipt. Подробности —
[qa-batch-contract](../../agents/slider-ai-qa/references/qa-batch-contract.md).

`yarn dev` с proxy на olddev означает локальный фронтенд с общим удалённым backend.
Контролировать backend SHA до/после волн; его изменение инвалидирует затронутые
результаты. Проверить production-сборку локально, если она воспроизводима.
Не выдавать dev-сервер за проверку собранного bundle или изолированную БД.

Если состав изменился, включая исключение задачи, создать новый basis и заново
проверить новую композицию; PASS A+B+C не доказывает PASS A+C. Для текущего basis
нужны PASS каждой включённой задачи и интеграционного регресса.

Локальный request содержит `accepted_ids`, `current_stage`, `local_results`
(для каждой задачи `task_id`, `status: PASS`, `evidence_ref`, `run_evidence`)
и `checked_composition` (`basis`, `status: PASS`, `evidence_ref`).
`run_evidence` — полный runner evidence именно интеграционного прогона.

```bash
node scripts/validate-qa-batch.mjs .reports/qa-integration/<run>/batch.json --local .reports/qa-integration/<run>/local-request.json
```

Это структурный gate готовности к review, не доказательство истинности evidence,
ancestry или разрешение push. Передача содержит ссылки на реальные результаты,
точные SHA/tree, gaps, список тестов olddev и запрос отдельного продвижения.

## 4. Продвижение и olddev

Перед продвижением заново прочитать remote stage обоих компонентов; сверить
`current_stage` с base. При drift собрать новый кандидат и перепроверить влияние.
Force push запрещён. Предпочтительно продвигать тот же candidate через fast-forward,
если разрешает политика GitLab. При обязательном MR сохранить коммиты и проверить
tree итогового merge; новый tree требует нового анализа/проверки.

Не пересобирать пакет повторными merge отдельных task-веток после локального PASS.
Публиковать проверенную композицию. Обновление remote stage не равно deploy.
По отдельной команде пользователя собрать конкретный candidate на olddev, дождаться
terminal evidence, проверить frontend/backend SHA, runtime marker и readiness.
Локальный lock не блокирует внешние CI/ручные deploy: контролировать identity
до/после каждой волны и сериализовать смену стенда.

В первом назначенном пилоте повторить согласованный пакетный regression scope на
olddev, отдельно отметить различия окружений и результаты задач. Это разрешённое
пользователем исключение из обычного целевого stage-regression, но не разрешение
самой сборки.
Для последующих пакетов согласовать risk-based olddev scope: критические пути,
проверки bundle/config/auth/integration и локальные gaps; полный дубль не назначать
автоматически. Стендовый verdict, локальный результат и пользовательская приёмка —
разные факты. Доставка автотестов выполняется по существующим acceptance/delivery
гейтам; локальный PASS её не разрешает.

## Завершение

Сохранить checkpoint, включая фактический состав, версии, тесты, FAIL/BLOCKED,
непроверенное и точный trigger продолжения. `.reports/` хранит только активные
данные; после завершения удалить собственный disposable-клон и временные evidence,
когда результат перенесён и HEAD достижим. Чужой active runtime не удалять.
В `artifact_cleanup` указать retained paths, владельца и remove_after.
