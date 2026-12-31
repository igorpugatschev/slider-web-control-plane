---
kind: prompt
id: slider-qa-branch-deploy-testing
name: Slider QA — проверка ветки до stage
description: Slider QA — проверка ветки до stage
owner_skill: slider-qa-loop
flow_id: branch-deploy-testing
---

# Slider QA — проверка ветки до stage

Используй `slider-qa-loop`. Основной контракт:
`../references/qa-batch-contract.md`. Одна задача проверяется на существующей ветке разработчика. Product batch
и создание веток/worktree в slider-web-editor запрещены. Ветка автотестов
создаётся в основном каталоге `slider-autotests`.

Для Редактора обязателен `docs/slider-ai/editor-qa-levels.md` от корня
control-plane: исследование и стабильные автотесты на candidate в olddev;
после merge — тот же целевой набор плюс риски интеграционной delta на stage.
Локальный стенд не использовать до отдельного распоряжения пользователя.

## Вход

```text
Используй $slider-qa-loop.
tasks: [<Bitrix24 ID или URL>, ...]
mode: testing
deploy_source: branch
deploy_target: olddev             # явный вариант деплоя основного маршрута
branch: <существующая ветка разработчика>
branch_commit: <полный SHA>
deploy_confirmation: USER_TELEGRAM
automation_approval: IMPLEMENT
delivery_approval: NONE
acceptance_approval: NONE
runtime_workers: 1
```

## Порядок

1. Продолжи согласованный контекст, проверь только изменения basis. Через
   Graphify и точные исходники выбери reuse/extend/new для тестов, helpers и fixtures по oracle.
   Проверь ссылки Figma в карточке и комментариях, даже если стартовый запрос
   не упоминает макет. При наличии ссылки фактически загрузи
   `$figma-design-to-code`; PNG не закрывает visual review. В testing и ретесте
   перед PASS нужна сверка exact node/version и зоны/состояния с UI текущего
   candidate по [исполняемому контракту](../../../docs/slider-ai/slider-autotests/slider-context-storage.md#figma-перед-pass).
   Пробел визуальной проверки не запрещает независимый подтверждённый FAIL.
2. Получи свежие remote refs и exact diff. Изменение head требует delta-review;
   не заменяй переданный SHA молча. Зафиксируй manifest и batch_basis для пакета.
3. Без отдельной команды пользователя на сборку — WAITING_DEPLOY. Вариант
   деплоя по умолчанию — `olddev` (сборка стенда):
   - `deploy_target: olddev` — сборка стенда:
      `scripts/editor-deploy.sh --target olddev --frontend-sha <sha> --backend-sha <sha>`
     (`editor-build`, evidence `deployment.target=olddev`, receipt `build:<id>`).
   - `deploy_target: local` — локальный стенд, только в крайнем случае по явному
     распоряжению пользователя; без него не запускать.
   Глобальный QA-lock не требуется; чужие legacy-lock и pending не блокируют задачу.
   Ack не является deploy receipt. Timeout оставляет pending
   build в checkpoint этой задачи: автоматический повтор запрещён до terminal evidence.
4. Подтверди deploy_receipt, frontend/backend runtime identity и готовность UI.
    State каждой задачи связывается с deployed_commit и batch_basis.
   При ретесте после доработки используй
   [короткий вход](../skills/slider-qa-loop/references/phases.md#короткий-вход-ретеста-после-доработки):
   первая целевая UI-проверка — причина возврата по актуальному oracle,
   затем новые изменения и смежные пути. Старый PASS не переносится.
5. До автоматизации и runtime согласуй с пользователем минимально достаточное
   покрытие. Отдели проверяемое действие от способа воспроизведения обращения.
   Покажи, для каких ролей различаются права или результат и что остаётся
   за рамками проверки. Подготовь матрицу
   тестирования по требованиям и критериям приёмки и компактную таблицу
   сценариев по exact diff кандидата: ID, требование/критерий приёмки,
   затронутый функционал, ручные шаги через штатный интерфейс, ожидаемый
   результат и oracle, приоритет, тип и слой. Каждый сценарий должен
   воспроизводиться человеком без агента. Порядок строгий: трассировка
   требований и критериев приёмки → отдельный блок разногласий
   требования/реализации/oracle (что требует ТЗ/Wiki, что сделано, что
   неясно и какие варианты ожидания возможны) → тест-кейсы функционала и
   вёрстки. Пользователь может отклонить, сократить или изменить сценарии;
   обнови матрицу и повтори согласование. До явного «согласовано» статус
   `WAITING_SCENARIO_APPROVAL`: только подготовка, без написания автотестов, runtime и
   разрозненных вопросов по ходу. Деплой может быть выполнен раньше, но
   runtime начинается только после согласования; затем scope заморожен, и
   новые сценарии требуют явного расширения. Подробнее — «Гейт согласования
   сценариев (SCENARIO_APPROVAL)» в
   [фазах](../skills/slider-qa-loop/references/phases.md).
6. Выполни requirement → behavior model → observation → hypothesis → test
   design → experiment → classification → autotest → verdict. Product runtime
   со сменой candidate последовательный; независимые изолированные сценарии
   параллельны. При регрессе сначала прогони существующий релевантный набор.
7. Исходники описывают реализацию; при отсутствии принятого oracle выстави
   внутренний `ORACLE_GAP` и оставь задачу `IN_PROGRESS`. Перед product FAIL
   исключи ошибку версии, readiness, fixture, auth и тестового действия.
   Дефект воспроизведи независимо.
8. Сведи актуальные результаты без повторного полного прогона. Зафиксируй
   `FUNCTIONAL_PASS` или `FAIL`; после успешной проверки интеграции без конфликтов
   передай пакет с `READY_FOR_MERGE`. Итоговый `PASS` — только на stage. Сохрани
   gaps и checkpoint каждой задачи. До verdict task-level blocker допустим
   только как `BLOCKED_DEPLOY` или `BLOCKED_MERGE_CONFLICT`. Нельзя присвоить
   всем задачам общий verdict из результата регресса.

## Legacy stage-путь

Применяется только к задачам, уже включённым в `stage` (merge выполнен раньше).
Вход тот же — блок 2 из `QA-LAUNCH.md`, отличие в параметрах:

```text
Используй $slider-qa-loop.
tasks: [<Bitrix24 ID или URL>]
mode: testing
deploy_target: local|olddev   # вариант деплоя называет пользователь
stage_merge_confirmation: CONFIRMED
stage_deployment_evidence: AUTO
automation_approval: IMPLEMENT
delivery_approval: NONE
acceptance_approval: NONE
runtime_workers: 1
```

`stage_deployment_evidence: AUTO` — автоматический deploy после push в `stage`
для сервисов, кроме Редактора: сверяй SHA, отдельный build receipt не
запрашивай. Для первоначальной сборки Редактора нужен успешный `build:<id>`.
Если после неё пользователь подтвердил обновление Flask на olddev и назначил
`testing`, используй новый SHA `flask-slider-webeditor/stage` по
[правилу авто-деплоя](../../../docs/slider-ai/editor-qa-levels.md#обновление-flask-на-olddev).
Уже выполненный merge
не повторяется; `context-review` для таких задач не требует merge и не запускает
runtime. Доставка — по контракту
`../skills/slider-qa-loop/references/post-merge-and-build-failure.md` после
пользовательской приёмки и целевого регресса stage.

## Границы

После verdict текущей задачи сохрани checkpoint и продолжи разрешённую очередь без напоминания пользователя; промежуточный отчёт её не завершает. Остановись после вердиктов всех задач или явной паузы пользователя. Предварительная проверка окружения и правила адресного повторного прогона — в slider-qa-loop. Merge в stage выполняет только пользователь;
проверка результата выполняется отдельным шагом `../skills/slider-qa-loop/references/post-merge-and-build-failure.md`.
Пакет с отклонёнными задачами целиком не переносится. Acceptance/delivery
требуют собственных approvals; предварительный PASS их не заменяет.
Уже смерженные задачи используют legacy stage-путь. До приёмки ветка задачи
сохраняется в GitLab; runtime запускается только через защищённый runner.
