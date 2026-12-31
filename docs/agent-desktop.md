# Нативный desktop-канал

Дополнительный канал для PowerPoint и системных диалогов: штатные CLI и stdio
MCP проекта [agent-desktop](https://github.com/vercel-labs/agent-desktop), без
собственного MCP-сервера, LLM SDK и клиентского плагина. Закреплена версия 1.2.0;
исходники проверены на `5e0491ae9cfe0552cd50ca348188411d94b8abdc`, Apache-2.0.
Это не замена Chrome/CDP, DOM, network и визуальным oracle Редактора.

## Установка и диагностика

Из корня control-plane; нужен Node 18+ и npm. Upstream заявляет macOS 13+,
Windows 10 1809+ и Ubuntu 24.04+ (X11/Wayland), x64/arm64.

```bash
node scripts/setup-agent-desktop.mjs
node scripts/setup-agent-desktop.mjs --apply
node scripts/setup-agent-desktop.mjs --permissions
node scripts/run-agent-desktop.mjs status
```

Первая команда только проверяет установку и возвращает ненулевой код, если её
нет. `--apply` копирует манифесты из `tools/agent-desktop-runtime` в единственный
пользовательский runtime `~/.local/share/slider-agent-desktop/runtime`, выполняет
там `npm ci --ignore-scripts`, затем явно запускает только postinstall
закреплённого пакета. Он скачивает CLI/helper из GitHub releases и сверяет
SHA256 upstream. Это проверка целостности, не независимый security audit.
Глобальные npm-пакеты, PATH и системные разрешения не меняются.

После успешной проверки `--apply` устанавливает launcher и его модуль в
`~/.local/share/slider-agent-desktop/`. Этот путь не зависит от репозитория,
worktree или сессии; исходный checkout не требуется при запуске MCP. Повторная
установка нужна при обновлении закреплённого пакета/launcher, не для каждой сессии.
Репозиторный CLI использует тот же общий runtime. Старые локальные установки
не удаляются автоматически и больше не используются этим launcher.
Не запускайте `--apply` параллельно с другим установщиком или desktop-сценарием.

`PASS` установки не означает доступность UI. Читай JSON `permissions`:
`accessibility.state=granted` нужен для AX; Screen Recording — для screenshot,
Automation — для отдельных сценариев. `unknown` не означает granted.
Если нужного разрешения нет, статус `AUTH_BLOCKED`: пользователь выдаёт его
запускающему приложению/host в настройках ОС и повторяет проверку. Агент не
использует `permissions --guide` и не запрашивает разрешения автоматически.
На Linux дополнительно нужны рабочая графическая сессия и AT-SPI.

## MCP и переносимость

OpenCode подключён проектным `opencode.json` → `mcp.servers.agent-desktop`.
Другому MCP-клиенту достаточно local stdio command:

```text
node <домашний-каталог>/.local/share/slider-agent-desktop/run-agent-desktop.mjs mcp
```

CLI fallback использует тот же launcher, например:

```bash
node scripts/run-agent-desktop.mjs snapshot --app "Microsoft PowerPoint" --skeleton -i --compact
node scripts/run-agent-desktop.mjs snapshot --help
node scripts/run-agent-desktop.mjs session start --help
```

Проектный OpenCode entry использует `{env:HOME}` и стабильный launcher, а не
относительный путь из worktree. На Windows без переменной `HOME` задайте в
конфигурации клиента абсолютный путь относительно `%USERPROFILE%` (не буквальную
shell-подстановку). Общая установка не объединяет stdio MCP-процессы разных
каталогов и не изолирует общий рабочий стол от конфликтующих действий.

Для V2 OpenCode настройка/проверка из корня:

```bash
opencode mcp list
```

Если сервер стартовал до установки и сохранил `INSTALL_BLOCKED`, после установки
переподключи только `agent-desktop` через `/mcps`; не перезапускай весь сервис.
Для программного recovery в V2 сначала проверь контракт `/openapi.json` текущего
сервиса. Проверенный маршрут (из корня этого проекта):

```bash
opencode api post "/api/experimental/mcp/agent-desktop/connect?location%5Bdirectory%5D=$(node -p 'encodeURIComponent(process.cwd())')"
```

Команда для POSIX shell кодирует текущий путь в `location[directory]`;
без location запрос может попасть в другой набор MCP. Это experimental
API, не зависимость CLI/launcher. Затем проверь `opencode mcp list` и вызов
`desktop_version` через сам MCP-клиент.

У штатного MCP глобальные `--session`, `--agent-id` и `--headed` задаются при
старте сервера, а не в отдельных tools/call. Общий проектный сервер запущен
без task-session: для документного пилота с собственной session используй CLI
с явным `--session`, либо отдельный task-owned MCP-процесс с фиксированным ID.
Не перепривязывай общий сервер к задаче параллельного агента.

У другого клиента проверь существующий entry и владельца до изменения его
конфига; сохрани локальный backup с правами 600. Пользовательские конфиги Codex
и других клиентов автоматически не переписываются. На каждом ПК повтори
установку и OS preflight. CLI не требует MCP или OpenCode. Windows/Linux
предусмотрены upstream, но локальным пилотом macOS не проверяются.

## Безопасный рабочий цикл

1. Выбери разрешённое приложение, отдельный тестовый документ и выходной путь.
   Не снимай весь desktop, личные окна и корпоративные источники требований.
2. Прочитай `skills get desktop`, `skills get platform` и `--help` нужной
   команды через launcher: справка совпадает с установленной версией.
3. Для каждой задачи создай собственную session с `--no-trace` и передавай
   `--session <id>` явно. Launcher убирает унаследованные session/agent-id;
   при multi-agent передавай `--agent-id` явно. Session разделяет refs/trace,
   но не документы, clipboard или системную мышь.
4. `snapshot --app … --skeleton -i --compact` → свежий qualified ref → действие
   → новый snapshot/проверка результата. `STALE_REF` требует нового снимка,
   а не слепого повтора. Повтор действия допустим только при `retry=safe`.
5. Не включай `--headed`, clipboard, focus-window и физический ввод без
   согласования: они могут мешать пользователю. Headless не является sandbox
   и не гарантирует отсутствие любого синтетического ввода.
6. Успех AX-действия не доказывает бизнес-эффект. Для документа проверь
   сохранение и повторное открытие средствами приложения. UI-origin PowerPoint
   не заменяется генератором или API; требования к fixture остаются прежними.
7. Заверши собственную session и очисти только свои временные материалы.

Launcher не устанавливает ничего при вызове. Общий state root находится
в локальном `~/.local/share/slider-agent-desktop/state`, вне Git. Snapshots содержат тексты UI, trace и
screenshots могут содержать секреты. Не включай trace/screenshots по умолчанию;
сохраняй evidence только в task-owned ignored-каталоге. Системный Accessibility
даёт широкие права: навык и launcher не являются защитной песочницей.
Ограничивай инструменты средствами permissions конкретного клиента; доступ к
CLI через shell также должен соответствовать согласованному scope.

## Приёмочный пилот

На разрешённом отдельном документе: permissions → snapshot PowerPoint →
создание и ввод уникального маркера → сохранение в новый путь → закрытие только
этого документа → повторное открытие → проверка маркера. Остановка при
неоднозначном окне, неполном AX или запросе дополнительных прав; без fallback
на несогласованный физический ввод. Отдельно проверяется, что пользователь
может работать в другом приложении без перехвата фокуса/указателя.
Транспорт MCP проверяется отдельно (`initialize`, `tools/list`, `version`):
его PASS не означает PASS сценария PowerPoint или полную переносимость.

```bash
node scripts/tests/test-agent-desktop-mcp.mjs
```
