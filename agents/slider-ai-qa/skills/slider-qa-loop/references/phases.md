# Фазы QA-цикла

Для Редактора действует `docs/slider-ai/editor-qa-levels.md` от корня
control-plane: testing кандидата на olddev включает исследование и стабильные
автотесты; после merge в stage — тот же целевой набор плюс риски интеграционной
delta, без повторной разведки. Локальный стенд не использовать до отдельного распоряжения.

## Границы этапа в телеметрии

При явном запуске `context-review`, `testing` или `stage-regression` в OpenCode
Controller до работы регистрирует вход и привязывает текущую сессию к задаче,
этапу и уникальному запуску. Для всех повторов до вердикта сохраняй этот ID;
если ID отличается от `evidence.context.run_id`, задай `SLIDER_TELEMETRY_RUN_ID`
для каждого вызова запускателя. С первого checkpoint сохраняй этот ID в `qa_run_id`
и переноси при каждом обновлении, включая остановку и передачу. Если уже есть
`telemetry_run`, проверь совпадение. При расхождении сохрани пробел и выясни
привязку по событию входа. Перед выходом проверь наличие итоговой квитанции
для testing и stage-regression; отсутствие отметь отдельно от продуктового результата.
Выполни обязательный сбор из
`QA-METRICS-REQUEST.md` от корня control-plane. При выходе, включая паузу и блокировку,
регистрирует выход и снимает привязку до перехода к другой работе.
Команды — в разделе «Границы QA-фазы» файла `docs/agent-telemetry-next.md`
от корня control-plane. Если подтверждённого ID сессии нет или запись не
удалась, укажи пробел в метриках; не угадывай привязку и не переноси её на
следующую задачу.

## Фаза 0. QA_RUN_PREPARATION

Выполняется только для `testing` после проверки контекста (фаза 1, intake-часть).
Для `context-review` пропускается.

Сначала проверь deploy_source: branch требует frozen SHA и deploy receipt;
stage требует `stage_merge_confirmation: CONFIRMED`, иначе
`WAITING_STAGE_MERGE`. Предполагать merge по названию ветки или старому
deploy evidence запрещено. Branch не требует предварительного stage merge.

После готовности контекста выполняй подготовку только затронутых repositories
и их доказанных зависимостей по `graphify-first`: `--ensure <repo>`, реальный
query, exact read либо заранее записанный typed scoped fallback. Зафиксируй
`context_gate_v1` и `branch_source` по контракту evidence раннера; не выдавай
stage-индекс за индекс ветки. Сверь source SHA/content и deployed SHA, не
переключая checkout задачи. Не обновляй все сервисы
ради одной задачи. Повторяй подготовку только при изменении source SHA,
требований, test basis или после сбоя.
Общий неизменный preflight не повторять для каждой карточки.

## Фаза 1. READINESS

Для batch выполнить один preflight и собрать общий план волн по компонентам
и рискам. Уже проверенный контекст нескольких карточек входит в один scope;
не повторять intake, source map, fixtures и aggregate для каждой задачи без
доказанного различия basis или сценариев:

Сначала intake и проверка требований из раздела 1 основного prompt. При доступном
source read-only проанализировать exact diff, зависимости и покрытие; для Редактора
учитывать Editor и Flask как монолит. Уже здесь, параллельно подготовке тест-кейсов,
заносить рисковые гипотезы в общий `hypothesis_ledger`. Недоступную часть source
отметить gap, а source-гипотезу не считать подтверждённым багом. На этом
`context-review` завершается без runtime. Runtime-readiness (аккаунты, fixtures, controls, save/reload)
выполняется только в `testing` после фазы 0. Подробный test design и сравнение
runtime с Figma не требуются для предварительной готовности.
### Короткий вход ретеста после доработки

Если карточка или комментарии содержат Figma, фактически загрузи
`figma-design-to-code`, даже без упоминания Figma в стартовом промте. Перед PASS
нужна сверка exact node/version/зоны/состояния с UI текущего candidate по
контракту из корня репозитория:
`docs/slider-ai/slider-autotests/slider-context-storage.md#figma-перед-pass`.
Это правило действует и для первичного testing; PNG или прежний functional PASS
его не закрывают. Пробел сверки не запрещает независимо подтверждённый FAIL.

Только для `testing` задачи, вернувшейся с доработки; первичная проверка и
`stage-regression` сохраняют свой порядок. Восстанови checkpoint, прежние
замечания и пользовательское воспроизведение. Прочитай только delta требований,
комментариев, вложений и макетов; сопоставь её с exact diff прежнего и нового
кандидатов (для Редактора обе половины монолита). Проверь актуальное ожидание:
историческое finding не становится oracle нового SHA автоматически.

После отдельного назначения testing, подтверждённого deploy exact candidate,
проверки identity, readiness и подготовки штатной рабочей копии первая целевая
UI-проверка — воспроизведение причины возврата по актуальному oracle. Не начинай
с произвольного непроверенного сценария или повторного полного intake.
Затем проверь новые изменения из delta и затронутые смежные критические пути.
Если прежнее ожидание явно изменилось, сохрани источник изменения и проверь
новое ожидание; не подгоняй его под реализацию.

Это порядок получения первого сигнала, не сокращение обязательного покрытия:
reuse/extend/new, постоянные автотесты, все итоговые PASS-gates и независимое
воспроизведение дефекта сохраняются. Старый PASS остаётся у прежнего SHA.
Пробел текущего oracle фиксируется как ORACLE_GAP, а не PASS; независимые
доступные проверки продолжаются. Deploy, merge, следующий этап и приёмка
по-прежнему требуют своих разрешений.

В разрешённом runtime до расширения комбинаций выполни один вертикальный smoke
по разделу «Один вертикальный smoke до расширения пробы» в
`../../../references/testing-patterns.md`: helper, пользовательский вход,
фикстура и применимый канал результата должны быть проверены, а не предположены.
Если state уже содержит проверенный inventory, повторно получать только
изменившиеся требования, комментарии, вложения, Wiki/Figma sources и их
зависимые ссылки по ID/hash. Неизменённые sources переиспользовать с прежним
provenance; отсутствие возможности проверить delta фиксировать как typed gap,
а не объявлять источник неизменённым.
До выбора runtime-пути сверь также файлы самой задачи, чат-вложения и связанные
медиа: недоступный канал — source/tool gap, не отсутствие требований. Подтверди
назначенное окружение и remote candidate; конфликт со stage не блокирует testing
экспериментальной ветки, если её согласованный маршрут не требует такого merge.
Результат dev-зависимого сценария нельзя получать на olddev и выдавать за dev.

Каналы intake выбираются по текущему явному ограничению пользователя.
При отсутствии ограничения используй все доступные источники как
взаимодополняющие части общего контекста: Bitrix HTTP API для структуры и истории,
авторизованный браузер для форматирования карточки и фактического просмотра
изображений/видео, Yandex Wiki REST для требований, Figma REST для точных
свойств узлов и визуальный просмотр Figma для компоновки/состояний. Совпадение
одного канала с ожиданием не закрывает остальные источники; отсутствие,
противоречие или страница ошибки получают отдельный typed gap. В частности,
зачёркнутый текст не становится обязательным требованием без подтверждения
актуальности, а Figma CDN 403 не считается прочитанным макетом.
При наличии `FIGMA_DESIGN` и callable Figma plugin используй его как основной
интерактивный канал: перед `get_design_context` сначала загрузи обязательный
skill `figma:figma-design-to-code`, а перед `use_figma` — `figma:figma-use`.
`slider_figma_get_node` остаётся нормализованным read-only каналом bundle и
точечных свойств; REST/browser используются как evidence fallback с typed gap,
а не как молчаливая замена доступного plugin channel.
Если задано «только авторизованный встроенный браузер», читать Bitrix/Wiki
только в IAB; отсутствие сессии требует восстановления пользователем, без
CLI/API/external-browser fallback. В отсутствие такого ограничения действует
описанный ниже canonical readiness. Выбранный channel и основание фиксируются
в state; старые session receipts не доказывают текущую авторизацию.
Отсутствие IAB в текущем клиенте не блокирует проектные каналы Bitrix REST,
Yandex Wiki REST и Figma REST. Если отдельная проверка chat/media или
визуального состояния недоступна, фиксируй typed blocker только на зависимом шаге.
Матрица каналов — `../../references/intake-channel-matrix.md`.

- один раз разреши физический root логического framework `slider-autotests`
  через `scripts/resolve-slider-autotests-path.sh`; conflicting git identity
  блокирует run;
- Yandex Wiki при наличии ссылки читать проектным read-only REST reader.
  Перед первым Wiki source в run выполнить
  `./.venv/bin/python scripts/yandex_wiki_read.py --mode readiness`;
  task page читать `--mode resolve` либо через `scripts/context_fetch.py fetch`.
  Нужны OAuth с `wiki:read` и ID организации в локальном `.env`; неполные
  credentials или недоступность страницы получают typed gap без браузерного
  fallback. Сохраняй URL, channel, hash и status каждого Wiki source;
- immutable task selection или полный column snapshot;
- Bitrix auth и fresh intake channel: основной переносимый путь — прямой
  HTTP API reader `scripts/bitrix-task-read.py` с каноническим URL или ID.
  Штатный запуск не открывает Chrome: reader переиспользует secure storage
  state, получает CSRF из ответа Bitrix, читает карточку и весь чат с
  pagination. Если пользователь
  явно выбрал Codex In-app Browser и тот открыл login-page, выполнить одну
  автоматическую recovery через
  `scripts/bitrix-iab-auth.mjs` в этой же IAB-вкладке; модуль сам читает
  `bitrix24_login`/`bitrix24_password` из локального `.env` и возвращает только
  безопасный `BITRIX IAB AUTH READY`. Не выводить credentials, не переносить
  cookies/storage state через prompt. Если same-tab recovery не вернула полный
  DOM task context, автоматически выполнить независимый canonical intake:

  ```bash
  ./.venv/bin/python scripts/bitrix-task-read.py \
    --task-url <exact-slider-task-url> \
    --output .reports/bitrix-intake/<task-id>.json
  ```

  CLI сам использует secure state. При истёкшей сессии допустима ровно одна
  автоматическая auth recovery; предпочтительный интерактивный канал — Codex
  IAB. Headed Chrome/DOM reader не является штатным каналом чтения и
  используется только для диагностики расхождения REST и UI.
  Отсутствие текущей IAB/Playwright-сессии не blocker при валидном storage state.
  Terminal blocker
  допустим только после автоматического fallback с доказанной typed причиной
  `CONNECTIVITY`, `AUTH` или `INCOMPLETE_CONTEXT`;
- Bitrix chat/media completeness: сначала канонизировать как group URL и
  прочитать весь чат через HTTP API pagination. Собирать
  сообщения по `data-id`; успех требует двух одинаковых измерений
  `scrollHeight + messages_seen + media_seen` и `chat_scan.stabilized=true`.
  Изображения и видео брать только из message-scoped `[data-viewer-type]`,
  связывать с `message_id` и хранить только `object_id`, type, title и
  `/picture/...` или `/media/...` unified link. Игнорировать page-wide assets
  и Bitrix theme media. Изображения открывать доступным авторизованным браузерным каналом; видео реально
  просматривать минимум в
  начале, середине и конце, фиксируя duration/resolution. Thumbnail не является
  video analysis; отсутствие проверки audio нельзя выдавать за вывод о звуке.
  Начало/середина/конец — только triage: короткий repro просмотреть целиком,
  длинное видео — все интервалы сценария от предусловий до результата.
  Непросмотренные/нечитаемые интервалы отметить как INCOMPLETE_CONTEXT;
- для связанных карточек сохранять отдельный deduplicated `related_tasks`, а
  не смешивать их с Wiki/Figma requirement links. Персональный Bitrix route
  допустим как вход, но evidence всегда содержит канонический group-16 URL;
- link inventory из Bitrix description/comments/attachments: каждый
  `YANDEX_WIKI` и `FIGMA` source обязан получить `RESOLVED` либо явный
  `BLOCKED`; `OTHER` сохраняется как provenance и автоматически не открывается.
  Analysis не считается complete, пока supported links не классифицированы.
  Task-specific Yandex Wiki page читать через REST; общий bundle автоматически
  собирает Wiki links в отдельные sources с hash и typed gap;
- supported links из самой Wiki, Figma descriptions и связанных требований
  также входят в inventory: Bitrix → Wiki → Figma не обрывается на первом
  переходе. Дедупликация по canonical URL/node, защита от циклов; связанную
  функциональность включать только в применимой части с явным scope reason;
- source freshness affected components; runtime identity optional;
- olddev auth и требуемая account capability;
- task-neutral fixtures, snapshot/restore и cleanup;
- actionable controls, canonical runner, browser/network observability;
- возможность save/reload и независимого read-back.

Общий failure не размножать по карточкам. Выполнить одну recovery и один повтор;
при повторном failure вернуть `BATCH_READINESS_BLOCKED` с typed причиной, не
подменяя инфраструктурный сбой product verdict.

### Гейт согласования сценариев (SCENARIO_APPROVAL)

До написания автотестов и любого runtime-исследования Controller согласует
с пользователем минимально достаточное покрытие.

Раздели **что проверяем** (действие и наблюдаемый результат) и **как
воспроизводим** (входной путь, данные, предусловия). Сохрани исходный путь
как обязательный, если его требует критерий приёмки или без него теряется
условие дефекта. В остальных случаях предложи кратчайшую равноценную подготовку.
Если исходный путь недоступен, укажи, что осталось непроверенным, и продолжай
независимые согласованные проверки. Замена пути не подтверждает исходный сценарий.

Для каждой значимой роли укажи, что доступно и что запрещено. Например,
одну ссылку можно проверить в независимых сеансах владельца, гостя и другого
пользователя без прав на редактирование. Объедини дубли, сохрани все обязательные
результаты, различия ролей и существенные риски. Для каждого дополнительного
варианта назови, какую ошибку пропустят остальные. Покажи границы покрытия
и пробелы; расхождение с критерием приёмки вынеси на решение пользователя.

Controller готовит матрицу тестирования по
требованиям и критериям приёмки и список сценариев по фактическим правкам
кандидата (exact diff, точный SHA), а не по общим представлениям о
функционале. Каждый сценарий содержит:

- ID;
- требование или критерий приёмки;
- затронутый функционал: `file:line`/символ либо UI-путь;
- роль пользователя и её права, если они влияют на результат;
- предусловия и способ воспроизведения обращения отдельно от проверяемого
  действия через штатный интерфейс;
- ожидаемый результат и источник oracle;
- приоритет: `critical | smoke | adjacent`;
- тип: `positive | negative | boundary`;
- слой: `UI | E2E`; `API` только для backend-контракта с `layer_reason`.

Порядок в матрице строгий:

1. Сначала проверяются требования и критерии приёмки кандидата: каждое
   требование трассируется к проверке или явному пробелу.
2. Все разногласия между требованием, реализацией и oracle показываются
   пользователю отдельным блоком до согласования сценариев: что требует
   ТЗ/Wiki, что реально сделано, что неясно и какие варианты ожидаемого
   поведения возможны.
3. Только после этого формируются тест-кейсы функционала и вёрстки (UI/E2E,
   ручные шаги) и выносятся на согласование.

Согласуй сценарии и границы покрытия одним списком. Формат — компактная
таблица в сообщении, удобная для правки; файл в `.reports/` согласованием не
является. Сценарий обязан быть воспроизводим человеком вручную без агента:
конкретные клики или ввод и наблюдаемый результат. «Проверить, что всё
работает» или сценарий без ручных шагов — плохой тест-кейс, его нельзя
выносить на согласование. Пользователь может отклонить, сократить или
изменить сценарии; агент обновляет матрицу и повторяет согласование.

До явного «согласовано» агент не пишет автотесты, не начинает исследование и не задаёт
разрозненные вопросы по ходу: статус `WAITING_SCENARIO_APPROVAL`, только
подготовка. После согласования scope заморожен; новые сценарии требуют явного
расширения scope. Деплой кандидата выполняет пользователь отдельной командой:
согласование scope может идти до или после деплоя, но runtime — только после.
Найденные при исследовании дефекты не меняют согласованный scope молча.

## Фаза 2. МОДЕЛЬ ПОВЕДЕНИЯ + НАБЛЮДЕНИЕ + ГИПОТЕЗА + TEST DESIGN

Для текущего scope с отдельной трассировкой каждой карточки:

1. Сформировать `change_analysis_basis`:
   - fresh Bitrix description, comments и применимые attachments;
   - resolved external requirement/design sources с provenance:
     `BITRIX_REQUIREMENT`, `YANDEX_WIKI_REQUIREMENT` или `FIGMA_DESIGN`;
   - exact change inventory из Git/GitLab MR/commit/diff, только если
     attribution доказан; task ID сам по себе не attribution;
   - existing accepted coverage из `slider-qa-docs`.
2. Определить affected components.
3. По central contract
   `../../graphify-first/SKILL.md` выполнить `--ensure <repo>`
   до source query. После gate использовать Graphify query и необходимые
   get_node/get_neighbors/shortest_path для behavior/dependency relations.
4. Построить exact `source_behavior_map`: UI entry → handler/store →
   request → persistence → hydration/render → error/recovery.
   Для каждой значимой ветви или перехода в согласованном объёме связать
   исходник (`repo@SHA:file:line` и символ) с ID одного или нескольких
   сценариев в существующем реестре либо зафиксировать обоснование пропуска.
   Если чтение кода выявило риск сверх сценариев из карточки, указать этот
   риск в связанном сценарии или записи `hypothesis_ledger`.
   Для Редактора до выбора данных и реализации пройди [выбор по риску](editor-debug.md)
   и внеси решение о `editor_debug` в те же каналы наблюдения.
   Рассмотреть __SLIDER_QA__ и TanStack Query/Suspensive наравне с другими
   каналами по [контракту выбора](../../slider-runtime-characterization/references/react-query-reference.md#выбор-и-учёт-диагностических-каналов).
   Зафиксировать observation_channels в существующем scenario evidence:
   цель, PLANNED/USED/NOT_APPLICABLE/UNAVAILABLE, причина, evidence_refs,
   альтернативный способ. Не загружать неприменимые upstream-навыки.
5. Сформировать или дополнить общий `hypothesis_ledger` по source map, требованиям,
   exact diff, зависимостям и покрытию до runtime, параллельно test design.
   После подтверждения candidate выполнить раннее bounded runtime-наблюдение основных entry points и
   переходов. Для UI использовать пользовательские действия; DOM/CDP,
   Network, API, DB и persisted JSON являются supporting evidence. Наблюдение
   фиксирует actual behavior и не назначает verdict.
6. Уточнить `hypothesis_ledger` по наблюдениям. Каждая строка содержит:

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
   status: PROPOSED | CONFIRMED | REFUTED | BLOCKED
   ```

7. Использовать `$slider-test-design` для минимальной достаточной модели:
   risk → technique → action → product oracle → evidence → lifecycle.
   Внутри этой же фазы применить раздел «Глубина проверки в согласованном
   объёме»: нужный первичный материал, конкретный метод, независимый критерий
   и адресный контроль альтернативной причины при неожиданном actual.
   Использовать существующие test basis и `hypothesis_ledger`; не вводить
   новый этап, документ, approval или остановку перед разрешённым testing.
   Уточнение проверки не расширяет scope и не разрешает deploy/merge.
8. Для каждого применимого класса выбрать техники по риску: equivalence
   partitioning, boundary values, decision table, state transitions, negative,
   pairwise, metamorphic, persistence/reload и semantic visual checks. Общий
   UI-компонент не схлопывает разные доменные контракты.
9. Найти существующее task-neutral покрытие и распределить сценарии по
   fastest sufficient layer: unit/component/API/UI/E2E/manual visual.
   Если intake содержит `FIGMA_DESIGN`, применить Figma visual-oracle contract
   из `$slider-test-design`: точный frame/version, матрица
   `viewport × state × data`, computed-style/DOM evidence и явная
   классификация каждого расхождения. Обязательны `figma_evidence_v1`,
   отдельные counters visual/behavior/accessibility по каждой группе и
   frame-level accounting; semantic coverage не заменяет visual automation.
10. Не выдумывать boundary, expected behavior или coverage из task ID,
   количества tests либо общего UI-компонента.

Не выполнять несколько полных review одной и той же матрицы до первого
исполняемого evidence. После initial pass пересматривать только изменившиеся
requirements, hypotheses, scenarios и gates.

Graphify не заменяет exact Git diff; Git diff не заменяет Graphify
relations. Source/current implementation/test/methodology объясняют поведение и
риски, но expected product result берётся только из explicit task requirement,
accepted product contract/accepted QA truth либо доказанного независимого
invariant/read-back. Недоказанный oracle даёт `UNKNOWN/BLOCKED` зависимому
scenario.

`FIGMA_DESIGN` задаёт visual/design expectation, но не заменяет business
requirement из `BITRIX_REQUIREMENT` или `YANDEX_WIKI_REQUIREMENT`. Конфликт
источников фиксируй как oracle gap и не разрешай догадкой.

Если карточка не содержит критериев приёмки, найди accepted contract или
независимый invariant. Реализация и наблюдение дают characterization и
гипотезу, но не подтверждают сами себя. Если ожидание не доказано, зависимый
сценарий получает ORACLE_GAP/BLOCKED; противоречие frontend/backend — кандидат
для проверки, а не автоматический product bug.

Перед вердиктом по любому API/UI-наблюдению докажи путь: (а) **канал пробы
соответствует каналу пользователя** — если маршрут берёт лицензию/аккаунт/роль из
серверной сессии, Bearer-проба недействительна (кейс 28764); (б) **контракт
фикстуры сверен с моделью из исходника** (кейс 27634: `item.link` — строка URL, а
не boolean); (в) **обработчик действия прочитан до пробы** (кейс 28438 T9:
«Сохранить» = локальный `applySettings()`, персистенция — при выходе). Пока путь не
доказан — `BLOCKED_VERIFICATION` или typed gap, а не product bug. Утверждение
«ветка/MR влита или задеплоена» проверяется по remote ref (`git ls-remote`),
а не по отчёту, треду или сообщению.

Если реальное UI-действие невозможно, зафиксировать testability/manual gap, а
не подменять его API и не выдавать PASS.

## Фаза 3. PRODUCT RUNTIME

Runtime не начинается без согласованного scope: до явного
`SCENARIO_APPROVAL` (фаза 1) исследование не выполняется, а новый сценарий
требует явного расширения scope.

0. Селекторы и структуру DOM подтвердить дампом на том же стенде, где идёт
   проверка. Локальный стенд и olddev различаются именами классов и слоями
   разметки: ручки резайза локально — `.sg-resize`, на olddev —
   `[class*="resize_"]`. Копию элемента брать только вне
   preview/thumbnail-контейнеров: совпадение `data-id` с рабочим холстом даёт
   нулевой rect и ложный вывод об отсутствии элемента.
1. Для каждой выбранной гипотезы определить контролируемый эксперимент:
   изолированный аккаунт/context, disposable data, точные действия,
   machine-observable oracle, независимый read-back и cleanup.
   Для визуальной проверки панели на объекте шаблона использовать доступную
   тестовому аккаунту одноразовую копию шаблона с нужным объектом; проверить
   открытие, выбор объекта и удаление копии после пробы. Не опираться на чужой
   шаблон или недоступный тестовому аккаунту asset.
2. Сначала завершить набор проверки правки (`change`), затем смежный регресс
   (`adjacent`) по принятому контракту qa-docs. Внутри каждого набора запустить
   применимые существующие permanent tests; перед новым тестом выполнить шаг 10.
   Для смежных сценариев обязательны причина зависимости, requirement и docs SHA.
   Порядок, reuse/extend/new и запрет необоснованной смены ожиданий проверяются
   через regular_task_v1.regression по `../../../references/regular-task-contract.md`.
   FAIL не скрывает независимые сценарии; смежный регресс идёт после завершения
   целевых проверок, не одновременно с ними.
3. Проверить только отсутствующие API/UI scenarios; временный probe хранить в
   ignored `.reports/` и запускать через `scripts.runtime_probe_runner` и
   `scripts/run-slider-qa-task-tests.mjs`.
4. Обязательный vertical для persistence:

   ```text
   user action → request → saved state → reload/reopen → independent read-back
   ```

5. API/CDP/DB использовать как supporting evidence и независимый read-back, но
   не вместо наблюдаемого результата пользователя.
   Проверки санитизации выполнять на фактической пользовательской границе ввода:
   для вставки форматированного текста передавать реальный clipboard payload
   (`text/html` вместе с `text/plain`) и выполнять пользовательскую paste-команду.
   Прямая запись строки вроде `&nbsp;` в JSON/API проверяет сохранение буквального
   текста и не доказывает ни ошибку, ни корректность clipboard-санитизации.
   Postman/API разрешено использовать для недоступного через UI предусловия, но
   не для замены проверяемого пользовательского действия.
   То же правило действует для __SLIDER_QA__ и query/mutation states:
   USED требует фактического наблюдения, внутренний success не доказывает save.
   Не менять кеш/handlers ради PASS; недоступную вспомогательную диагностику
   заменять разрешённым независимым способом, не останавливая остальные scenarios.
6. Классифицировать результат каждого эксперимента отдельно:
   `MATCH`, `PRODUCT_BUG`, `TEST_BUG`, `AUTOMATION_DRIFT`,
   `TEST_DATA_LIMITATION`, `INFRASTRUCTURE`, `ORACLE_GAP` или
   `TESTABILITY_GAP`.
7. Finding не останавливает независимые scenarios.
8. При failure выполнить inline triage: проверить oracle/актуальные уточнения,
   пользовательский жест, render/save convergence, locator, данные и auth;
   повторить независимое воспроизведение. Затем классифицировать, а не
   подключать отсутствующий skill или начинать ещё один полный review.
9. Один ignored recovery на root cause; повторный failure классифицировать и
   продолжить независимые проверки.
10. Перед новым permanent test выполни через Graphify инвентаризацию
    `slider-autotests`: существующие сценарии, fixtures и helpers для того же
    поведения. Сверь их oracle с текущим требованием и зафиксируй по каждому
    обязательному сценарию решение `reuse | extend | new` с причиной. Наличие
    похожего имени не доказывает покрытие; новый тест допустим, когда
    существующий не покрывает нужный oracle или его расширение ухудшит ясность.
11. Подтверждённый стабильный сценарий с public seam, контролируемыми данными и
    machine oracle преобразовать в task-neutral permanent test. Product bug
    получает `xfail(strict=True, raises=TypedDefect)`, manual package и, для
    наблюдаемого UI-дефекта, короткое repro-видео. Перед записью включить
    Playwright video либо другой стабильный browser channel, затем независимо
    повторить минимальный сценарий; успешный повтор после изменения использовать
    для retest, но не подменять видеозаписью assertions regression-теста.
12. В testing свести актуальные адресные результаты. Повторить только
    затронутые сценарии. Единый прогон целевого пакета выполнить на stage.
13. Модуль с прогоном дольше ~15 минут запускать частями и обновлять access
    token: session-scoped токен живёт около 15 минут, поэтому длинный прогон
    даёт `401` на setup/cleanup следующих сценариев. Такие сбои классифицировать
    как `INFRASTRUCTURE`, а не как продуктовый дефект, и закрывать адресным
    перезапуском; перед планируемым aggregate дробить файл на части.

### Stop-gate обязательных сценариев

Перед любым промежуточным handoff и перед final пересчитать
`remaining_mandatory_scenarios`. В список входят все обязательные сценарии со
статусом `PLANNED` или `IN_PROGRESS`, а также проверки, повтор которых требуется
после изменения теста или фикстуры. Непустой список запрещает останавливать
QA-цикл, кроме точного блокера, который действительно требует действия
пользователя или изменения внешнего состояния. Product bug в одном сценарии не
закрывает и не отменяет остальные независимые сценарии. Статус Git delivery и
промежуточный finding также не являются terminal verdict.

До aggregate каждое actionable requirement связано минимум с одним scenario,
а scenario имеет terminal status. Для каждого scenario обязателен v4
test-data contract: класс, fixture ID при наличии, владелец, mutation policy,
cleanup и parallel safety. Persistent fixture сохраняй; для изменений создавай
disposable copy. P0/P1 содержит `test_design_basis` с methodology/practice
provenance; она не заменяет product oracle.

Для `FIGMA_DESIGN` до delivery Independent Reviewer проверяет exact frame
inventory, три раздельных baseline artifact, critical CSS/property ledger,
targeted run каждой группы и один `current_acceptance_run`. Historical
invalid runs не участвуют в verdict. Незавершённый visual gate, отсутствующий
review receipt либо `unclassified != 0` запрещают полную приёмку, но не честный
handoff с gaps. Незакоммиченный owned diff при delivery NONE допустим:
`AWAITING_DELIVERY_APPROVAL`, не product failure. Clean-state обязателен после
завершённого delivery. Технический Reviewer не заменяет human approval нового
browser baseline по Figma contract.
Перед снимком и сравнением типографики дождаться фактической загрузки нужного
web-шрифта (`document.fonts`/FontFace status `loaded`) и зафиксировать это в
runtime evidence; одно только CSS `font-family` не доказывает отсутствие
fallback-шрифта. Если загрузка не подтверждена, классифицировать визуальную
сверку как неполную, а не объявлять соответствие макету.

Отдельная `$qa-bug-hunt` фаза запрещена: Controller явно вызывает навык для
выбранных достижимых гипотез внутри обычного testing, без отдельной команды
пользователя. Используй общий `hypothesis_ledger`, существующие evidence и
разрешения; отсутствие гипотез не требует вызова. Probe и source не доказывают
дефект: нужны независимый oracle, пользовательское воспроизведение и manual
package. Находка не останавливает независимые проверки; stage-regression не
превращается в повтор полного цикла.

## Фаза 4. VERDICT + DELTA

Для Редактора сверь [применение выбранных инструментов](editor-debug.md)
с текущими доказательствами. Не засчитывай диагностическую подмену как приёмку.

Перед вердиктом Controller сверяет трассировку значимых ветвей из
`source_behavior_map` с результатами сценариев и `evidence_refs` текущего
кандидата. У каждой ветви должен быть результат проверки или обоснованный
пропуск. Отсутствие сценария или evidence для обязательной ветви фиксируется
как пробел покрытия и учитывается в действующих правилах вердикта. Для
stage-regression переиспользуй трассировку целевого набора и уточняй её
по интеграционной дельте.

Перед verdict проверить observation_channels: не осталось PLANNED, у USED есть
evidence_refs текущего basis, исключения объяснены. Это задача Controller и
Reviewer при его участии; отдельная review-фаза не создаётся. Все инструменты
использовать необязательно; gap определяется непроверенным обязательным oracle,
а не отсутствием вспомогательного API.

Сверь каждое обязательное требование с результатом текущего run и evidence.
`EXCLUDED` допустим только с основанием неприменимости или согласованного изменения
scope; недоступная фикстура, непрочитанное вложение и незавершённый путь — gaps,
не исключения. `FAIL` одного сценария не закрывает оставшиеся независимые проверки.
Отделяй число уникальных сценариев от браузерных пар и повторов; не расширяй PASS
с проверенного узла на весь поток. Обнови шапку существующего checkpoint по
`docs/codexcli-artifact-lifecycle-policy.md` относительно корня control-plane.

В testing сообщить `FUNCTIONAL_PASS`, готовность интеграции `READY_FOR_MERGE`
или подтверждённый `FAIL`. Итоговый `PASS` относится только к stage-regression.
Техническую остановку до verdict сообщать отдельно как `BLOCKED_DEPLOY` или
`BLOCKED_MERGE_CONFLICT`:

```yaml
tested: []
not_tested: []
bugs: []
residual_risks: []
automation_delta: none | proposed | approved
docs_delta: none | candidate | accepted
cleanup: clean | blocked
```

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
См. `../../references/knowledge-promotion-contract.md`.

Machine-readable evidence может храниться отдельно, но пользователь получает
один product-first report, а не несколько отчётов одного run.

- `PASS`: все обязательные проверки текущего функционала завершены успешно,
  новых дефектов нет. Документально известный дефект вне исправляемого scope
  учитывается отдельно и не понижает PASS при доказанном совпадении симптома
  и отсутствии ухудшения; XFAIL сам по себе такого доказательства не даёт.
- `FAIL`: подтверждён новый дефект, ухудшение известного или не исправлен баг,
  устранение которого входит в текущий scope; независимые scenarios завершены.
Недоступный oracle, testability gap или сбой test harness остаётся внутренним
gap и сохраняет задачу `IN_PROGRESS`; такой gap не становится product verdict.
Task-level `BLOCKED` допустим только до product verdict как `BLOCKED_DEPLOY`
или `BLOCKED_MERGE_CONFLICT` в `execution.technical_blocker`.

Отдельно сообщи `known_findings`, `acceptance` и `delivery`: пользовательская
приёмка с известным дефектом не переписывает фактические результаты тестов.
Продуктовый FAIL не выводится из raw pytest exit code до triage, а known XFAIL
не скрывает gaps обязательных проверок. Полная приёмка требует закрытого
denominator и всех применимых visual gates.

`unclassified_scenarios: 0` описывает завершённость выбранной минимальной
модели, но не доказывает её полноту без `$slider-test-design`.

После human approval передать permanent delta владельцам:

- `slider-autotests` — task-neutral automation;
- `slider-qa-docs` — current contract после acceptance, включая
  [обновление QA-вики](#обновление-qa-вики-по-функциональности);
- `slider-qa-docs` — non-current coverage, confirmed findings и retest
  conditions при `FAIL/REWORK_REQUIRED` или техническом blocker, если тесты уже интегрированы
  в `slider-autotests/main` и product change находится в `stage`.

Raw traces и неподтверждённые гипотезы остаются только в ignored `.reports/`.

## Optional verifier

`roles/verifier.md` не входит в default route. Он разрешён только:

- после approved high-risk mutation;
- перед merge;
- когда diff затрагивает authorization, ownership, destructive cleanup либо
  release gate.

Verifier read-only, не повторяет product runtime и не назначает product verdict.

## Специализированные режимы

### `stage-coverage-audit`

Использовать отдельный prompt. Сначала доказать task-level applicability к
deployed runtime, затем искать пропущенные requirements, runtime checks и
automation. Coverage gap не является product bug.

### `verified-audit`

Проверять только ранее принятый контракт и существующий regression на dev.
Новый feature scope возвращать в `testing`.

### `released-sync`

Не выполнять product QA на production. Синхронизировать docs/lifecycle только
при доказанном соответствии accepted stage и release evidence.

## Завершение

Всегда заполнить `docs_ownership_sync`, `qa_control_baseline_check`,
`artifact_cleanup` и `skill_review_observation` либо явный `SKIP(reason)`.
Control-plane checks не входят в product evidence и выполняются один раз после
законченного управляющего patch, а не на каждую карточку.

## Completion review и восстановление

Перед финальным ответом, включая BLOCKED и паузу, выполняй completion review
по AGENTS.md#завершение-задачи и qa-task-completion-validator. Ретроспектива
не ждёт отдельного запроса. Используй knowledge_review; при compaction сохраняй
ограничения, отозванные разрешения, approvals, evidence и незавершённые обязательства.
После восстановления перечитай актуальные правила до продолжения.

## QA-флоу задачи (владелец: Controller)

1. Каждая задача имеет собственную ветку. Ветка задачи и её последний коммит
   определяются из карточки Bitrix; тестирование идёт на этом коммите.
   Исключение — задача решается на ветке другой задачи: это фиксируется явно
   (причина, владелец ветки, точный SHA).
2. Контекст карточки Bitrix доступен в любой момент: перед testing выполняется
   только delta-review изменившихся требований, комментариев, вложений и
   макетов.
3. Context-review выдаёт проверенные branch/SHA. После отдельного подтверждения
   этого candidate запускается скрипт деплоя именно этой версии; Controller
   ждёт ответ пользователя об успешном деплое либо об ошибке юнит-тестов.
   Ack и таймаут не являются доказательством сборки. Успех deploy не запускает
   testing автоматически: отдельный запуск выполняет пользователь.
4. Ошибка деплоя или developer unit tests во время сборки — задача получает
   `BLOCKED_DEPLOY`, ветка сохраняется, и очередь переходит к следующей задаче.
   Эти unit tests — источник QA-сценариев, но не QA evidence; QA их не исправляет.
5. Успешный деплой — testing выполняется по задаче до отдельного `PASS` или
   `FAIL`.
6. Отчёт о работе содержит чек-лист проверок в пользовательской форме (кратко и
   понятно) и блок «Требуется решение от вас». Блок решений принадлежит текущему
   этапу: при `PASS` кандидата на `testing` он предлагает подготовку MR ветки
   задачи в `stage`, фиксацию наблюдения и следующую задачу очереди, но не
   приёмку задачи, delivery в `slider-autotests/main` или публикацию
   QA-документации — они следуют только после успешного `stage-regression`.

## Единый порядок и полнота сценариев

Внутри testing обязательны три последовательных шага: white-box обеих половин
монолита и предварительные сценарии → исследование UI (с Figma при наличии)
и уточнение сценариев → постоянные автотесты, выполнение и verdict.
Первичный дизайн готовится до UI; новые наблюдения изменяют только затронутую
часть модели. Исполняемые исследовательские probes допустимы на шаге UI,
но не заменяют постоянные автотесты.

В regular-task-v1 перед VERDICT_READY валидатор требует regular_task_v1.coverage:
`basis_id`, `scenario_ids`, `sources` (repository, sha, evidence_ref для Editor
и Flask), `branches` (id, source_ref, symbol, scenario_ids). Все требования
с actionable, кроме false, покрываются scenario.requirement_ids. Полный
scenario_ids сохраняется при обновлении checkpoint; удаление сценария требует
явного пересмотра scope, а не уменьшения знаменателя ради PASS.
Каждый сценарий содержит automation: nodeid постоянного tests/*.py, basis_id,
status PASS/FAIL/XFAIL и evidence_ref запуска. Исключение: automation_decision
со status user, owner, source и trigger по явному решению пользователя.
FAIL/BLOCKED сохраняются как промежуточный статус сценария и не становятся
product `BLOCKED`; отсутствие автоматизации блокирует VERDICT_READY и приёмку,
оставляя задачу `IN_PROGRESS`.

Структурный check-test-automation-contract.py проверяет все TC-* в
docs/test-cases независимо от automation_contract. Существование функции
не заменяет pytest collect и evidence исполнения на текущем basis.

## Обновление QA-вики по функциональности

При публикации применяй раздел «QA-вики: источники и приёмка» в
`docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md` от control-plane.
Внешняя Яндекс Вики аналитика приоритетнее QA-вики; конфликт даёт ORACLE_GAP,
отсутствующий раздел дополняется согласованными требованиями с provenance.
При доставке каждой принятой задачи обнови в `slider-qa-docs` страницу
функционала и её запись в `docs/onboarding/functionality.md`. На странице и
в каталоге добавь или актуализируй ссылки на проверенные сценарии в
`docs/test-cases/`; в каталоге также проверь ссылку на страницу функционала.
Если подходящей страницы нет, создай её. Включай только принятую и проверенную
дельту, сохраняя связанные проверки, трассировку и известные пробелы.
Перед push проверь целевые файлы и якоря ссылок, включая их соответствие
проверенному объёму. Перед завершением доставки и cleanup подтверди коммит
QA-вики в удалённой `slider-qa-docs/main`. В итоге доставки укажи SHA и ссылки
на страницу функционала, запись каталога и проверенные сценарии.
Testing PASS не заменяет stage-regression и приёмку основного маршрута.
FAIL/BLOCKED не становятся принятым поведением; подтверждённые находки — non-current.

### Проверка перед долгой операцией

В существующем evidence сценария укажи два наблюдения:

- **Данные:** какой признак проверен у рабочей копии до действия. Для переноса
  пользовательского шрифта проверь его регистрацию в шаблоне: одного имени
  семейства в настройке стиля недостаточно. Для миграции при первом открытии
  проверь исходный формат до открытия копии.
- **Интерфейс:** до какого шага дошёл пользователь на этой сборке и по чему
  видно, что экран готов: например, мастер показал выбор шаблона или редактор
  открыл нужный слайд. Ожидание конкретного `iframe` из старого теста этого
  не подтверждает. Если первое открытие меняет данные, продолжай тот же
  сценарий без повторного открытия.

Если нужного признака нет, подбери другую копию. Если путь расходится с тестом,
сверь тест с фактическим интерфейсом. Пока предусловие не выполнено, не запускай
долгую операцию и не считай целевое поведение проверенным. Если недоступность
действия сама нарушает требование, проверь её отдельно по контракту баг-репорта.
