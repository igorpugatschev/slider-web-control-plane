# Предварительный QA редактора и пакет задач

Назначенный пользователем `route: local-stage` — действующее исключение из
обычного маршрута ниже. Канон —
[локальная интеграция → stage → olddev](../../../docs/slider-ai/local-stage-regression.md).
Manifest с этим route допускает до пяти задач. `validate-qa-batch.mjs <manifest>
--local <request>` проверяет локальную готовность к review отдельно от legacy
стендового promotion. Локальные результаты не заменяют product verdict или
приёмку; структурный PASS не доказывает Git ancestry и не разрешает push/deploy.

Основной [маршрут Редактора](../../../docs/slider-ai/editor-qa-levels.md):
candidate на olddev → исследование и стабильные автотесты → пользовательский
merge и сборка stage → тот же целевой набор плюс риски интеграционной delta →
приёмка и доставка. Локальный стенд не использовать до отдельного распоряжения,
включая описанные выше исключения. Автоматических deploy/acceptance approvals нет.

Основная координация — native subagents текущего клиента. Основной путь: контекст →
существующая ветка разработчика с frozen SHA → разрешённый deploy → verdict
→ пользовательский merge → автоматический deploy обновлённого `stage` на olddev
→ целевой stage-regression исправлений и критических путей → delivery. Product batch
не используется; legacy manifest ниже служит только чтению прежних evidence.

## Три отдельно запускаемых этапа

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
   После verdict остановиться: не выполнять stage merge или delivery в main.
3. `stage-regression`: merge в stage выполняет только пользователь. Дождаться
   подтверждения merge и успешной сборки stage, сверить SHA/runtime/readiness.
   Выполнить целевой регресс: исправленные замечания и правки задачи, а также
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
тест-дизайна применять по смыслу, без декартова раздувания прогонов. Указывать
непроверенные сценарии и риски. Сборка и product merge не входят в delivery
разрешения для QA-репозиториев.

## Состав

Текущий runtime scope — одна задача на ветке разработчика. Каждая задача
сохраняет один state и свою ветку автотестов. Legacy manifest не разрешает
создание product-веток и не содержит копий verdict, требований или ledger.

Manifest находится только в ignored `.reports/qa-batches/<run>/batch.json`:

```json
{
  "schema_version": 1,
  "branch": "codex/qa-batch-example",
  "base": {"frontend": "<40 hex>", "backend": "<40 hex>"},
  "candidate": {"frontend": "<40 hex>", "backend": "<40 hex>"},
  "tasks": [
    {"id": 1, "source_shas": {"frontend": "<40 hex>"}, "depends_on": [],
     "state_path": ".reports/slider-qa-task-state/1.json"}
  ]
}
```

Все SHA полные. Пути state разрешаются от корня control-plane. Перед созданием
manifest получить remote refs; подтвердить точный diff и включение указанных
task-коммитов в candidate через Git. Конфликт merge не разрешать молча: его
решение меняет проверяемое поведение и требует отдельного review.
Изменившаяся task-ветка означает новый delta-review, а не тихую замену SHA.

Проверка: `node scripts/validate-qa-batch.mjs <batch.json>` возвращает
`batch_basis` — хеш точного состава. Она проверяет структуру/зависимости, но не
доказывает ancestry, подлинность evidence или полномочия на Git-запись.
Controller отдельно проверяет base/candidate/ancestor refs и ownership.

## Подготовка и runtime

1. По каждому oracle через Graphify найти тесты/fixtures/helpers и выбрать
   `reuse | extend | new`. Не повторять сбор контекста без изменения basis.
2. Исследовать только затронутые сервисы и доказанные зависимости. Сохранить
   source freshness отдельно от runtime identity; не выдавать stage-индекс за
   branch-индекс. Для branch-specific exact reads нужен hash-bound fallback.
3. Read-only сверить существующую ветку разработчика и frozen SHA.
   Product-ветки/worktree не создавать; ветки разработчиков не изменять.
4. Сохранить candidate и разрешения в checkpoint задач; общий QA-lock не используется.
5. Только после отдельной команды пользователя вызвать `scripts/editor-build-webhook.sh <frontend-sha> <backend-sha>` с
   сохранением pending в checkpoint до сети. Ack, HTTP error и timeout
   не разрешают автоматический повтор того же запроса.
6. Дождаться terminal build evidence, проверить runtime identity обоих
   компонентов и readiness smoke. Ссылку на terminal evidence записать в
   checkpoint каждой задачи; истинность/завершение проверяет Controller.
   Неизвестный статус build не резервирует стенд; перед сменой карточки останови этап.
7. В runner evidence каждой задачи добавить `batch_file`, `batch_basis`,
   `deployment.backend_sha`, `deployment.runtime_identity` с `frontend`,
   `backend` и `evidence_ref`. Все SHA должны совпадать с candidate manifest.
   Обычные context/branch_source/build-receipt gates также обязательны.
8. Запускать `scripts/run-slider-qa-task-tests.mjs` в каталоге на ветке текущей
   задачи. До browser runtime launcher проверяет provenance изменённых/новых
   Editor UI fixtures: создание и подготовка презентации выполняются через UI,
   API разрешён только для read-back, наблюдения UI-инициированного сохранения
   и cleanup. Общий smoke переиспользовать только в том же неизменном окружении.
   Проверять identity перед каждой волной и после неё. Внешний deploy делает
   затронутые результаты недействительными. Резервации стенда нет:
   требуется обнаружение drift и адресная перепроверка изменившегося runtime.
9. Сохранить checkpoint и завершить либо остановить текущий этап, прежде чем
   перейти к следующей разрешённой карточке.

## Oracle и самопроверка

Реализация объясняет поведение, но не является автоматически его нормой.
Недоказанное ожидание — внутренний `ORACLE_GAP`; задача остаётся `IN_PROGRESS`.
Перед продуктовым FAIL проверить
версию, готовность UI/генерации/iframe, fixture, auth, пользовательское действие
и независимый oracle. Падения данных/теста/окружения не объявлять product bug.
Не заменять readiness произвольным sleep. Технический smoke не является
проверкой всех пользовательских сценариев.

## Отдельные verdict и принятие

Каждый task state хранит `batch_basis`. Для promotion в контракте 4 каждая
задача требует `READY_FOR_MERGE` (исторически `PASS`). Результат относится только к проверенному
составу; `FAIL` или технический blocker соседней задачи не переносится автоматически. Общий
regression failure требует attribution или отдельного эксперимента.

Перед promotion создаётся ignored request с `accepted_ids`, `current_stage`
(frontend/backend SHA) и `checked_composition` (`basis`, `status: PASS`,
`evidence_ref`). Проверка:

```sh
node scripts/validate-qa-batch.mjs <batch.json> <promotion.json>
```

CLI читает и валидирует task states. Изменение stage, зависимость от исключённой
задачи, неполный PASS или сокращение состава блокирует promotion. Для исторического пакета изменение состава требует нового решения пользователя;
агент не создаёт новый product candidate. Из A+B+C не следует корректность A+B. Переносить весь test
branch при наличии отклонённых задач запрещено.

Merge в stage выполняет только пользователь. Controller read-only сверяет
результат, ancestry и SHA; при конфликте фиксирует
`BLOCKED_MERGE_CONFLICT`, передаёт evidence разработчику, не разрешает конфликт
и не продвигает задачу. После успешного автоматического deploy обновлённого
`stage` на olddev выполняется stage-regression исправлений задачи и затронутых
критических путей, а не полный aggregate исходного testing.
Предварительный verdict, пользовательская приёмка, smoke и delivery раздельны.

## Ответственность за оценку

Пользователь ставит задачи, оценивает скорость и качество, принимает или
отклоняет решения. Обязательные baseline, KPI, пилотная выборка и норматив
времени не вводятся. `process_effectiveness` и timing необязательны и не являются
gate. Агент сохраняет технические timestamps, evidence и непроверенный scope
для воспроизводимости.
Без новых задач и runtime evidence пилот остаётся PENDING.

Информационный router допускает пилот `OPENCODE_SKILL_ROUTER=off`; source gate
и остальные защитные проверки остаются включены. Карты проверять до правок,
регенерировать только после содержательных изменений одной финализацией.
Read-only работа карт не меняет. Частота вызовов Graphify сама по себе не KPI.

## Проверки управляющего слоя

```sh
node --test scripts/tests/test-qa-batch.mjs scripts/tests/test-slider-qa-task-state.mjs
./.venv/bin/python -m pytest scripts/tests/test_qa_orchestrator_lock.py -q
```

Это fixture-based проверки запретов и переходов, не продуктовый PASS и не
доказательство ускорения реальных задач.
