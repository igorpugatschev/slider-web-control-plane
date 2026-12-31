# Настройка PyCharm для control-plane

Проект читается в PyCharm без ручной настройки каждого окна: состояние IDE
описывается скриптом, а не кликами в диалогах. Скрипт создаёт только локальные
файлы — `.idea/` находится в `.gitignore`, tracked-состав репозитория не меняется.

## Команды

```bash
node scripts/setup-pycharm-project.mjs            # план: что расходится
node scripts/setup-pycharm-project.mjs --check    # гейт: код 1 при drift
node scripts/setup-pycharm-project.mjs --apply    # записать, IDE должна быть закрыта
```

Второй проект (SliderDiagram) обрабатывается тем же скриптом:

```bash
node scripts/setup-pycharm-project.mjs --project ../slider-charts-control-plane --apply
```

Полезные флаги: `--project <dir>` (можно повторять), `--ide-home <dir>`,
`--config-dir <dir>`, `--plugin <id>` (можно повторять), `--no-plugins`,
`--allow-running`, `--json`.

Коды выхода: `0` — совпадает, `1` — drift, `2` — ошибка.

## Что скрипт делает

- `.idea/<repo>.iml` — исключает из индексации тяжёлые каталоги: `.venv`,
  `.reports`, `.worktrees`, `.playwright-mcp`, `.pytest_cache`, `.local-knowledge`,
  `node_modules` у runtime-инструментов.
  Без этого проект на 232 тыс. файлов индексируется минутами и съедает память.
- `.idea/misc.xml` — привязывает проект к SDK из `<repo>/.venv`.
- `options/jdk.table.xml` — регистрирует SDK `Python <версия> (<repo>)` с
  `homePath=<repo>/.venv/bin/python`; перед правкой делает бэкап `.bak-<дата>`.
- `.idea/runConfigurations/*.xml` — готовые конфигурации: `check-agent-layer`,
  `check-agent-layer (cross-repo)`, `codemap: check`, `finalize: control-plane change`,
  `graphify: ensure graph`, `pytest: scripts/tests`. Конфигурация создаётся только
  если соответствующий скрипт есть в проекте.
- Плагин `OpenCode V2 UI (unofficial)` (id 35185): скачивает последнюю сборку,
  совместимую с установленным build, и снимает его из `disabled_plugins.txt`.
- `.idea/dataSources.xml` и `.idea/dataSources.local.xml` — подключения к БД
  из локального `.env`: пары `DB_<АЛИАС>_HOST/PORT/NAME/USER` дают ровно один
  data source с именем `<алиас>` в нижнем регистре (например `DB_OLDDEV_*` →
  `olddev`). Пароли скрипт не читает и не пишет.

Скрипт идемпотентен: повторный `--apply` ничего не меняет; `--check` после него
возвращает `PASS`.

## Что остаётся вручную

- Установка самой IDE и лицензия: скрипт не ставит PyCharm и не работает с
  лицензионными файлами.
- Первый запуск IDE: `options/jdk.table.xml` появляется только после него,
  поэтому `--apply` до первого старта сообщает `MISSING SDK`.
- Подключение плагина к серверу OpenCode: плагин сам находит работающий
  `opencode` (в логе `[OpenCode] Detected CLI at: …` и
  `N sessions belong to this project`) и открывает SSE к его API. Если сервис
  не найден, адрес `127.0.0.1:<порт>` вводится один раз в диалоге подключения.
- Выбор модели и MCP-серверов OpenCode — конфигурация самого OpenCode
  (`~/.config/opencode/`), не IDE.
- Пароли БД: подключения создаются без пароля. В окне `Database` выберите
  подключение, введите пароль, включите `Save password` и нажмите
  `Test Connection` — PyCharm положит его в хранилище IDE, а не в файлы проекта.
  JDBC-драйвер PostgreSQL скачивается при первом подключении.
- Учётные данные не храните в `.env` репозитория: там только host, port, имя
  базы и пользователь.

## Почему OpenCode V2 UI, а не популярный OpenCode UI

Плагин `OpenCode UI` (id 29744, ~96 тыс. загрузок) обращается к **v1**-API:
`/session?directory=`, `/session/status?directory=`, `/event?directory=`,
`/global/health`, `/tui/append-prompt`. Локальный `opencode` — 2.2.0, у него
`opencode serve` поднимает «v2 API and web server»: эти пути отдают HTML
веб-приложения, а JSON API живёт под `/api/*` и требует аутентификации.
Практический результат на этом ПК: список сессий пустой, diff не открывается.

`OpenCode V2 UI` работает с `/api/session`, `/api/session/active`, `/api/event`,
`/api/models` и умеет локальный и удалённый режим. Проверено на живом сервисе:
плагин видит 50 сессий проекта и держит SSE-подключение.

Если понадобится именно интерфейс официального веб-клиента внутри IDE,
альтернатива — `OpenCode Web Panel` (id 32384), он встраивает web UI через
JCEF и тоже работает с CLI 2.x.

## Ограничения

- Скрипт не меняет `*.vmoptions` осознанно: на 8 ГБ памяти поднимать `-Xmx`
  вредно. Размер heap задаётся вручную в `Help → Change Memory Settings`.
- PyCharm при запуске может дополнить `jdk.table.xml` собственными полями
  (stubs, кэш); это не drift — `--check` сверяет только наличие SDK с нужным
  именем, а не весь набор полей.
- Два проекта открываются двумя окнами IDE, а не как модули одного проекта:
  у них независимые `.venv`, codemap и правила.
