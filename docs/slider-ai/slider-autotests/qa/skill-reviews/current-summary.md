# Skill Review Current Summary

## Назначение

Это живая очередь открытых наблюдений Skill Review Loop. Реализованные,
отклонённые и заменённые решения здесь не хранятся: они защищены активными
rules/tests и доступны через git history.

Файл обновляется после каждой нетривиальной QA/SDET задачи, если появился
полезный `skill_review_observation`. Одиночный шум не превращается сразу в
правку skills, но фиксируется здесь до batch review.

## Snapshot

| Поле | Значение |
| --- | --- |
| Last updated | 2026-12-05 |
| Open observations | Открытые и отложенные пункты перечислены ниже; прежний счётчик включал закрытые записи |
| Ready for batch review | Требуется: на момент сверки ledger `completed_cycles_since_review=9`, `review_due=true`; частичный обзор не сбрасывает счётчик полного review |

## Полевая проверка Elephant-Goldfish

`recurrence_key: scenario-handoff-and-resume`, `classification: process_rule`.
Основание: пропущенные визуальные требования в 29062 и 29086, расширение
объёма в 28984. Контролёр берёт **первые три разные штатно назначенные карточки**
с разрешённым testing после внедрения. На старте отмечает здесь ID и ссылку
на этап, чтобы незавершённая или неудачная карточка не выпала из выборки.
Для первой проверки пользователь выбрал [Bitrix 29364](https://tracker.example.internal/workgroups/group/16/tasks/task/view/29364/).
Проверена 1 из 3 карточек: основной testing `41bb73db-ea99-474c-8307-cf83051e0c52`,
stage-regression `651c5c3d-6885-4adf-ac33-d41aa22ed020`. Сверены восемь
`qa.receipt` по разным попыткам одной карточки. На ветке принят результат
AC1–AC11; дальнейший регресс остановлен из-за ошибки списка шаблонов в бэкенде
(решение пользователя в `slider-context`, ревизия 4283).

На двух изменениях макета проверка нашла реальные дефекты, исправления прошли
адресный ретест. Два вывода пришлось отозвать: Bold без явного пользовательского
действия (4230) и проверка строки шрифта за пределами модального окна экспорта
(4248). Независимый подсчёт пропущенных AC и повторов без новой гипотезы отсутствует.
От первого сохранения карточки (4103) до регистрации визуальных дефектов (4149) —
56 минут календарного времени, включая ожидания; это наблюдаемый интервал,
не чистая длительность testing. Переносимость между моделями — `NOT_CHECKED`.
На следующих двух карточках проверить, отбрасывает ли контролёр вывод без
конкретной зоны интерфейса и воспроизводимого пользователем предусловия
до записи FAIL; при возобновлении учитывается последнее решение по сценарию.

По каждой после этапа: сопоставить исходную матрицу AC, checkpoint и `qa.receipt`
по [правилу сверки](../../../../agent-telemetry-qa-flow.md). Указать пропущенные
AC по независимой сверке, число пользовательских исправлений scope, повторов
без изменившихся условий/гипотезы и время от начала подготовки карточки до
первого продуктового сигнала (ожидания обозначить отдельно). Привести ссылки
на основания счёта. Если нет сигнала, времени или независимого подтверждения,
оставить показатель неизвестным. Переносимость проверить только при фактической
смене модели по решению пользователя; иначе `NOT_CHECKED`. После третьей
карточки сравнить наблюдения с исходными случаями и решить, что сохранить
или исправить; не выводить ускорение из несопоставимых длительностей.

## Наблюдения 29086 (2026-11-23)

- `recurrence_key: figma-visual-coverage-before-verdict`, `classification: methodology_gap`:
  вердикт 38/38 functional PASS выдан до обязательной визуальной сверки с макетом
  15739:386575; скилл `figma-design-to-code` и `figma-visual-oracle-contract.md`
  подключены только после замечания пользователя. Владельцы: `slider-test-design`,
  `figma-design-to-code`; проверка на следующей UI-задаче с Figma — визуальный узел
  в matrix до verdict, human review обязателен.
- `recurrence_key: figma-node-zone-proof`, `classification: methodology_gap`:
  Figma-узел выбран по имени «Input number», но внутри «Начертание»/«16» — поле
  шрифта в правой панели, не toolbar. Владелец: `figma-design-to-code`; проверка —
  визуальный отчёт содержит node ID + version + proof зоны по содержимому узла.
- `recurrence_key: verified-vs-unverified-wording`, `classification: process_rule`:
  проверенное расхождение AC3/AC4 названо «не проверено/не закрыто», что ложно
  прочитано как неполнота прогона. Владелец: `regular-task-contract`; проверка —
  ревью отчёта без замечаний по терминологии.

| Review proposals | Временно в `.reports/skill-review/`, после решения удаляются |

## Current Observations

- `recurrence_key: external-skills-real-task-validation`, `classification: methodology_gap`:
  по одобрению пользователя адаптированы bounded source-led adversarial-анализ,
  условный RE fallback, provenance сетевого контракта и компактный source tour.
  Владельцы: `qa-adversarial-audit`, `editor-assets-sdet`,
  `browser-runtime-evidence`, `graphify-first`; UI coverage/oracle сохраняются
  у `slider-test-design`. Структурные gates не доказывают прирост эффективности.
  Проверка — на реальной очереди 29166 → 29060 → 29062: сначала context-review,
  runtime только после отдельных действующих разрешений и подтверждённого deploy.
  В существующем task context отмечать полезные/опровергнутые гипотезы, лишние
  чтения, блокеры, recovery и вмешательства пользователя; `skill_effects`
  необязателен, отдельный журнал не нужен. Не запускать RE/HAR инструменты ради
  оценки, если exact source уже достаточен. После реального этапа — контроль
  результата и ретро; до этого эффективность остаётся непроверенной.
  Открытая проверка `finding-source-chain-before-classification`: на следующей
  разрешённой находке убедиться, что до классификации исследованы локальный и
  общие обработчики, принятие значения и сохранение, а результат записан в
  существующем evidence без напоминания пользователя. Владельцы — `qa-bug-hunt`
  и `slider-runtime-characterization`; структурный guard не доказывает выполнение.

- `recurrence_key: figma-oracle-vs-functional-only-testing`, `classification: methodology_gap`:
  при проверке 29062 агент применил только функциональный oracle AC3.4 и не завёл
  `figma_evidence_v1` с разделением visual/behavior/accessibility; 8 замечаний
  Дизайнера были визуально-layout классом и не были выявлены. Дизайнер свела
  рендер с обновлёнными макетами Figma и нашла 3 воспроизводимых дефекта
  (VIS-04/05/06), подтверждённых позже locator-кликами на том же candidate.
  Корень — не отсутствие Figma-макетов, а неприменение контракта
  `figma-visual-oracle-contract.md` как отдельного oracle и completion gate
  `visual_automated + manual_with_reason + blocked == frames_total`.
  Владельцы: `slider-test-design`, `slider-ui-testing`; подтверждающая проверка —
  на следующей UI-задаче с Figma baseline: до verdict заполнить figma_evidence_v1
  и счесть все frame-ы, не подменять VISUAL строку функциональным селектором.

- `recurrence_key: specialized-payload-enforcement`, `classification: process_rule`:
  `scripts/validate-prompt-state-contracts.mjs:9–28` проверяет каталог, наличие схем
  и списков полей, но не фактический payload запуска. PASS каталога нельзя выдавать
  за автоматический контроль permissions и результата специализированного режима.
  Владелец — control-plane; open: отдельное решение о необходимости runtime
  validator и его подключении, проверка malformed payload на реальной границе.
- `recurrence_key: real-probe-launcher-integration`, `classification: methodology_gap`:
  launcher проверен с имитатором probe runner и настоящим дочерним pytest;
  отдельные framework self-tests настоящего runner не доказывают полный путь
  package/envelope → attestation → pytest → receipt → context ledger.
  Evidence: `scripts/tests/test-run-slider-qa-task-tests.mjs`,
  `scripts/slider_context_test_run.py:98–129`. Владелец — control-plane/framework;
  open: изолированный сквозной framework-сценарий без продуктового runtime.

- `recurrence_key: editor-candidate-stage-test-reuse`, `classification: process_rule`:
  регресс 29172 после локальной проверки потребовал ремонта fixture и повторной
  разведки вместо воспроизведения готового набора; визуальное evidence осталось
  неполным. По решению пользователя основной [маршрут](../../../editor-qa-levels.md)
  возвращён на olddev: стабильный целевой набор до merge, тот же набор плюс
  риски интеграционной delta после merge. Локальный стенд отключён до отдельного
  распоряжения. Владелец — Controller; trigger проверки пользы — следующий
  разрешённый цикл candidate → stage. Сокращение повторов ещё не измерено.

| Date | Observation | Evidence | Candidate owner | Status |
| 2026-11-24 | До testing строить матрицу `AC → тест → oracle → источник`; унаследованные и исторические сценарии без текущего AC — `OUT_OF_SCOPE`; ручную визуальную проверку фиксировать как acceptance source verdictа. recurrence_key: current-ac-scope-anchor, classification: methodology_gap | 28984: агент проверял заливку/сохранение/Undo вместо верстки меню и тултипов; два мнимых PRODUCT_BUG и черновик FAIL; пользователь уточнил, что все AC про верстку. Scope correction — `results` revision 1920, ручная визуальная проверка — revision 1921; запись verdict отклонена `VERDICT_ACCEPTANCE_SOURCE_NOT_BOUND`. Правки: slider-qa-loop (+зеркало), slider-qa-task-full-cycle, AGENTS.md (rework-cleanup: устаревшие raw-контексты и черновые verdict удаляются, исторические finding-ы помечаются `HISTORICAL_NOT_CURRENT_ORACLE` с SHA, Bitrix-история не удаляется) | slider-qa-loop / slider-qa-task-full-cycle / lifecycle | in-progress: правила внесены; проверить на следующем testing, что findings без текущего AC не меняют вердикт, acceptance source связан до записи verdict, а исторический FAIL-evidence не переносится в oracle |
| --- | --- | --- | --- | --- |
| 2026-11-05 | Правила процесса толкали агента к REST-дефолту и игнорированию профильных MCP, хотя Редактор — монолит. Исправлено как product-default: блок «Архитектура продукта», дефолт UI/E2E на Playwright headless, отдельные API-кейсы только для контрактов без рендеринг-зависимости, MCP-first авторинг (`playwright`/`chrome-devtools`/`e2e`) при сохранении портативной базы. recurrence_key: editor-monolith-ui-first-mcp-first, classification: process_rule | Четыре пункта владельца 2026-11-05 (монолит, REST-перекос, слабое использование MCP, обязательный headless). Evidence монолита: `slider-web-editor/build.sh` пишет в `VITE_OUT_DIR`; flask раздаёт бандл `/static/react-editor-static/assets/` (шаблон `templates/react-editor/index.html`) и `frontend/editor-static/assets` (`myproject.py:1164`); `editor-build-webhook.sh` собирает единый candidate frontend+backend SHA. Правки: slider-test-design (+зеркало), test-pyramid-layer-contract (+зеркало), slider-ui-testing (+зеркало), browser-runtime-evidence (+зеркало), roles ui-tester/ui-test-author, mcp-allowlist-policy, AGENTS.md | skill (slider-test-design, slider-ui-testing, browser-runtime-evidence) \| policy (mcp-allowlist) | in-progress — правила внесены; проверить на следующей UI-задаче, что дизайн по умолчанию UI-first headless и авторинг идёт через профильные MCP. Решения владельца 2026-11-05: приняты все три — (1) директива действует как есть; (2) лимит SKILL.md поднят до 540 (`check-codex-skills.js`), блок «Архитектура продукта» возвращён в slider-test-design/SKILL.md (+зеркало), упоминания лимита согласованы в codex-skills-official-guidance и skill-review-loop (+зеркало); (3) следующая UI-задача — контрольная точка применения |
| 2026-11-05 | Подтвердить native document round-trip отдельно от установки и MCP transport. recurrence_key: native-document-roundtrip, classification: process_rule | Реальный MCP initialize/list/version/EOF и live OpenCode version прошли; пилот PowerPoint создал пустой документ, но исследованное AX-поддерево не дало текстовой цели. Неопределённый ответ click потребовал read-back, а не повтора | native-desktop | open: ввод/сохранение/reopen и отсутствие помех работе пользователя остаются непроверенными; нужен отдельно разрешённый адресный пилот, без автоматического headed fallback |
| 2026-11-05 | Проверить применение общего DB-контекста на входе/выходе навыков, а не наличие ссылок в инструкциях. recurrence_key: shared-context-stage-resume, classification: process_rule | В изолированном live context-review реальная карточка и Figma сохранены, другая MCP-сессия восстановила permissions/checkpoint; API-регрессия проверяет scope isolation и поиск run после restart. Общий контракт подключается к QA-loop и цепочке навыков | slider-qa-loop / slider-context | in-progress: инфраструктурный flow проверен; следующий явно назначенный продуктовый QA-цикл должен подтвердить использование навыками без потери gaps и без автоматического продвижения этапов |
| 2026-11-02 | При проверке fidelity сравнивать наблюдаемую семантику и совокупную геометрию, а не равенство одного сериализованного поля; учитывать компенсацию связанными полями, единицы, наследование и масштаб. recurrence_key: coupled-geometry-oracle, classification: methodology_gap | Независимые чтение документа и рендер выявили частичную компенсацию отступа полем контейнера: исходный assertion был недостаточен, хотя остаточное смещение подтвердилось. Timeout без диагностического evidence оставлен unknown; успешный адресный повтор не доказывает причину старой ошибки | slider-test-design / openclaw-test-audit | open: предложено усилить semantic oracle существующей проверки; тесты и skills в этом разборе не изменялись |
| 2026-11-02 | Оценивать навыки по решениям и повторным попыткам, а не по числу файлов или загрузок. recurrence_key: skill-effect-versus-artifact-count, classification: process_rule | Расширенный анализ Git за 04.10–02.11 и `.reports/`: большая часть файлов — интеграционные клоны; найдены точные копии отчётов и разнесённые checkpoints, но SHA/receipt/read-back нужны для воспроизводимости. Существующее правило компактного пакета уже действует | skill-review-loop / lifecycle | open: сравнить следующий разрешённый QA-цикл с прежним по лишним попыткам, user corrections и читаемости текущего checkpoint; без нового обязательного журнала и без локальных моделей |
| 2026-11-02 | Проверить live-доставку подсказок router в обоих клиентах. recurrence_key: skill-router-client-event-parity, classification: process_rule | Исправлены отсутствие PostToolUse в OpenCode, потеря ожидающих hints и повтор A → B → A. CLI и зарегистрированные V2 hooks проверены: 14 Python и 6 Node-тестов; регрессии до исправления воспроизведены. Codex matcher не зависит от имени инструмента | skill-router / client integration | in-progress: синтетический regression PASS; остаётся live-smoke Codex с trusted hooks и OpenCode. Польза навыков и экономия токенов этими тестами не доказаны; маршрут проверки — codex-skill-router.md |
| 2026-11-02 | Перед прогоном сверять точный collected список со scope и наличие visual reference; флаги video/trace не доказывают запись при собственных browser fixtures. recurrence_key: runtime-selection-and-recording-preflight, classification: process_rule | Неточный отрицательный `-k` включил исключённый сценарий и проверку без reference; адресный запуск с recording flags не создал артефакты. Фактические результаты классифицированы отдельно, scope и oracle не ослаблены | slider-ui-testing / browser-runtime-evidence | open: предложено адресное уточнение preflight; навыки и fixtures автоматически не изменялись |
| 2026-11-02 | Сравнить компактный пакет на следующем QA-цикле: один актуальный checkpoint, сводный результат запуска, visual evidence по цели, очистка заменённых TEST_BUG-попыток. recurrence_key: compact-qa-artifacts, classification: process_rule | По 29024 пользователь указал на 471 файл / 45,4 МиБ и одобрил сокращение. Lifecycle policy и два существующих skills обновлены; это не доказательство изменения поведения старых генераторов | browser-runtime-evidence / slider-ui-testing | open: проверить реальный следующий цикл; безусловные per-test outcome/final.png в существующей task-fixture не изменены, совместимость probe-runner и task-launcher требует отдельной code-проверки |
| 2026-11-02 | Проверить вертикальный smoke до расширения пробы: helper, реальный вход, активная фикстура и применимый read-back. recurrence_key: unverified-probe-contract, classification: methodology_gap | Повторы после `9114acd`/`e024d12`: 27728, pilot-27798 (iframe/пустой выбор шаблона), 29024 context-refresh/testing-notes.md (tuple/swatch/route). Аудит `.reports/skill-review/reports-directory-analysis/report.md`, F1; testing-patterns и phases уточнены по одобрению пользователя | slider-qa-loop / testing-patterns | open: инструкции внедрены; преимущество проверять на одинаковом входе по траектории вызовов, не по декларациям агента |
| 2026-11-02 | Проверить согласованность scope и текущей шапки checkpoint: gaps не EXCLUDED, FAIL не полнота, исторический RUNNING не текущий процесс. recurrence_key: verdict-scope-collapse / ambiguous-current-checkpoint, classification: process_rule | Аудит F2/F3: reviewer 28836, пилоты 28394/27798/27728; исторические шапки исправлены без смены product verdict. Phases, review-checklist и lifecycle уточнены | slider-qa-loop / lifecycle | open: на следующем разрешённом цикле сверить требования → evidence → verdict и шапку с итогом без нового журнала |
| 2026-11-02 | Проверить назначенный маршрут локальной интеграции: локальный состав, olddev и stage-разрешения раздельны. recurrence_key: local-stage-composition-pilot, classification: process_rule | [Runbook](../../../local-stage-regression.md), `scripts/tests/test-qa-batch.mjs`; реальные локальные результаты есть в `.reports/qa-integration/pilot-report.md`. 28394 LOCAL_PASS не предотвратил последующий stage build FAIL: pilot-28394/stage-build-fail-receipt.md; правило disposable pre-MR проверки уже действует | process/pilot | open: локальный пилот не доказывает stage PASS; завершение и актуальный candidate сверяет текущий владелец, исторические вердикты не переносятся автоматически |
| 2026-10-19 | На следующей назначенной задаче оценить применение четырёх вопросов внутри существующего test design: первичный материал, различающий метод, независимое доказательство, контроль альтернативы. recurrence_key: deeper-within-scope, classification: process_rule | Активный раздел «Глубина проверки в согласованном объёме» в slider-test-design и ссылка из QA-loop; новые этапы/остановки не добавлены. Влияние на скорость и качество ещё не измерено | process/pilot | open; использовать существующие evidence и completion review без отдельного отчёта |
| 2026-10-19 | Проверить первый реальный маршрут qa-pc Docker → пользовательский merge → slider stage-regression: передача той же ветки автотестов без повторного полного цикла. recurrence_key: sandbox-stage-handoff, classification: process_rule | [Контракт маршрута](../../../sandbox-to-stage.md); контрактные проверки receipt и launcher пройдены, реальный прогон Docker на втором ПК и передача ещё не подтверждены | process/pilot | open; требуется первый назначенный пользователем пилот |
| 2026-10-02 | Проверить regular-task-v1 на очередной пользовательской задаче; оценку скорости и качества выполняет пользователь. recurrence_key: regular-task-operational-parity, classification: process_rule | [Текущий checkpoint](../../../qa-effectiveness-implementation.md), regular gate и DB probe; contract tests не заменяют runtime | process/pilot | WAITING_CANDIDATE; архив удалять только после пилотов |
| 2026-09-06 | Проверить новый context-review на следующем запуске: требования до runtime, одинаково до и после merge, затем delta-only resume | По согласованному решению добавлены режим, state v3, отдельный context hash и negative gates для runtime/delivery; исходные safety gates сохранены | prompt/skill/script | реализация; практическая проверка следующего полного цикла ожидается |
| 2026-09-05 | После перехода на native watchers проверить свежесть SHA/content на следующем QA-run без обязательного ручного update | Сквозная проверка обнаружила drift также в full-cycle и baseline renewal, который локальные markers двух skills пропускали. Девять основных документов защищены общей проверкой и 36 positive/negative tests; центральный контракт, навыки и разрешённое обновление памяти согласованы | prompt/skill/process | правила и regression guards обновлены; проверка на следующем QA-run |
| 2026-09-04 | На следующей реальной задаче проверить единый state v2, ранний runtime, малые waves, hash-based delta и раздельные QA/acceptance/delivery gates | Ретроспектива 24182: поздняя атомаризация 56 пунктов, неверные oracle пустых списков/ссылок, невалидный параллельный aggregate и расходящиеся receipts. Локальные сценарии дополнены: NONE/ON_PASS, known/new defect, fresh basis, human Figma baseline, serial default и handoff до commit | prompt/skill/script/process | implementation verified locally; real task validation pending |
| 2026-08-22 | Behavior-level inventory и `171/171` design не доказывают глубину: baseline renewal должен декомпозировать реализацию до source-derived rules и atomic obligations, но ограничивать WIP одной вертикальной conversion wave | Последний аудит показал полный behavior inventory/design при `logic_model_v1` только для 2/171, а шесть новых постоянных artifacts не изменили oracle/automation/runtime/Product numerators; SliderDiagram prompt независимо подтвердил пользу obligation matrix и trace `rule → obligation → test → oracle → evidence` | prompt/skill/process | implementation verified locally; real baseline cycle validation pending |
| 2026-08-11 | Передаваемый `slider-autotests` должен разделять в README подготовку окружения, установку зависимостей и terminal-запуск; выбор тестов требует отдельного exactly-one pyramid registry и пользовательского интерфейса к существующему functional registry | Реализация в `codex/framework-portability` добавила README-команды, constraints, отдельный pyramid registry и фильтры `--pyramid-layer`/`--component`; strict inventory классифицирует 2062 nodes без unclassified/invalid/orphan. Clean-clone evidence Windows/macOS/Linux ещё не получено | framework/docs/test/policy | implementation verified locally; cross-platform acceptance pending |
| 2026-08-07 | Для Editor baseline нельзя считать полным без обязательной PowerPoint comparison axis по каждому применимому объекту и поведению | Пользователь повторно подтвердил PowerPoint как один из основных ориентиров; первоначальный baseline-renewal prompt включал Editor inventory, но не делал PowerPoint mapping отдельным знаменателем готовности | prompt/skill/process | accepted for implementation |
| 2026-08-07 | Полная актуализация QA baseline требует отдельного последовательного flow с frozen inventory и измеримым 98% gate; обычный task flow не должен незаметно расширяться до аудита всего продукта | Текущая база формировалась разными поколениями процессов; пользователь потребовал переисследовать release candidate `stage`, обновить accepted docs и перестроить automation. Реализованы отдельный `$slider-qa-baseline-renewal`, канонический prompt, короткий launcher и regression markers; требуется реальный многодоменный pilot | prompt/skill/process | in-progress |
| 2026-07-28 | Нулевой остаток в scenario ledger не доказывает полноту тестирования: до ledger нужна source-derived матрица типов объектов и обязательные positive/boundary/negative/state/persistence/visual/recovery категории | Пилот 27696 проверил одну обычную фигуру в безопасной центральной позиции и выдал `PASS`, но ручная проверка нашла overflow/overlap quick menu и непроверенное поведение градиента для линий/стрелок; замкнутые и незамкнутые кривые также имеют разные доменные контракты | prompt/skill/process | in-progress — active rules и `slider-test-design` подготовлены; validation on continuing pilot required |
| 2026-07-27 | Регулярный testing flow должен измеряться product runtime oracle, начинаться с общего batch-readiness и не размножать один framework blocker по всем карточкам; `FULLY_TESTED` требует 100% terminal product oracle | Первый pilot дал 0 fully tested; corrective runtime задачи 28250 выполнил 9 продуктовых сценариев и подтвердил два дефекта, а Supervisor/slider-qa-loop получили batch-readiness, `runtime_oracle_coverage` и отдельный `fully_tested`; требуется свежий column pilot | prompt/skill/test/process | in-progress |
| 2026-07-24 | Knowledge-retention gate нужно подтвердить минимум двумя реальными QA-задачами с разными terminal verdict | Ретроспектива пилота показала, что требования, findings и coverage decisions оставались в run reports и не образовывали постоянную проверяемую цепочку; contract и regression guard реализованы, но live delta/sync ещё не проверены | prompt/process/docs | in-progress |
| 2026-07-22 | Три lifecycle flow `testing`, `verified-audit`, `released-sync` требуют реальной проверки коротких entrypoint-промтов; direct task-isolated route уже доказан для `testing`, два остальных режима пока подтверждены только contracts/regression guards | Пилот дал product verdict по 26786, 28198 и 27990 через direct flow; nested/host-routed route дважды остановился до discovery; dev audit и released sync ещё не проходили отдельный реальный пилот | prompt/process | in-progress |
| 2026-07-21 | Покомпонентная self-verification control-plane не должна вытеснять product QA: до первого пилота нужен ограниченный test budget и вертикальные checkpoint вместо micro-gates | Checkpoint `26f7c5a` добавил 907 строк production-кода и 628 строк тестов; после его приёмки пользователь ограничил новые control-plane тесты 10–15 сценариями и потребовал перехода к одной production vertical и реальному pilot | process/policy | open |
| 2026-07-17 | Readiness olddev и remote SHA race gate нужно повторно проверять непосредственно перед mutating runtime-сценариями, даже если composite source gate уже прошёл | Batch из восьми задач: после read-only Library smoke Editor стал возвращать `502`; когда runtime восстановился, remote `stage` уже отличался от локального и индексированного SHA, поэтому повтор был остановлен без смешивания baseline и ложных product defects | prompt/process | open |
| 2026-07-16 | Перевод Targeted Feature QA из shadow в strict требует evidence реальных ежедневных запусков, а не только synthetic gate | Shadow READY, shadow capability violation и strict blocking пилоты пройдены; прямой `PASS_PROVISIONAL -> APPROVED` отклонён; реальных post-deploy manifests пока нет | process/policy | in-progress |
| 2026-07-16 | Делегированные bounded tasks требуют progress timeout и автоматического возврата critical path оператору | Один core worker и затем три workers/explorer оставались `running` несколько минут без файлов, status или blocker; после controlled shutdown реализация продолжилась локально | process/tool | open |
| 2026-07-15 | Подготовка disposable-презентации через `mode=set` требует отдельного ownership/readiness gate | В полном Targeted Feature QA после успешного create повторный `mode=set` для части presentation id возвращал `401` с `success:true`; UI-путь и ранее подготовленные fixtures работали, поэтому эксперимент исключён из product verdict | test/fixture/API | open |
| 2026-07-15 | Targeted runtime verdict требует triage raw failures до продуктовой классификации при доказанном automation drift | Пилот 24182: 26 passed / 13 failed; среди failures доказаны overlapping-coordinate click, macOS modifier mismatch, boolean ARIA oracle и strict XPASS, а persistence/list-indent требуют диагностики | prompt/skill/test | open |
| 2026-07-14 | Устаревшие `pytest.skip()` требуют кластерного remediation до объявления `prod_regression` строгим | Controlled olddev run: 607 passed, 28 failed, 86 skipped; технические и agent-facing инструкции исправлены, `prod_safe=false` | skill/test/policy/runtime | in-progress |
| 2026-07-14 | Lifecycle cleanup должен удалять фиктивные tests из executable inventory и одновременно переносить их требования в canonical backlog/manual gaps | Разбор 78 blockers удалил 53 unsafe/duplicate/placeholder node; остались docs/mapping sync и business-oracle review | policy/script/docs/test | open |
| 2026-07-14 | Human classification gate должен сохранять exact machine-readable selector manifest, а не только counts | Task 4 validator доказал арифметику, но без manifest следующие workers не могли безопасно восстановить selectors | policy/script/test | open |
| 2026-07-14 | Параллельные workers в одном worktree должны координировать staging и использовать path-limited commits | Disjoint write-set не изолирует общий git index | process/policy | open |
| 2026-07-14 | Условный `pytest.xfail()` требует `xfail(strict=True, raises=TypedDefect)`, чтобы не маскировать посторонние failures | Synthetic pytester подтвердил XFAIL только для известного дефекта, FAIL для unrelated assertion и strict XPASS для fixed path | skill/test/policy | open |
| 2026-07-02 | Для UI-regression нужен трёхслойный runtime verdict: active failure, известный defect и отдельный live DOM-probe | Task 24182 показал, что без разделения один P0 дефект размазывается на зависимые сценарии | prompt/process | open |
| 2026-07-02 | Видео и учебные источники нельзя автоматически превращать в test oracle без freshness gate против текущих source/docs/tests | Аудит 87 видео подтвердил, что текущие source/docs свежее части материалов | prompt/process/docs | open |
| 2026-06-24 | Feature/story loop нужно подтверждать реальными пилотами и regression guards, а не отдельным standalone prompt | Runbook и ledger contracts созданы, но pilot evidence ещё не завершил validation loop | prompt/process/docs | open |
| 2026-06-23 | Failure triage должен отделять raw failure reproduction от validated product-bug package после source, Postman/Newman и DB/oracle checks | Full-run triage выявил несколько false positive и oracle conflicts | prompt/process | open |
| 2026-06-18 | Business-only acceptance требует заранее проверенной матрицы аккаунтов по тарифам и сроку лицензии | Task 24984 сначала был заблокирован просроченными Business-аккаунтами | prompt/skill | open |
| 2026-06-17 | SVG/color-panel acceptance можно закрывать временным DOM/state probe, но постоянный pytest требует стабильных test id и debug read-back | Task 27852 прошёл live probe; устойчивый automation contract отсутствует | prompt/skill | open |
| 2026-06-16 | Canvas crop/resize automation требует debug geometry oracle для selected object и resize handles вместо координатного drag | Tasks 27796 подтвердили unit/runtime health, но live geometry oracle остаётся manual gap | prompt/skill | open |

## Optimization Backlog

| Priority | Proposal | Validation |
| --- | --- | --- |
| P0 | Завершить remediation legacy skip debt и повторить controlled `prod_regression` | Нет необъяснённых failures/skips; каждый skip имеет contract/evidence decision |
| P1 | Добавить lifecycle cleanup gate для удаляемых inventory nodes | Active references равны нулю; requirement перенесён в backlog/manual gap либо помечен obsolete |
| P1 | Добавить selector manifest к каждому classification approval gate | Counts повторно воспроизводятся из сохранённого manifest |
| P1 | Закрепить sequential/path-limited commit contract для workers в общем worktree | Каждый commit содержит только owned paths |
| P1 | Закрепить `xfail(strict=True, raises=TypedDefect)` для conditional defects | Typed defect = XFAIL, unrelated assertion = FAIL, fixed path = strict XPASS |
| P1 | Выполнить минимум два реальных post-deploy Targeted Feature QA run в shadow и провести review violations | Runtime manifests проходят state/readiness gates; нарушения классифицированы; human decision не подменён |
| P2 | Повторно оценить `prod-stage-test-model-bootstrap.md` после стабилизации lifecycle model | Повторный `prod_regression` безопасен, skip debt разобран, release conversion выполнен |
| P2 | Описать reusable SVG/color probe pattern | Следующая задача использует test ids/debug read-back либо явно остаётся temporary/manual-only |
| P2 | Описать DevTools/QA-oracle для canvas-resize | Следующая задача сравнивает geometry/crop до и после resize без координатного угадывания |

## Deferred

| Item | Reason | Revisit trigger |
| --- | --- | --- |
| Перевод `prod-stage-test-model-bootstrap.md` в runbook-only | Модель имеет `prod_safe=false` и открытый skip debt | Успешный controlled regression и первый release conversion |
| Скрипт автоматического обновления summary | Пока достаточно Markdown-contract | Ручное обновление summary начинает систематически пропускаться |

## How To Use

1. Открыть этот файл перед оптимизацией agents/prompts/skills.
2. Выбрать observation или proposal из backlog.
3. После решения удалить закрытую строку; историю смотреть через git.
4. В summary оставлять только открытые, активные и отложенные пункты.

## Required Update Format

```text
date:
observation:
evidence:
candidate_owner: prompt | role | skill | policy | memory | none
status: open | accepted for implementation | in-progress | deferred
```

## Observations 2026-09-18 (QA-прогон 28692, 28614)

```text
date: 2026-09-18
observation: Для discovery UI-путей использовался grep/find вместо Сократа. Семантический поиск по UI-флоу не находил нужные компоненты дважды подряд (возвращал chart/localization), а точечный symbol-поиск по имени (`codebase_symbols query=Font`) нашёл нужный компонент сразу, `codebase_symbol` дал callers и цепочку.
evidence: поиск "настройки стиля текстовых блоков загрузить шрифт" -> нерелевантные результаты; `codebase_symbols query=Font` -> CustomFontHandler; session receipts 18.09.2026
candidate_owner: skill | policy
status: accepted for implementation
```

```text
date: 2026-09-18
observation: `APIClient.delete` не поддерживает тело запроса, хотя контракт `DELETE /api/v1/fonts/user` требует `{"ids": [...]}`; cleanup в тесте вынужденно использует приватный `_request`.
evidence: tests/ui/test_editor_custom_fonts_28692.py, fixture custom_font_presentation; clients/api_client.py:89
candidate_owner: skill (slider-api-testing)
status: open
```

## Observations 2026-09-19 (ретроспектива Сократ-first, владелец: жёсткое требование)

```text
date: 2026-09-19
observation: Несмотря на context gate, сессия выполняла discovery преимущественно прямым доступом к диску (grep/read/ls): оценка по журналам — ~85-90% поисковых операций мимо Сократа (10-15 вызовов против десятков диск-операций). Паттерн: «одно действие — один точный результат» вытеснял семантический поиск; правило существовало только текстом в AGENTS.md без механики принуждения. Контрпример из этой же сессии: сценарий Business/Free — grep дал 12 строк шума по слову «бизнес», Сократ одним вызовом вернул BE-T10 документ (score 0.75) с полным контекстом; symbol SubscriptionPayment сразу дал db_tables.py:399 и callers.
evidence: session receipts 19.09.2026; AGENTS.md rule tightened same day
candidate_owner: policy
status: accepted for implementation
```

## Observations 2026-09-20 (повтор Сократ-first в другой модели — дефект подтверждался)

```text
date: 2026-09-20
observation: Повтор задокументированного дефекта в сессии другой модели (не Codex) уже после создания навыка graphify-first: на инспекционный вопрос о структуре репозитория (agents vs .agents, .codex/.claude, разброс скиллов) выполнено ~10 диск-операций (ls/find/diff/чтения tracked-файлов) и 0 вызовов Graphify до прямого вопроса пользователя. Повторная проверка через Graphify показала, что почти все факты были в индексированном слое: codebase_context вернул артефакт slider-ai-agent-layer (структура skills), docs/slider-ai/slider-autotests/qa/codex-skill-router.md полностью документирует .codex/hooks.json; вне индекса остались только git-метаданные и пустые точки-каталоги (разрешённый fallback). Корневая причина: единственная автоматическая подсказка always — Codex hook (codex-skill-router.js); другие клиенты hook не исполняют, и для них принуждение остаётся только текстовым (AGENTS.md), что обе модели уже дважды не удержало. Инспекционные/разъяснительные вопросы без «задачи» субъективно не считаются триггером context gate — это ошибка интерпретации, а не пробел правила.
evidence: session receipts 20.09.2026 (0 MCP-вызовов до эскалации; затем 3 вызова вернули те же факты); current file: agents vs .agents investigation turn
candidate_owner: policy | skill (graphify-first)
status: in-progress — требуется механика принуждения для не-Codex клиентов и явное правило «инспекционные вопросы = тоже Сократ-first»
```

## Observations 2026-09-23 (QA-прогон 28746)

```text
date: 2026-09-23
observation: Создан машинночитаемый реестр подтверждённых постоянных QA-презентаций и шаблонов, но ранее подготовленный пул объектов ещё не инвентаризирован полностью. Неизвестные ID нельзя восстанавливать догадкой; найденные через read-only поиск dev/olddev объекты добавляются в реестр после проверки владельца и назначения.
evidence: slider-autotests/config/qa_fixture_registry.yaml; сценарии переносимости кастомных шрифтов задачи 28746
candidate_owner: skill (slider-ui-testing) | test data
status: in-progress
```

## Observations 2026-09-28 (QA-прогон 7 задач; intake 28596/28728)

```text
date: 2026-09-28
observation: Тестовые данные для генеративных задач быстрее брать из БД старда: найти презентации нужной структуры по JSON (api_rest), взять их web_id и скопировать в тестовый аккаунт через POST /api/v1/presentation/copy (SECRET_GET_PRESENTATION), вместо ручной сборки фикстур.
evidence: одобрение владельца 28.09.2026; tests/test_presentation_copy.py (контракт копирования)
candidate_owner: skill (slider-qa-loop, test data preparation)
status: open — приёмка «БД → web_id → copy» как штатный способ подготовки фикстур
```

## Observations 2026-09-24 (ретроспектива циклов с 17.09.2026)

```text
date: 2026-09-24
observation: Перед выводом об отсутствии средств автоматизации нужно проверить специализированные тестовые репозитории и существующие product-specific oracles. В задаче 28680 вывод о невозможности автоматизации диаграмм был опровергнут покрытием charts-autotests.
evidence: current-thread QA cycle 28680; .reports/slider-qa-task-state/28680.json; slider-autotests@0301659
candidate_owner: policy | skill (context-engineering, qa-test-coverage-analyzer)
status: open — recurrence_key inspect-specialized-test-repositories-before-coverage-gap, occurrence_count 1
```

```text
date: 2026-09-24
observation: При изменении API сначала нужно сопоставить существующие тесты с новым контрактом и мигрировать пригодное покрытие; создание параллельного набора до этой проверки приводит к дублированию и пропуску уже известных сценариев. В задаче 28746 старые тесты шрифтов не использовались до прямого указания владельца.
evidence: current-thread QA cycle 28746; .reports/qa-task-states/28746-rerun.json; slider-autotests@dd1f4eb
candidate_owner: skill (slider-api-testing, slider-test-design)
status: open — recurrence_key reconcile-existing-tests-with-new-api-before-new-coverage, occurrence_count 1
```

## Observations 2026-09-30 (QA-прогон 28430)
```text
date: 2026-09-30
observation: Локальный обязательный source guard за сессию многократно (не менее восьми раз) блокировал разрешённые и непоисковые операции: чтение ignored `.reports/.../28430.json`, git-команды (`fetch`, `ls-remote`, `push`), `ls` каталога проекта, запуск `node scripts/finalize-control-plane-change.mjs`, `scripts/resolve-slider-autotests-path.sh`, точечный `grep` по scripts. Каждое срабатывание требует «codebase_search с projectPath» и повтора, а на первом обращении иногда показывает ложное «исчерпаны три точечных прямых вызова».
evidence: session receipts 30.09.2026 (восемь блоков; восстановление — codebase_search тем же projectPath, затем повтор команды; счёт приведён как «не менее», чтобы не устаревать)
candidate_owner: environment_local (ENVIRONMENT.md) | skill (graphify-first)
recurrence_key: source-guard-blocks-allowed-fallback-reads
classification: environment_local
status: реализовано в `a63dc9d` — плагин разбирает команду по сегментам: git-метаданные (кроме `git grep`), фильтры конвейера (`| head`, `| tail`, `| wc`), `sed -i` и операнды вне корней/в ignored-путях больше не блокируются и не тратят бюджет трёх точечных чтений. Эффект проверяется в новом сеансе OpenCode (плагин грузится при старте клиента); контракт — `scripts/tests/test-opencode-v2-plugins.mjs`, запись в `ENVIRONMENT.md`; плагин и его тест удалены 28.10.2026 при переходе на graphify-first.
```

## Observations 2026-10-01 (QA-прогон 28746, окно testing)

```text
date: 2026-10-01
observation: Наблюдение, которое воспроизводится нестабильно (падает и проходит на одной и той же сборке), нельзя сразу регистрировать как подтверждённый дефект, known_issues или xfail: до регистрации нужны стабильный критерий воспроизведения и triage «состояние/окружение vs дефект». Иначе в отчёт попадает ложный подтверждённый дефект и вопрос владельца «разработчик же исправил?».
evidence: QA-прогон 28746 (материал очищен после приёмки); запись known_issues была снята; обратная связь пользователя 2026-09-30
candidate_owner: skill (slider-test-design) | policy (known_issues registration)
recurrence_key: state-dependent-observation-registered-as-confirmed-defect
classification: process_rule
status: open
```

```text
date: 2026-10-01
observation: Новый набор тестовых данных доставляется только вместе с собственным гейтом: проверка сигнатур/расширений/структуры, обязательные негативные образцы и подтверждение, что образцы реально принимаются API. Набор без гейта может оказаться нерабочим — пользователь получил 400 на все файлы.
evidence: framework_tests/test_font_fixture_set.py; data/fonts/README.md; обратная связь пользователя 2026-09-30
candidate_owner: policy (test-case-contract, test data) | skill (slider-ui-testing)
recurrence_key: test-data-set-requires-own-validation-gate
classification: process_rule
status: open
```

```text
date: 2026-10-01
observation: Нельзя объявлять шаг завершённым по хвосту вывода цепочки команд: ненулевой код pre-commit hook был скрыт фильтром, коммит не создавался, а отчёт уже сообщил об успехе. Успех подтверждается явной проверкой exit code, HEAD и git status, а не текстом из tail.
evidence: три повтора `git commit --no-edit` без смены HEAD (2026-09-30); scripts/hooks/pre-commit.sh (`set -e`)
candidate_owner: skill (slider-qa-loop) | process
recurrence_key: chained-shell-command-masked-failed-commit
classification: process_rule
status: open
```

```text
date: 2026-10-01
observation: Для доставки в main только данных или узкой правки не переносить целиком коммит ветки: вместе с данными приходят task-only тесты и незарегистрированные узлы, и collect-гейт падает. Правильно — минимальная правка в main тем же смыслом, а ветка остаётся для тестов. Незавершённый cherry-pick нельзя оставлять на паузе.
evidence: cherry-pick 97428d2 → unclassified узлы, abort; итог slider-autotests main fdfe495
candidate_owner: skill (slider-qa-loop) | policy (delivery)
recurrence_key: data-only-delivery-by-minimal-main-edit
classification: process_rule
status: open
```

```text
date: 2026-10-01
observation: UI-сценарии генерации презентации из шаблона («Создать с ИИ») требуют отдельного адресного разбора канала: iframe create_ai не открывается штатно, прогон уходит в SKIP AI_TRANSPORT_UNAVAILABLE. До разбора такие сценарии не входят в обязательный объём, а требование «шрифт в шаблоне → генерация» покрывается API-уровнем.
evidence: tests/ui/test_editor_generation_custom_font.py (SKIP); ENVIRONMENT.md
candidate_owner: environment_local (ENVIRONMENT.md)
recurrence_key: ai-generation-iframe-channel-unavailable
classification: environment_local
status: open
```

```text
date: 2026-10-01
observation: Ссылки реестра фикстур на тестовые файлы должны проверяться гейтом: реестр ссылался на несуществующий файл переносимости, то есть evidence-ссылка могла быть мёртвой.
evidence: slider-autotests config/qa_fixture_registry.yaml; tests/ui (файла нет)
candidate_owner: policy (fixture registry gate)
recurrence_key: fixture-registry-dead-test-reference
classification: process_rule
status: open
```

## Observations 2026-10-21 (skill review после длинной сессии Codex)

```text
date: 2026-10-21
observation: Оркестратор останавливался после промежуточного отчёта, хотя очередь разрешённых задач ещё не была закрыта. Правило продолжения существовало в AGENTS, но не было продублировано в OpenCode entrypoint, поэтому клиент возвращал управление пользователю раньше terminal состояния очереди.
evidence: сессия Codex 09–21.10.2026, два явных указания пользователя продолжить работу после отчёта; agents/slider-ai-qa/prompts/opencode-qa-entry.md, раздел «Очередь и остановка»
candidate_owner: prompt (opencode-qa-entry)
recurrence_key: stop-after-intermediate-report
classification: process_rule
status: in-progress — правило внесено; проверить на следующем OpenCode-запуске с очередью из двух и более задач
```

```text
date: 2026-10-21
observation: Итоговый FAIL был объявлен до завершения согласованного объёма проверок, после чего пользователь потребовал продолжить testing до вердикта. Частичный прогон и первое падение не должны завершать задачу.
evidence: сессия Codex 21.10.2026, задача 28912; agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md, раздел «Вердикт»
candidate_owner: skill (slider-qa-loop)
recurrence_key: premature-product-verdict
classification: process_rule
status: in-progress — правило внесено; проверить на задаче с многопаговым объёмом и промежуточным падением
```

```text
date: 2026-10-21
observation: Смена версии olddev во время прогона была замечена поздно, результаты пришлось исключить. Контроль SHA должен быть preflight-условием и периодической проверкой во время длительного UI-прогона, а не только записью в handoff.
evidence: сессия Codex 21.10.2026, задача 28912, смена stage во время testing; agents/slider-ai-qa/skills/browser-runtime-evidence/SKILL.md, раздел «Версия стенда»
candidate_owner: skill (browser-runtime-evidence)
recurrence_key: runtime-sha-drift-during-run
classification: process_rule
status: in-progress — правило внесено; проверить на следующем длительном Chrome/Яндекс-прогоне
```

```text
date: 2026-10-21
observation: Полный прогон модуля длиной 15,5 минуты отработал на session-scoped токене с TTL около 15 минут: следующие сценарии получили 401 на setup/cleanup, что выглядело как продуктовые сбои. Длинный прогон нужно дробить и обновлять токен, а 401 классифицировать как INFRASTRUCTURE.
evidence: сессия opencode 21.10.2026, задача 28912, полный rerun модуля (14 узлов, 15,5 мин); agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md, Фаза 3, пункт 13
candidate_owner: skill (slider-qa-loop)
recurrence_key: long-run-session-token-expiry
classification: process_rule
status: in-progress — правило внесено; проверить на следующем прогоне длиннее 15 минут
```

```text
date: 2026-10-21
observation: Для stage-автодеплоя редактора нет build id, поэтому подтверждением версии служит только runtime-маркер бандла. Без фиксации маркера в отчёте о доставке и в state приёмка и stage-регрессия не могут доказать, на какой версии выполнены сценарии.
evidence: сессия opencode 21.10.2026, задача 28912, stage-smoke на 1e56658b; agents/slider-ai-qa/skills/browser-runtime-evidence/SKILL.md, раздел «Версия стенда»
candidate_owner: skill (browser-runtime-evidence)
recurrence_key: runtime-marker-missing-in-delivery-report
classification: process_rule
status: in-progress — правило внесено; проверить на следующей stage-регрессии с авто-деплоем
```

## Observations 2026-10-30 (закрытие срочной задачи: предусловие активного окна)

```text
date: 2026-10-30
observation: Длительный runtime-прогон шёл в headless-окне при неявном предусловии активного окна; систематические аномалии едва не дали ложный итоговый FAIL, отозванный после уточнения владельца, и не подтвердились при ручной проверке в предписанной среде. Правило внесено в slider-ui-testing (раздел «Предусловия среды длительных прогонов») и в QA memory; формулировка task-neutral.
evidence: одобрение пользователя 2026-10-30 (доставка skill + memory одним change); proposal из .reports/skill-review/ удалён после переноса
candidate_owner: skill (slider-ui-testing) | memory
recurrence_key: env-preconditions-for-runtime-runs
classification: process_rule
status: in-progress — правило внесено; проверить на следующем длительном UI-прогоне (видимое окно, фиксация среды в evidence, candidates при нарушении)
```

## Observations 2026-10-30 (white-box обязателен всегда; e2e-mcp задействовать максимально)

```text
date: 2026-10-30
observation: Владельцу приходилось явно напоминать о технике white-box при тест-дизайне: таблица «Выбор техники» slider-test-design не содержала structural-строки, Graphify подавался как gate свежести, а не источник проверок, и в практике не было отображения «элемент кода → проверка». Директива владельца: полный доступ к исходникам, БД и Elastic QA делает white-box обязательным всегда и по максимуму; инструмент исследования e2e-mcp задействовать максимально. Правила заменены (не исключение сверху): white-box-testing-practice (обязательность, каналы, таблица «Структура кода → проверки», Copeland), строки в таблице «Выбор техники», секции короткого цикла в 6 файлах, зеркала парно.
evidence: жалоба и директива пользователя 2026-10-30 (session opencode); до правки секции содержали «техники и инструменты выбираются по риску», противоречащее директиве
candidate_owner: skill (slider-test-design, slider-qa-loop) | references (white-box-testing-practice)
recurrence_key: white-box-always-mandatory
classification: process_rule
status: in-progress — правила внесены; validation: следующая QA-задача применяет white-box без напоминания (Graphify → структурные проверки → e2e MCP/БД/Elastic QA в evidence), после неё закрыть observation
```

## Observations 2026-10-30 (async-first: асинхронный запуск и выполнение всех тестов)

```text
date: 2026-10-30
observation: Suite slider-autotests полностью синхронен (1961 sync / 0 async тестов, нет pytest-asyncio и AsyncAPIClient, layer runner запрещает xdist, session-scoped auth — блокер), а скиллы описывали асинхронность советом, не требованием; docs/dev_guide/writing_tests.md молчал. Директива владельца: все тесты должны запускаться и выполняться асинхронно (по возможности), сценарии проектируются сразу так. Решение владельца: обе составляющие (asyncio-код + xdist-параллелизм), UI — изоляция+xdist на sync playwright, первый заход — правила+инфраструктура+пилот.
evidence: аудит сессии opencode 2026-10-30: grep 0 async / 1961 sync; SDET_REVIEW.md (High: function-scoped auth), docs/analysis/IMPROVEMENT_PLAN.md, scripts/run_test_layer.py запрет xdist; выбор подтверждён ответами владельца
candidate_owner: skill (slider-api-testing, slider-ui-testing, slider-test-design) | slider-autotests (infra)
recurrence_key: async-first-test-suite
classification: process_rule
status: in-progress — правила внесены (скиллы, QUICK_START, AGENTS.md; control-plane 5bfdda94); инфраструктура доставлена в slider-autotests main (3894133: pytest-asyncio, AsyncAPIClient, async-фикстура, --parallel N; 30607b8: 4 PPTX-модуля async, sync polling удалён, unit-контракт 15 тестов; b749adf: AST-контракт против подмены sync-клиента в async-тестах). Пилот выполнен в составе задачи 29024 (2026-11-02): async polling и конверсия на живом olddev подтверждены (`--parallel 2` → 3 passed за 24.40 с), конкурентный тест заблокирован внешним rate limit стенда (429 — skip не подменён успехом). Полное закрытие требует конкурентного прогона без skip после cooldown
```

## Observations 2026-11-09 (stage-регресс 27728: приёмка с отложенным дефектом)

```text
date: 2026-11-09
observation: При сбоях инструментов (TypeError Playwright wait_for_function, таймауты загрузки) агент дважды объявлял этап BLOCKED вместо восстановления сценария, останавливая регресс; пользователь явно возразил («в регрессе сбои работы инструментов — требуется что-то сделать»). Правило recovery уже существует (одна recovery на root cause), но применялось только к продукту, а не к инструментальным сбоям самого прогона.
evidence: задача 27728, stage-регресс 2026-11-09; stage-critical-extra.json, stage-critical-recovery.json (удалены по lifecycle; история в slider-context revisions 213–214); возражение пользователя зафиксировано в сессии
candidate_owner: skill (slider-qa-loop)
recurrence_key: premature-blocked-on-tool-failure
classification: process_rule
status: in-progress — поведение исправлено в той же сессии (повтор с DOMContentLoaded вместо load); правило в skills не менялось, проверить на следующем прогоне со сбоем инструмента
```

```text
date: 2026-11-09
observation: Ожидание немедленного события сохранения (mode:set) ошибочно трактовалось как возможная потеря данных. Владелец уточнил контракт: автосейв запускается в течение ~6 секунд либо по триггерам — экспорт и выход на Дашборд (кнопка «Назад»). Правило внесено в slider-test-design (раздел «Проверка сохранения Редактора»).
evidence: задача 27728, уточнение владельца 2026-11-09; stage-critical-diagnostic.json, stage-critical-headed.json (retained для 29040)
candidate_owner: skill (slider-test-design)
recurrence_key: editor-autosave-contract-in-persistence-checks
classification: process_rule
status: in-progress — правило внесено парно с зеркалом; применить на следующем UI-сценарии с проверкой сохранения
```

```text
date: 2026-11-09
observation: При проверке нетабличной генерации совпадение искомого текста в body.innerText было ложным: текст оставался в поле ввода промпта, а слайд не был создан. Контент сгенерированного слайда нужно проверять по элементам слайда (canvas/aria snapshot items), а не по всему body. Правило внесено в slider-test-design вместе с autosave-контрактом.
evidence: задача 27728; stage-nontable.json, stage-nontable-reproduced.json (retained для 29040)
candidate_owner: skill (slider-test-design, browser-runtime-evidence)
recurrence_key: body-innertext-false-match-on-prompt-field
classification: process_rule
status: in-progress — правило внесено в slider-test-design; кандидат на дублирование в browser-runtime-evidence при следующем batch review
```

## Observations 2026-10-30 (расхождение правил: номер карточки в @allure.story)

```text
date: 2026-10-30
observation: Формулировка control-plane (AGENTS.md: «номер карточки живёт в issue_id правила слоя, @allure.story/docstring и тест-кейсе») разрешает номер в @allure.story, но фактический гейт slider-autotests (scripts/regression_neutrality.py) запрещает «задача-центричные» формы: ALLURE_TASK_IDENTITY_PATTERN (task-NNN, QA-NNN, MAN-NNN, AC-NNNNN-NN) и BARE_TASK_ID_POSITION_PATTERN ((?<!\d)\d{5,}(?=\s*(?::|$))) — то есть «29024: текст» = нарушение, а форма «BUG-NN» разрешена. Расхождение всплыло на реальной задаче 29024: 12 нарушений у новых @allure.story с префиксом номера; пришлось править тесты вместо правила.
evidence: сессия opencode 2026-10-30, задача 29024 (сессия ses_e743721aeffeUy2tENTOsOEyon); разбор scripts/regression_neutrality.py в slider-autotests main; в main остаются 3 @allure.story с номером в форме «28836 diagnostics: ...» — форма формально не матчится, но по смыслу номер не нужен
candidate_owner: docs (AGENTS.md) | slider-autotests (scripts/regression_neutrality.py)
recurrence_key: task-id-in-allure-story-vs-gate
classification: rule_conflict
status: open — источник истины для кода — гейт slider-autotests (номер карточки живёт в issue_id слоя); требуется решение владельца: уточнить формулировку AGENTS.md и/или починить существующие «28836 diagnostics: ...» в main
```

```text
date: 2026-11-27
observation: В задаче 29276 первые часы ушли на helper contracts, запуск, stage binding, brand seam и quality gate; первый продуктовый сигнал и human-confirmed Яндекс-дефект не были превращены в срочный verdict. Пользователь оценил результат как 0% результативности.
evidence: задача 29276, финальный Controller-отчёт .reports/qa-29276/controller-final-20261127.md; ретроспектива и одобренный план исправлений в текущей сессии OpenCode
candidate_owner: skill (slider-qa-loop) + docs (AGENTS.md, agent-evidence-contract.md, parallel-writers.md)
recurrence_key: infrastructure-before-product-signal
classification: process_rule
status: in-progress — правила product signal first, time-box 2 попытки/30 минут, human-confirmation oracle, verdict-first interim report и одноуровневый delegation внесены парно в slider-qa-loop; проверить на следующей реальной QA-задаче
```

```text
date: 2026-11-27
observation: Широкие AC/NFR раскрывались по ходу runtime; промежуточные результаты и локальные harness-блокеры приводили к остановке при доступных независимых проверках. Цитата одной части ТЗ была ошибочно принята за сокращение scope. Слабые положительные предпосылки и длинные связанные тесты увеличивали число повторов.
evidence: принятая пользователем ретроспектива 28800; slider-context revisions 2520, 2579, 2737–2740; пользователь одобрил точечные изменения процесса и проверки
candidate_owner: skill (slider-test-design, slider-qa-loop) + scripts (slider_context_completion_review.py)
recurrence_key: premature-stage-stop-with-independent-work
classification: process_rule
status: implemented — конечный перечень широких AC, явный scope diff, положительные предпосылки, независимые проверки; contract_version 3 на stop/complete требует completion_review. Механические случаи проверяются регрессией; семантическая полнота полного ТЗ требует review. Проверить поведение на следующей разрешённой QA-задаче.
```
