# Внедрение эффективного QA-цикла

Владелец: пользователь; исполнитель: текущий Codex либо OpenCode.
Статус: ACTIVE. Основание: одобренный план сравнения Slider с АУСН.
Этот operational checkpoint хранит только незавершённую работу. После выпуска
полезные решения остаются в contracts, временный checkpoint удаляется.

## Требования и границы

Один запуск завершает разрешённый этап: анализ, сценарии, исполняемое покрытие,
прогон, находки, ретест и возврат принятого знания в `slider-qa-docs`.
Карточка и весь чат Битрикс со скриншотами/видео — основные источники;
Figma и Яндекс Вики используются при наличии. Принятая QA-база, исходники
сервисов через Graphify, корпоративный GitLab MCP и read-only БД дополняют
контекст. Реализация не заменяет согласованный expected result.

Codex/OpenCode используют общий контракт и переносимый checkpoint; различия
MCP решаются адаптерами каналов. Лишние навыки сначала отключаются и
архивируются вне discovery roots, удаляются позднее после пилотов.
Регулярный промпт АУСН адаптируется без зависимости от Jira/Zephyr/Atlassian.

Сохраняются три явных запуска, read-only product repos, frozen SHA,
отдельное разрешение deploy, пользовательский stage merge и отдельные
verdict/acceptance/delivery. Реальные пилоты используют подтверждённый candidate;
изменение процесса само по себе не разрешает product deploy.

## Исходные измерения P0

Проверены 10 сохранённых task states разных версий: 28224, 28430, 28438,
28444, 28560, 28566, 28614, 28680, 28692, 28750. Это локальные исторические
срезы, не свежая проверка продукта. В них 6 PASS, 1 FAIL, 3 BLOCKED.
Счётчик статусов не является метрикой обнаружения дефектов.
28614: PASS содержит непроверенный реальный путь отклонения промпта;
28750: разрыв между API success и повторным чтением остановил вывод.
Ревью: исключить PASS, если обязательный oracle не выполнен; различать
частичный результат и приёмку пользователем.

Активное время, время первого runtime и число вмешательств не имеют полного
сопоставимого baseline: UNKNOWN. Пропуски известны из ретроспективы 27696,
но знаменатель независимой ручной проверки отсутствует: UNKNOWN.
Цель улучшения на 30% остаётся гипотезой до измеренных сопоставимых задач.
Ретроспектива P0: исторические состояния полезны для контрпримеров, недостаточны
для причинного сравнения эффективности. Добавить измерения в новые пилоты.

## Очередь и критерии

| Этап | Состояние | Проверка завершения |
|---|---|---|
| P0 baseline | PARTIAL | Исторические контрпримеры собраны; свежие измерения в P9 |
| P1 зависимости правил | COMPLETE | Реестр всех навыков, потребителей, замены и проверки |
| P2 ядро/архив | COMPLETE | Scope refresh согласован; активные ссылки на архив отсутствуют |
| P3 клиенты | CONTRACT_READY | Capability preflight и hash-bound handoff не требуют одного клиента |
| P4 intake | CONTRACT_READY | Содержание media и conflicts попадают в сценарии; optional sources scoped |
| P5 дизайн/runtime | CONTRACT_READY | Geometry, persistence, async представлены независимыми oracle |
| P6 БД/browser | AUDITED | Проверены фактические callers и bounded DB observation; gaps честны |
| P7 tests/qa-docs | PILOT_PENDING | requirement→case→test→run→finding→retest и docs sync |
| P8 промпт | IMPLEMENTED | Один канонический вход, adapters не дублируют правила |
| P9 пилоты | WAITING_CANDIDATE | Реальный цикл каждым клиентом, handoff, независимая проверка |
| P10 удаление | DEFERRED | Только после пилотов и проверки отсутствия уникальной полезной работы |

После каждой партии: анализ diff, релевантные checks, ревью контрпримеров,
ретроспектива, исправление обнаруженного drift, finalizer, commit/push и remote SHA.
Данные продукта и raw evidence остаются в ignored `.reports/`.
Неизвестные показатели не заменяются нулями; blocked проверки не становятся PASS.

## Context gate реализации

Control plane исходный SHA: `038d0c638c24d139185a816c82036d8b2049a331`.
Channel: `codebase_context_search` с штатной stale detection; source search
дал указатели на manifest, validator и discovery sync. `codebase_impact` по
prompt checker вернул 0 связей: это ограничение graph, не отсутствие CLI callers.
Callers/checks подтверждены codemap и точечным поиском exact identifiers.
Codemap source commit был stale, все три артефакта восстановлены генератором.
Продуктовые checkout и индексы на этом этапе не изменяются.

artifact_cleanup: checkpoint ACTIVE до завершения очереди; исходный ignored
proposal удалён после переноса решений; архив имеет отдельный replacement map.

## Ревью P1/P2 и следующий инкремент

Полный реестр 27 исходных навыков: [владение](skill-ownership.md).
Два legacy браузерных входа объединены в reference и архивированы; активных
навыков 25. Остальные специализированные входы сохраняются по применимости,
не объявляются бесполезными без consumer evidence. Manifest и mirror gates PASS.
Scope refresh согласован с qa-loop; independent сценарии продолжаются при
blocker одной зависимости. Regression проверяет обе ошибки и retired consumers.
Ретроспектива: простое удаление mirror не выключает canonical discovery;
архивировать нужно оба маршрута вместе с manifest/roles/router. Найденные
ссылки исправлены до delivery. P3/P4 проверят client/semantic completeness.

## Ревью P3–P8 и корректировка очереди

[Регулярный контракт](../../agents/slider-ai-qa/references/regular-task-contract.md)
подключён к активному full-cycle/qa-loop; [промпт](regular-qa-prompt.md) адаптирован.
CLI `--regular` запрещает обход profile; исторические состояния не мигрируются
задним числом. 65 target tests PASS, включая media provenance, HTTP 200 вместо UI,
stale basis и обязательный BLOCKED scenario. Client policy и OpenCode вход
исправлены: existing developer branch, capability вместо IAB monopoly.

Ревью нашло критическое правило: source объявлялся истиной, баг разрешался
только с 4xx/5xx. Исправлены AGENTS и оба канонических skills, зеркала синхронны.
Regression защищает функциональные находки при HTTP 200. Старые product findings
не переписывались: их пересмотр требует точного candidate и retest.

P6: индекс autotests возобновлён и завершён, watcher active; SHA
`86cf81ac2e15f7fae3d977db7757e0ec29d8c12f`, clean. DBClient graph: settings,
conftest, DB smoke, UI persistence oracle и framework guards. Подключение
PostgreSQL проверено фактически: CONNECTED_READ_ONLY, session readonly=true;
identity получена без вывода значений. БД не используется как writer.
Профили ограничены health/account/presentation fingerprints; digest не доказывает
семантику. Расширять SQL shapes без выбранного сценария преждевременно.

Ретроспектива P3: client-neutral declaration содержала IAB-only и собственную
product-ветку в OpenCode примере — исправлено. P4: download receipt недостаточен,
source_review теперь проверяет requirement provenance. P5: aggregate PASS мог
сосуществовать с mandatory gap — regular gate это запрещает. P6: incomplete
index восстановлен без rebuild/delete; credentials действительно рабочие.
P7: принятое знание и coverage публикуются по существующим ownership gates
после реального acceptance; фиктивные кейсы/прогоны в qa-docs не добавляются.
P8: новый промпт ссылается на один процесс, не создаёт второй цикл.

Следующий trigger P9: выбранные Bitrix задачи + подтверждённый подходящий deploy.
Пользователю направлен запрос кандидатов UI geometry/persistence/async. Пока
контрактные проверки не означают operational acceptance клиента или ускорение.
P10 остаётся поздним удалением архива после P9. Исходный временный proposal
можно удалить после переноса требований и незавершённых пунктов в этот checkpoint.

## Завершающее ревью деклараций каналов

Manifest больше не объявляет Context7 обязательным для context задачи без
library changes и Figma MCP обязательным для корпоративного QA REST. Удалён
OpenCode-only compatibility marker Figma skill; оба клиента используют один
канон. Проверка DB guards: 8 PASS; локальный pytest cache вне writable root
не записался, на assertions это не повлияло. Autotests и qa-docs clean.
Ретроспектива: client neutrality должна проверяться также в frontmatter и
dependencies, а не только в prose. P9 остаётся единственным источником
operational acceptance и измеренного улучшения. Открытый пункт зарегистрирован
в current-summary; принятые исправления не остаются там историческими записями.

## Handoff текущей реализации

Control plane: main, verified этапы доставляются в корпоративный origin.
Autotests и qa-docs: clean, authored изменений нет. Product repos не менялись.
Исходный proposal удалён после переноса требований/очереди в active contracts
и этот operational checkpoint. Игнорируемый gate log удаляется после final PASS;
проектные секреты и raw DB/content не сохранены. Ретроспективы каждой партии
приведены выше; неисполненные operational проверки явно остаются в P9.

## Уточнение candidate в context-review

Требование пользователя: ветка и актуальный полный remote head SHA определяются
уже при сборе контекста, а не передаются пользователем заново в testing.
Regular gate проверяет provenance candidate, время проверки и WAITING_USER_CONFIRMATION;
готовность без candidate или с расходящимся SHA отклоняется. Подтверждение
сборки, успешный deploy и отдельный запуск testing остаются разными фактами.
Ревью/ретроспектива: прежний короткий prompt недостаточно явно требовал branch/SHA;
исправлен его канонический источник presets и active contracts.
Проверка: 58 task-state tests PASS, включая отсутствие candidate, mismatch SHA
и преждевременное объявление DEPLOYED. artifact_cleanup: новых временных
артефактов нет; этот checkpoint остаётся active для ожидающих P9 пилотов.

Ревью финализации обнаружило воспроизводимый AGENT DOCGRAPH STALE после
правки launch presets: guide генерировался после карты его содержимого.
Порядок исправлен: guide → agent-flow → docgraph → основная codemap.
Контрактный тест проверяет включение новой версии guide за один проход;
штатный finalizer подтверждает исправление на реальной правке presets.
