# Локальный Graphify MCP

## Навык для всех моделей и схема хранения

Единый навык — `agents/slider-ai-qa/skills/graphify-first/SKILL.md`;
discovery-зеркало — `.agents/skills/graphify-first/`. Его читают Codex и
OpenCode независимо от выбранной модели. Роутер рекомендует Graphify первым.
Основной source-маршрут — `graphify-first`; его отсутствие не блокирует обычный QA.

Для этого workspace выбрано **центральное хранилище отдельных графов**:

| Вариант | Последствия для проекта | Решение |
| --- | --- | --- |
| Граф в каждом исходном checkout | Запись в read-only product repos; отдельные настройки и кэш каждого worktree; сложнее cleanup | Не использовать по умолчанию |
| Один объединённый граф всех репозиториев | Смешение SHA, непроверенные cross-repo связи, крупная загрузка и пересборка | Не использовать |
| Отдельный граф каждого repo в control-plane + реестр | Исходники только читаются; общее управление и выбор графа; раздельные SHA/receipt | Текущий основной вариант |

Централизация относится к артефактам на **одном ПК**, а не к облачному
хранилищу или общему графу для разных веток и машин. При переносе клона графы
пересоздаются из исходников; абсолютные пути реестра не копируются на другой ПК.

### Что оптимизировать

Уже действует: обновление выбранного repo, AST-cache, два worker,
ограничение дополнительных MCP contexts, отключённый query-log, отдельный
граф документов и размещение всех результатов вне product repos.

Следующие улучшения, по приоритету:

1. **Достоверная freshness — реализовано.** Receipt содержит `source_fingerprint`
   (`sha256-git-visible-v1`): SHA-256 путей и хешей содержимого tracked/untracked
   файлов, версии Graphify и исключений extractor. Он сверяется до/после сборки
   и при `--check`, независимо от HEAD, размера, mtime и Git status. Старый
   receipt без fingerprint требует однократного scoped `--refresh`.
   Scope консервативный: все Git-visible файлы, включая исключённые extractor;
   изменение такого файла может потребовать лишний refresh. Ignored-кэш не
   учитывается. Symlink/submodule-входы явно блокируются, пока их scope не задан;
   целевые данные за пределами checkout не читаются. Это не атомарный snapshot
   файловой системы и не доказательство полноты извлечения связей.
2. **Один писатель индекса — реализовано.** Весь refresh одного repo, включая
   `.build`, публикацию графа и receipt, защищён `.refresh.lock` в каталоге
   его центрального индекса. Второй процесс получает `GRAPHIFY LOCKED` и exit 1,
   не запускает extractor и не заменяет receipt владельца на BLOCKED.
   Разные repo могут обновляться параллельно. Registry защищён отдельным
   `registry.json.lock`: короткое ожидание до 5 секунд, перечитывание актуальных
   записей внутри lock и атомарная замена файла. Чужие записи сохраняются.
3. **Меньше лишних данных.** Проверить фактические input manifests и исключить
   generated codemap/build/vendor/runtime/evidence из AST и Markdown одинаково.
   Не выключать полезные docs лишь ради размера; source/test pointers сохранить.
4. **Восстановить отдельные BLOCKED графы.** Разбирать build.log и причину
   конкретного repo, затем scoped refresh. Не считать весь workspace готовым
   по одному успешному control-plane probe.
5. **Эксплуатация.** Использовать один и тот же launcher в клиентах; после
   изменения `GRAPHIFY_OUT` переподключать старые MCP процессы. Общий HTTP
   процесс рассматривать только после измерения RSS и задержек двух stdio
   процессов; он добавляет владение, авторизацию и lifecycle.

Пункты 3–5 остаются дальнейшими работами; общий HTTP пока не реализован.
Для linked worktree control-plane используется отдельный source-bound слот:
`<repo>/worktrees/<хеш-реального-пути>/graphify-out/graph.json`. Общий checkout
определяется через Git common-dir; относительные пути декларации привязаны к
нему, абсолютные сохраняются. Symlink `.reports` не требуется. CLI и launcher
используют один resolver. Слот стабилен для рабочего дерева, но его SHA и
content fingerprint проверяются при каждом `--ensure`; граф другой ветки
никогда не доказывает свежесть текущей. Соседние product repos по-прежнему
разрешаются относительно общего checkout и остаются read-only.

Проверка навыка на реальном MCP (без вызова модели и API-ключей):
`node scripts/tests/eval-graphify-first.mjs`.
Результат — ignored `.reports/graphify/skill-evals.json`; это tool-evals,
а не независимая проверка поведения каждой модели.

### Проверка и восстановление блокировок

Lock содержит PID, hostname, случайный owner token и время запуска.
При штатном завершении, ошибке extractor или записи registry свой lock
освобождается через `finally`; при изменённом owner token чужой lock не удаляется.
При аварийном завершении процесса lock может остаться. По отсутствующему PID
он автоматически не снимается: дочерний extractor мог продолжить работу.
Это координация локальных клиентов на одном ПК, не распределённый сетевой lock.

При `GRAPHIFY LOCKED` прочитай указанный lock-файл и проверь, работает ли
владелец и его дочерние процессы. Если refresh активен — дождись завершения.
После подтверждения отсутствия и владельца, и extractor удали только указанный
lock-файл и повтори прежнюю команду scoped refresh; графы и registry не удаляй.
Не снимай lock по возрасту, чтобы обойти ожидание. Старые запущенные версии
launcher не соблюдают новый контракт: перед параллельной работой обнови все
локальные клиенты и дождись завершения прежних refresh.

Проверки конкурирующих процессов:
`node --test scripts/tests/test-graphify-locks.mjs scripts/tests/test-graphify-workspace.mjs`.
Они также входят в общий `scripts/check-agent-layer.sh`.

Для подготовки закреплён штатный Graphify 0.9.102: stdio-сервер запускается
клиентом при открытии доверенного проекта. Владелец локального подключения —
qa-pc. Декларация — `configs/mcp/graphify.json`, переносимый launcher —
`scripts/run-graphify-mcp.mjs`. Собственного MCP-сервера и внешней модели нет.

## Подготовка и подключение

На qa-mac Graphify установлен в проектную `.venv`. Launcher ищет executable в
проектной `.venv`, затем в `~/.local/bin`, затем в PATH. Явные локальные
переопределения: `GRAPHIFY_MCP_EXECUTABLE` и `GRAPHIFY_EXECUTABLE`.
На другой машине воспроизводимая установка через Python именно проектной
`.venv`: `.venv/bin/python -m pip install "graphifyy[mcp]==0.9.102"`;
на Windows — `.venv/Scripts/python.exe -m pip install "graphifyy[mcp]==0.9.102"`.
Без `.venv` Python/pip не запускать. Версия также объявлена в `requirements-tools.txt`.

Для обновления существующей установки сначала выполнить
`.venv/bin/python -m pip install --dry-run "graphifyy[mcp]==0.9.102"`,
затем ту же команду без `--dry-run` и `.venv/bin/python -m pip check`.
До замены сохранить прежний wheel командой
`.venv/bin/python -m pip download --no-deps --dest .reports/graphify-rollback "graphifyy==<прежняя-версия>"`.
Откат — установка сохранённого wheel через тот же Python с `--no-deps`,
возврат прежнего pin и scoped refresh затронутых графов. Если dry-run меняет
другие зависимости, одного wheel недостаточно: сначала подготовить их откат.
Это обновление пакета, не команда `graphify install`, которая меняет клиентские файлы.
Синхронно обновить pin в декларации и requirements; версия входит в fingerprint.
Инкрементальный build-кэш разделён по хешу версии и exclude-рецепта в
`.build/<recipe-hash>/`: новая версия не наследует результаты старого extractor.
При переходе со старого launcher, использовавшего общий `.build`, один раз
выполнить `node scripts/graphify-workspace.mjs --refresh <имя-репозитория>`
для нужных графов, даже если receipt уже показывает новую версию.
После обновления выполнить `--ensure` нужных репозиториев и smoke нового
stdio-процесса. Старые процессы MCP продолжают исполнять загруженный код:
их нужно штатно переподключить в клиенте. Обновление этого Mac не означает
обновления qa-pc или всех графов workspace.

Из корня проекта:

```text
node scripts/run-graphify-mcp.mjs --refresh
node scripts/run-graphify-mcp.mjs --check
node scripts/run-graphify-mcp.mjs --configure
```

`--refresh` обновляет только control-plane через `scripts/graphify-workspace.mjs`:
штатный `graphify extract --code-only --no-cluster` с двумя AST-worker и
локальный структурный индекс Markdown. Граф и кэш живут в ignored
`.reports/graphify/workspace/slider-web-control-plane/`. `--check` проверяет executable и структуру
графа; PASS не доказывает свежесть или полноту индекса.
`--configure` идемпотентно добавляет только секцию `mcp_servers.graphify` в
ignored `.codex/config.toml`, сохраняя остальные настройки. Глобальный
`~/.codex/config.toml` не изменяется. Для проверки конфигурации:
`codex mcp get graphify --json`.

OpenCode подключает тот же launcher из проектного `opencode.json`:
`mcp.graphify.command = ["node", "./scripts/run-graphify-mcp.mjs"]`,
`type: local`, `enabled: true`, `protocol: legacy`, timeout 30000 мс.
`protocol: legacy` обязателен: на зонд `server/discover` сервер Graphify
отвечает поддерживаемой версией `2026-07-28` и переключает соединение в
modern-эру, после чего классический `initialize` отклоняется, а
`tools/call` в modern-эре не отвечает. Классический handshake проверен
полностью: `initialize` → `tools/list` → `graph_stats`. При запуске
OpenCode из корня проекта сервер подключается автоматически; отдельная
команда `--configure` для OpenCode не нужна. Codex и OpenCode используют один код
launcher и единый набор графов, каждый клиент запускает свой stdio-процесс.
Контракт — [локальные MCP OpenCode](https://opencode.ai/docs/mcp-servers/).

После настройки требуется новый запуск проекта/переподключение MCP в клиенте:
изменение файла не добавляет tools в уже открытый чат автоматически.
Доверие проекту задаёт пользователь; launcher его не меняет.
Официальный контракт — [проектная конфигурация Codex](https://learn.chatgpt.com/docs/config-file/config-basic).

## Работа и ограничения

### Связанные репозитории

Список репозиториев задан в `configs/mcp/graphify.json`, корень исходников
по умолчанию — родительский каталог control-plane (`C:/home/qa/sliderCS`
на qa-pc). Включены control-plane, autotests, qa-docs, Editor, Flask,
dashboard, landing, web_search_yandex, pptx-converter-service и четыре внешние
библиотеки группы GitLab `libs`: `pptx-to-json`, `PptxGenJS`, `slider-uikit`,
`webmcp-chat-plugin`. Библиотеки клонируются рядом с control-plane под этими
точными именами (включая регистр `PptxGenJS`). Они доступны только для чтения
и получения актуальных обновлений: authored edits, собственные ветки, коммиты
и push в этих репозиториях запрещены. Перед обновлением проверяются clean-state,
remote и текущая upstream-ветка; допускается только fast-forward, без reset,
rebase или слияния локальных изменений. После обновления выполнить scoped
`node scripts/graphify-workspace.mjs --ensure <имя-библиотеки>` и запрос к графу;
индексы и receipts хранятся только в control-plane. Linked worktree самого
control-plane имеет отдельный слот в общем хранилище; runtime и локальные
данные не индексируются как отдельные проекты.

Назначение библиотек, точки входа и ограничения их применения в QA описаны
в [справочнике libs для Slider AI](slider-ai/libs-qa-reference.md).

```text
node scripts/graphify-workspace.mjs --refresh
node scripts/graphify-workspace.mjs --check
node scripts/graphify-workspace.mjs --refresh slider-autotests
node scripts/graphify-workspace.mjs --ensure slider-autotests
```

Для обычного source discovery используйте `--ensure <репозиторий>`. Команда
выполняет check → при stale/missing один refresh → повторный check. Без имени
репозитория она отказывается работать, чтобы не обновлять весь workspace.
Свежий граф не вызывает extractor. Сбой обновления или повторной проверки
возвращает exit 1 и `FALLBACK_REQUIRED` с причиной; агент сохраняет этот receipt
до scoped rg/read. Locks и запрет изменений исходного checkout остаются в силе.
Отсутствие символа в уже актуальном графе — `result-missing`: достаточно
точечного чтения, повторная индексация не требуется. `--ensure` подтверждает
свежесть, но не заменяет реальный Graphify query и проверку полноты результата.

Первая команда строит все графы последовательно; третья — только выбранный.
Исходники читаются на существующих ветках, Git pull/checkout не выполняются.
Результаты находятся только в control-plane:
`.reports/graphify/workspace/<имя-репозитория>/graphify-out/graph.json`.
В продуктовые репозитории не записываются даже кэши или `.reports`.

Реестр `.reports/graphify/workspace/registry.json` содержит исходный root,
SHA, dirty-state, время сборки, хеш графа, число узлов и точный `project_path`.
Для всех штатных tools Graphify передавайте **значение `project_path` из
реестра**, выбирая запись по имени и реальному `source_root`: это центральный
каталог индекса, а не исходный checkout. Несколько записей одного имени
допустимы: идентичность слота задаёт `project_path`. Ошибка refresh помечает
только свой слот `BLOCKED`, сохраняет его metadata и не затирает чужой READY.
Например, для autotests на этом ПК:
`C:/home/qa/sliderCS/slider-web-control-plane/.reports/graphify/workspace/slider-autotests`.
Без `project_path` сервер использует control-plane. Каждый вызов выбирает один
граф: единый cross-repository поиск и межрепозиторные рёбра не создаются.

Графы загружаются по запросу; `GRAPHIFY_MAX_CONTEXTS=2` ограничивает кэш
дополнительных проектов, default-граф удерживается отдельно. Крупные графы не
загружаются все одновременно. Workspace `--check` проверяет receipt, хеш графа,
HEAD и content fingerprint Git-visible входов. Это не runtime-readiness и не
доказательство полноты графа. Launcher `--check` остаётся проверкой структуры.

Markdown индексируется локально: документ, заголовки, фрагменты текста и
явные ссылки на другие Markdown-файлы. Это структурный граф с source lines,
без семантических выводов модели; чтение полного документа остаётся необходимо.
Для qa-docs он обеспечивает основной контекст. Build-логи доступны в
`.reports/graphify/workspace/<имя>/build.log`; BLOCKED не подменяется READY.
AST-кэш следующей сборки хранится в центральном `.build`; новый граф
публикуется атомарно после добавления документов и проверки снимка.
Исключения заданы в `exclude_patterns` и `repository_excludes` декларации:
sourcemap, minified/vendor, PDF/PPTX/ZIP и скомпилированные копии frontend
во Flask. Они не являются исходным кодом backend; frontend изучается по
соответствующим исходным репозиториям. Фактические исключения пишутся в receipt.

Корневые экспорты клиентских сессий `session-*.json` исключены через `.gitignore`:
это локальные диагностические данные, а не исходники. Поэтому они не входят ни
в AST-извлечение, ни в Git-visible fingerprint. Большой экспорт не требуется
удалять или обходить ослаблением проверки ошибок парсера.

Без аргументов launcher запускает штатный MCP; stdout содержит только
JSON-RPC, ошибки идут в stderr. HTTP endpoint не публикуется.
Доступны штатные query_graph, get_node, get_neighbors, shortest_path и
graph_stats. Проверка подключения: initialize → tools/list → graph_stats
и запрос известного символа; наличие записи в конфиге не заменяет эту проверку.

Обновление graph.json сервер подхватывает при следующих обращениях.
Запуск MCP читает готовый граф и не запускает пересборку. Автоматическое
наблюдение всех репозиториев и очередь обновлений — отдельные
доработки; сейчас обновление выполняется явно после изменения исходников.
Документы и исходники остаются необходимы для oracle, условий и зависимостей
через внешние команды или файловое состояние. Отсутствие ребра не доказывает
отсутствие зависимости.

Локальный кэш дополнительных графов ограничен двумя проектами; query-log
отключён. Переход к общему HTTP-процессу требует отдельной настройки.

Проверка launcher и центральных индексов:
`node --test scripts/tests/test-graphify-mcp.mjs scripts/tests/test-graphify-workspace.mjs`.
Переиспользуемый smoke всех настроенных репозиториев через настоящий MCP:
`node scripts/tests/smoke-graphify-workspace-mcp.mjs`. Он использует декларацию
и локальный registry, проверяет маршрутизацию, узлы кода/Markdown и default-граф.
Для целевого smoke только control-plane передайте его имя:
`node scripts/tests/smoke-graphify-workspace-mcp.mjs slider-web-control-plane`.
Свежесть исходников проверяется отдельно командой workspace `--check`.
Smoke работает из любого cwd, не создаёт отчётов и выводит результат в stdout.
Если вывод временно сохраняется в `.reports/`, после использования его удаляют.
Исполняемые переиспользуемые проверки хранятся в `scripts/`, а не в `.reports/`.

Для отключения удалить только `[mcp_servers.graphify]` из локального
`.codex/config.toml` и переподключить клиент. Игнорируемый граф — рабочий кэш,
не временный отчёт для автоматической уборки.
В OpenCode для отключения выставить `mcp.graphify.enabled: false` в
`opencode.json` и переподключить клиент.
# AST-адаптация извлечения

Штатная сборка запускает `scripts/graphify_extract.py` через проектный `.venv`.
Адаптер привязан к `graphifyy==0.9.102`; установленный пакет не редактируется.
Именованные вложенные arrow/function expressions получают отдельные узлы и
лексических владельцев вызовов. Для прямых `new Class().method()` (JS/TS) и
`Class().method()` (Python) добавляется связь только при однозначно найденных
классе и методе. Параметр, затеняющий имя конструктора, не считается импортом.
Фабрики, namespace-цепочки, динамическая диспетчеризация и полная модель
блочной области видимости этим адаптером не реализованы. Это статическая
навигация, а не доказательство исполнения или полноты зависимостей.

Fingerprint рецепта включает SHA-256 адаптера, версию, excludes и режим запуска.
`PYTHONHASHSEED=0` устанавливается до запуска Python: иначе штатный CLI может
перезапустить процесс без проектной адаптации. Worker-процессы загружают её
самостоятельно. Явный `GRAPHIFY_EXECUTABLE` оставлен для диагностики и тестовых
extractor-ов: он обходит адаптер и получает отдельный cache recipe; обычная
эксплуатация выполняется без этой переменной.

Проверка контракта и реального CLI с двумя workers:
`./.venv/bin/python -m pytest scripts/tests/test_graphify_extract.py -q`.
После изменения адаптера выполняйте `node scripts/graphify-workspace.mjs --ensure <repo>`
только для нужных репозиториев: изменившийся рецепт отделяет старый кэш.

# Проектная выдача MCP

## Документы и профили

Markdown индексируется полными последовательными chunks до 1200 символов,
с исходными строками и связью с секцией. Явные относительные ссылки на Markdown
anchors ведут к секции; ссылки на код с `#L<строка>` — к единственному узлу
этой строки. Это traceability явных ссылок, не доказательство тестового покрытия.
Побайтово совпадающие discovery-копии skills получают `canonical_id`, а не
объявляются независимым знанием. Узлы помечаются `context_profile`:
`authored`, `test`, `bundled`, `mirror`; это эвристика пути, не удаление исходников.
В `query_graph.question` поддерживается `profile:authored <запрос>` (также
`test`, `bundled`, `all`). Без префикса по-прежнему доступны все узлы.
Продолжение выполняется готовым `next_question`, без добавления profile.
Полный текст chunk включается в node-record; при малом бюджете увеличьте
`token_budget`, записи не разрезаются. Ссылки на неоднозначные symbols не угадываются.

## Локальные bindings и возможные вызовы

Адаптер `scripts/graphify_bindings.py` дополняет Graphify 0.9.102: явные
import aliases TypeScript/Python, методы единственного родителя (с приоритетом
переопределения) и именованные функции в локальном object literal. Прямой
`handlers.save()` связывается только с однозначным локальным свойством.
Для `const fn = handlers[key]; fn()` перечисляются `possible_calls` с
`confidence: INFERRED` и `context: dynamic_dispatch`, а не доказанные `calls`.
Переназначённые объекты и неоднозначное наследование не угадываются.
Переназначение Python import alias удаляет прежнюю ложную constructor-связь;
неизменённый alias в другом файле сохраняет свои связи.
Для локальной module-level JS/TS function declaration без параметров поддержан
один прямой `return {save}` либо `return {send: save}`: заранее объявленная
локальная функция связывается с последующим вызовом `const {send: action} = factory(); action()`.
Условные/множественные возвраты, async, затенения, переназначения и неизвестные
фабрики не угадываются. Это не полный анализ MRO, импортированных фабрик,
React hooks или произвольных возвращённых/destructured callables.
Recipe включает fingerprint адаптера, поэтому его изменение инвалидирует кэш.
Проверка: `.venv/bin/python -m pytest scripts/tests/test_graphify_extract.py -q`.

## Проверка покрытия входов и восстановление диалекта

`scripts/graphify_inputs.py` сохраняет обычные JSON/YAML как узлы данных,
если штатный extractor не вернул узлов. Значения полей в fallback-узел не
записываются; такой узел не является доказательством связей вызовов.
Специализированные extractors manifest/MCP остаются штатными.
Для `.jsx` и `.tsx` используется TSX-грамматика; ошибочно разобранный голый
`&` именно в JSX-тексте маскируется только в памяти с сохранением координат.
Восстановления отражаются в `parser_recoveries`, исходники не меняются.
Настоящие ошибки кода не маскируются и сохраняют `READY_WITH_GAPS / PARTIAL`.

Read-only инвентаризация **всех Git-visible обычных файлов** и проверка всех
рёбер на отсутствующие endpoint-узлы:

```sh
./.venv/bin/python scripts/graphify_coverage.py --root <source_root> --graph <project_path>/graphify-out/graph.json --exclude '**/*.map'
./.venv/bin/python -m pytest scripts/tests/test_graphify_coverage.py scripts/tests/test_graphify_extract.py -q
```

Каждый файл получает `REPRESENTED`, `EXCLUDED` или `NO_NODE`; передавайте все
применимые исключения из `configs/mcp/graphify.json` отдельными `--exclude`.
`NO_NODE` включает неподдерживаемые форматы, изображения и намеренно
пропускаемые upstream lock-файлы. Их нельзя превращать в доказанные кодовые
узлы добавлением фиктивных связей. Нулевые dangling edges и наличие узла
файла не доказывают полноту символов, динамических вызовов или межрепозиторных
связей: `semantic_completeness` остаётся `NOT_PROVEN`.

## Целостность извлечения

`scripts/graphify_integrity.py` разделяет свежесть и результат извлечения.
`freshness_status=CURRENT` означает совпадение Git-visible входов, а не полноту
графа. `extraction_status=PARTIAL` и `READY_WITH_GAPS` явно отмечают файлы без
узлов либо синтаксические ошибки AST. `extraction-health.json` рядом с графом
содержит `skipped_files`, `parser_errors`, `resolver_failures` и консервативный
образец `unresolved_calls` (до 200 записей и отдельный полный счётчик).
Синтаксический `AST_HAS_ERROR` допускает частичный граф; исключение extractor-а
или resolver-а блокирует публикацию. Проверка синтаксиса распространяется на
Python и JS/TS; для остальных языков видны только ошибки штатного extractor-а.
Отсутствие узлов в JSON/YAML не обязательно ошибка: это тоже явно видимый skip.
При `PARTIAL` до запуска зависимых проверок обязателен
[разбор пропусков](../agents/slider-ai-qa/skills/graphify-first/SKILL.md#разбор-пропусков).

Block-local именованные JS/TS-функции различаются по диапазону блока и
декларации. Вызов связывается с ближайшим доказанным блоком; неоднозначные
владельцы одной строки не угадываются. Прямое модульное переназначение имени
Python-класса запрещает использовать прежний класс как доказанный конструктор.
Это не полноценный reaching-definitions анализ, не поддержка фабрик и не MRO.

Build-кэш разделён также fingerprint-ом входов: диагностика относится ко всем
файлам текущего прохода, а не только к изменившейся части старого графа.
Цена этого решения — новый полный проход после изменения входов.
Проверка: `./.venv/bin/python -m pytest scripts/tests/test_graphify_extract.py -q`.

Launcher `node scripts/run-graphify-mcp.mjs` запускает проектный
`scripts/graphify_mcp.py` через `.venv`. Он использует штатный сервер и транспорт
Graphify 0.9.102; установленный пакет не изменяется. При другой версии адаптер
останавливается до запуска сервера: совместимость нужно проверить отдельно.
`GRAPHIFY_MCP_EXECUTABLE` отклоняется, чтобы не обходить эту политику незаметно.

В `query_graph` одиночное имя (`save`, `save()`), точный ID узла и
`src/file.ts::symbol` являются точными запросами с учётом регистра.
Отсутствие даёт `NO_MATCH`, несколько совпадений — `AMBIGUOUS` со списком ID.
Похожий символ не подставляется. Это отсутствие в графе, а не доказательство
отсутствия реализации в исходниках. Для тематического поиска используйте фразу
из нескольких слов. Такой поиск остаётся лексическим, включая русские вопросы.

Ответ `query_graph` ограничен `3 * token_budget` символами, включая служебный
текст. Это оценка Graphify, **не** строгий лимит токенов конкретной модели.
Успешная выборка теперь возвращает JSON-текст `schema_version: 1` внутри обычного
MCP TextContent, а не прежний свободный текст. `NO_MATCH` и `AMBIGUOUS` сохраняют
текстовый формат. Это явное изменение контракта содержимого `query_graph`,
но не транспорта JSON-RPC; остальные инструменты остаются штатными.

Пакет содержит `snapshot_id`, хеш графа, `indexed_source_sha`, параметры обхода, исходные seeds,
`extraction_status`, счётчики `total`, `shown`, `remaining_records` и `truncated`.
Счётчики относятся **только к выбранному подграфу**, не ко всему репозиторию.
Узел содержит ID, имя и source pointers; ребро — исходное направление,
отношение, context, confidence и source pointers, если они есть в графе.
Отсутствующее доказательство остаётся `null`, а не достраивается. Встречные
дуги сохраняются отдельно, хотя достижимость обходится недиректированно.
Первая страница с рёбрами сохраняет минимум seed и одну дугу. Записи JSON не
обрезаются; если они с метаданными не помещаются, ответ — `BUDGET_TOO_SMALL`.
При крайне малом бюджете сокращается только этот диагностический текст.

При `truncated: true` передайте `next_question` как `question` следующего
`query_graph` с тем же `project_path`; бюджет можно увеличить. Продолжение
читает сохранённую выборку без повторного поиска и возвращает следующие
записи без пересечений. В процессе хранятся восемь последних снимков; после
вытеснения или переподключения будет `INVALID_CURSOR`. Изменение файла графа
либо другого графа в `project_path` даёт `STALE_CURSOR`. Повторите исходный
запрос, а не смешивайте страницы разных снимков. Cursor не содержит путей.
`remaining_records` исключает уже показанные предыдущими страницами записи.
`indexed_freshness_status` взят из receipt опубликованного графа: он не
перепроверяет исходники при каждом запросе и не заменяет текущий `--ensure`.

Лимит применяется только к `query_graph`. Полный исходный код, snippet API,
свежесть исходников на момент чтения и полнота извлечения не подразумеваются:
проверяйте `--ensure`, extraction receipt и точные исходники отдельно.
После доставки переподключите MCP клиента, чтобы заменить старый процесс.

Проверки адаптера:
`./.venv/bin/python -m pytest scripts/tests/test_graphify_mcp.py scripts/tests/test_graphify_context.py -q` и
`node --test scripts/tests/test-graphify-mcp.mjs scripts/tests/test-graphify-workspace.mjs`.
# Межрепозиторный source-overlay HTTP

`configs/graphify-http-contract.json` задаёт один проверяемый контракт:
`exportPresentation → POST /api/rest_presentation → api_rest_presentation`.
Он не добавляет рёбра в исходные графы и не подменяет проверку deploy/proxy.
Frontend использует `window.origin`; фактическая маршрутизация остаётся
`NOT_VERIFIED`. Каждое ребро содержит node ID, SHA репозиториев, fingerprints
графов и исходных файлов, строковые доказательства и их номера строк.

Локальный ignored JSON `locations.json` задаёт для каждого из двух логических
имён `{ "root": "<checkout>", "graph": "<graph.json>" }`.
Построение и повторная проверка:

```sh
./.venv/bin/python scripts/graphify_federation.py --spec configs/graphify-http-contract.json --repositories .reports/locations.json > .reports/http-overlay.json
./.venv/bin/python scripts/graphify_federation.py --spec configs/graphify-http-contract.json --repositories .reports/locations.json --check .reports/http-overlay.json
./.venv/bin/python -m pytest scripts/tests/test_graphify_federation.py -q
```

Dirty source, несовпадение SHA индекса, отсутствующий узел/доказательство либо
изменённый граф отклоняются. Это отдельный CLI-артефакт, не автоматическая
федерация всех MCP-запросов и не подтверждение runtime-вызова.
# RU/EN retrieval без моделей

Профиль использует собственные кэши обхода и поиска: кэш полного графа не
наследуется отфильтрованным подграфом. Это проверяется последовательностью
«обычный запрос → authored» в одном процессе.

`query_graph(question="search:свежесть индекса", ...)` включает отдельный
детерминированный ranker: разбиение camelCase/snake_case, небольшой явный RU/EN
словарь и ранжирование совпадений в имени, пути и полном документном chunk.
Для выдачи должны совпасть все значимые группы слов запроса с именем или
текстом chunk. Совпадение только пути не достаточно; неизвестные слова не
отбрасываются. Вопросительные служебные слова удаляются явно заданным списком.
Это консервативный режим: меньше ложных результатов ценой дополнительных
`NO_MATCH` для релевантных, но иначе сформулированных запросов.
Можно сочетать с `profile:authored search:...`. Обычный exact-поиск и поиск
без `search:` сохраняют прежний контракт. Сходство не создаёт рёбер графа.

Словарь в `scripts/graphify_search.py` ограничен и не является языковой моделью:
он не понимает отрицания и не гарантирует правильный отказ при похожих словах.
Выбранные seeds остаются кандидатами для чтения исходников, не product oracle.
Embeddings, Ollama, скачивание моделей и внешние inference API не используются.

Воспроизводимая оценка принимает JSON-массив
`[{"question":"...", "relevant":["<node ID>"]}]`; пустой `relevant` означает
контроль отсутствия ответа. Независимость разметки проверяет владелец выборки.

```sh
./.venv/bin/python scripts/graphify_search_eval.py --graph <graph.json> --cases .reports/search-cases.json
./.venv/bin/python -m pytest scripts/tests/test_graphify_search.py -q
```

Команда сравнивает lexical и lexical+glossary одного ranker, а не обещает
превосходство над штатным Graphify, другими проектами или моделями. Она выводит
Recall@5, MRR@5, долю корректных отказов и длительность. Для решения о дальнейшем
развитии нужна отдельная независимая RU/EN разметка; расходы основной модели и
реальный provider token count этим измерением не определяются.
