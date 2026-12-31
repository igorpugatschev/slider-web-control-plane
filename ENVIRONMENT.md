# Локальное окружение этого ПК

Назначение: фиксировать особенности окружения **именно этого компьютера**, которые
не тиражируются на машины коллег. Правило маршрутизации негативного опыта — в
разделе «Завершение задачи» файла `AGENTS.md`.

Сюда попадает то, что зависит от локальной машины: пути томов и чекаутов, версии
инструментов, локальные сертификаты и переменные окружения, особенности оболочек,
ограничения железа и прав. Если наблюдение воспроизводится у коллег, его место в
`AGENTS.md`, а не здесь.

Формат записи: дата, симптом, причина, что сделано, как проверить. Секреты и их
значения не приводятся — только имена переменных и пути файлов.

## Записи

- **29.10.2026. Браузерная автоматизация и пользовательские приложения Яндекса.**
  Симптом: вечером 28.10 пользовательский браузер Яндекс не работал, а
  PuntoSwitcher падал серией крашей `EXC_BAD_ACCESS` в
  `-[AccessibilityObserver handleEvent:forElement:info:]` с coalition
  `local.puntoswitcher.recovery`.
  Причина двойная и к QA-прогонам прямо не относится. Апдейтер Яндекса сам
  обновил `/Applications/Yandex.app` с `26.8.3.1016` на `26.10.0.1852`
  28.10 в 19:34–19:35 (`~/Library/Application Support/Yandex/yandex_browser_update.log`).
  PuntoSwitcher `2.1.5 (1724)` — сборка 2018 года, x86 под Rosetta на macOS
  27.2 — падает в обработчике событий доступности; массовые окна Chromium и
  Яндекса усиливают поток этих событий. Падения совпадали с окнами прогонов,
  но были и вне их (27.10 в 19:51 и 20:30, 28.10 в 12:18, 12:55, 14:50 и далее).
  Правило: браузерные прогоны не запускать бандлом из `/Applications`. Playwright
  копирует приложение в `$TMPDIR/Yandex.app.bundle` и работает с отдельным
  профилем `playwright_chromiumdev_profile-*`; временные копии удалять после
  прогона. На время массовых прогонов выходить из PuntoSwitcher, а параллельные
  прогоны Chrome и Яндекса на 8 GB RAM ограничивать: 28.10 они дали memory
  pressure (`JetsamEvent-2026-10-28-202625.ips`).
  Проверка после прогона: `pgrep -fl playwright_chromiumdev_profile` и
  `ls -d "$TMPDIR"/*.app.bundle` пусты; в `~/Library/Logs/DiagnosticReports`
  не появляется новых `PuntoSwitcher-*.ips`, а `Yandex-*.ips` содержат только
  пути `/private/var/folders` (автоматизационные инстансы), не `/Applications`.

- **26.10.2026. Нативный Редактор на qa-mac (Apple Silicon).**
  Локальный фронтенд запускается без контейнеров, API и данные — olddev.
  Переносимый Node 22.22.0 хранится в `.reports/native-editor/runtime`, архив
  проверен по официальному SHA256; Yarn 1.22.22 включён его Corepack.
  В существующем ignored `.env.local` редактора `VITE_OUT_DIR` перенаправлен
  из checkout Flask в `dist/`, добавлены `PUBLIC_USE_AUTH=true`,
  `PROXY_URL=https://staging.example.internal`, `PUBLIC_IS_DESKTOP=false` и
  `PUBLIC_LLM_LOGS=false`. Остальные настройки сохранены.
  Подготовка: `sh scripts/native-editor-mac.sh setup`; повторный запуск:
  `sh scripts/native-editor-mac.sh run` из control-plane. Launcher не меняет
  ветку или конфиг редактора; `SLIDER_EDITOR_ROOT` переопределяет путь checkout.
  Для параллельных версий — свой клон на порт: `--port 3011 --editor <клон>`.
  Остановка foreground-запуска — Ctrl+C. Перед запуском освободить порт 3010:
  Rsbuild способен выбрать следующий порт, если этот занят.
  Проверено на stage `e7dc4309fd74f6f78cc4d4e518bf2764f026f29f`:
  установка с frozen lockfile, dev-сборка, HTTP 200 на `/`, 308 на `/auth`,
  форма входа в Chrome на `http://localhost:3010/auth/login`.
  Авторизованное редактирование и сохранение этим smoke не проверялись.
  Общие границы — [runbook нативного стенда](docs/slider-ai/local-editor-native-stand.md).

- **04.11.2026. Graphify на qa-mac.** Graphify 0.9.102 и MCP SDK 2.3.0
  установлены в проектную `.venv`; графы находятся только в
  `.reports/graphify/workspace`. Проектные ignored `.codex/config.toml` и
  `opencode.jsonc` подключают общий launcher;
  глобальные сервисы не удалены. После обновления 04.11 `pip check` — PASS.
  При первоначальной установке 26.10 `pip check` обнаружил отсутствие
  зависимостей установленного CoreML 12.2.2. Восстановление:
  `./.venv/bin/python -m pip install 'pyobjc-core==12.2.2' 'pyobjc-framework-Cocoa==12.2.2'`;
  проверка: `./.venv/bin/python -m pip check`.
  На Mac `os.tmpdir()` возвращает `/var/...`, а Node разрешает его в
  `/private/var/...`; строковое сравнение путей пропускало CLI freshness check.
  В `graphify-workspace.mjs` сравниваются реальные пути; проверка —
  `node --test scripts/tests/test-graphify-mcp.mjs scripts/tests/test-graphify-workspace.mjs`.

- **26.10.2026. Проектный Graphify MCP на qa-pc.** Source discovery на
  этом ПК — локальный Graphify (Graphify-first). Подключение Codex хранится
  в ignored `.codex/config.toml`, генерируется командой
  `node scripts/run-graphify-mcp.mjs --configure`. Launcher предпочитает
  проектную `.venv`; наличие старого uv `graphify-mcp.exe` не доказывает
  установки MCP SDK. Команды подготовки, обновления графа и проверки — в
  [runbook](docs/graphify-mcp.md).
  Проверка stdio в sandbox зависала до initialize: traceback показал
  Windows asyncio `_fallback_socketpair`/`accept`. Вне sandbox те же launcher,
  Graphify 0.9.94 и MCP SDK 2.3.0 проходят initialize/tools/list и запросы;
  патч Graphify и ограничение SDK веткой 1.x не потребовались.

- **26.10.2026. Путь `slider-qa-docs` на Windows-ПК.** Cross-repo гейт ищет
  `slider-qa-docs` так: явный `SLIDER_QA_DOCS_DIR` → канонический путь Mac
  `/Volumes/SliderCS/slider/slider-qa-docs` → соседний checkout рядом с
  `slider-autotests` (`C:/home/qa/sliderCS/slider-qa-docs`). Поэтому override
  задавать не требуется; при нестандартном расположении —
  `SLIDER_QA_DOCS_DIR=C:/home/qa/sliderCS/slider-qa-docs ./scripts/check-agent-layer.sh --cross-repo`.
  Override исправляет поиск репозитория, но не заменяет остальные проверки гейта.
- **26.10.2026. Portable PlantUML на Windows без системной Java.**
  Диагностика: `node scripts/setup-plantuml-windows.mjs`; установка проверенных
  SHA-256 пакетов: `node scripts/setup-plantuml-windows.mjs --apply`.
  Скрипт закрепляет PlantUML 1.2026.9 и Temurin JRE 21.0.12.1+1 x64, хранит
  runtime в ignored `.reports/tooling/plantuml/`; владелец — `qa-pc`.
  Этот каталог используется гейтом и не является временным evidence для уборки.
  Для гейта экспортировать напечатанные пути как `PLANTUML_JAVA` и
  `PLANTUML_JAR`. PATH и системная Java не изменяются; обычный `plantuml`
  остаётся маршрутом по умолчанию на Mac/Linux.
- **22.10.2026. Override пути `slider-autotests` на этом ПК.** Гейты
  (`resolve-slider-autotests-path.sh`, `check-agent-layer.sh`, node-финализация)
  ожидают пользовательскую переменную `SLIDER_AUTOTESTS_CANONICAL_PATH`; здесь она
  задана значением `C:/home/qa/sliderCS/slider-autotests`. Новые shell-сессии
  её наследуют; если процесс стартован раньше изменения — задать явно в сессии.
  Без неё гейты падают с `canonical path отсутствует: /Volumes/SliderCS/...`
  (Mac-путь по умолчанию).
- **17.09.2026. Продуктовые чекауты лежат на томе `SliderCS`.** Репозитории
  находятся в `/Volumes/SliderCS/slider/...`, прежние пути `/home/qa/slider/...`
  не существуют. Из-за переезда устаревают абсолютные пути внутри локальных
  конфигов: в `slider-autotests/.env` переменная `SSL_CERT_FILE` указывала на
  старый путь к CA-бандлу, и все API-тесты падали на `load_verify_locations`.
  Проверка: `.venv/bin/python -c "from config.settings import get_copy_secret"`
  и любой одиночный API-тест против `olddev`.
- **17.09.2026. Устаревшие `__pycache__` после переезда.** `co_filename` в старых
  `.pyc` сохраняет прежний путь и искажает пути в отчётах о skip-ах и падениях.
  Лечится удалением `__pycache__` вне `.venv`; проверка — пути в JUnit и в `-rs`.
- **17.09.2026. Путь SDET-курса на этой машине отсутствует.**
  `/Volumes/SliderCS/slider/sdet-python-qa-automation-apprenticeship` не смонтирован,
  поэтому он убран из рабочих зон `AGENTS.md`. Рядом присутствует каталог
  `/Volumes/SliderCS/slider/codexcli-gitlab` — не git-репозиторий, а локальная
  папка с логами прогонов и `.env`; к текущему проекту не относится.
- **17.09.2026. Индекс Сократа отстаёт от свежего `stage`.** Последняя индексация
  продуктовых репозиториев была раньше, чем локальная синхронизация `stage`, плюс
  висят отложенные изменения профиля (`indexFormatVersion`, `MAX_FILE_SIZE_MB`) и
  legacy-unverified поля. Поэтому продуктовый паспорт снапшотов без evidence
  свежести не обновляется: сначала штатный catch-up watchers.
- **17.09.2026. Конфиг OpenCode держать строгим JSON.** В исходном
  `~/.config/opencode/opencode.jsonc` комментариев не было. Версия того же файла
  с комментариями `//` привела к неработоспособности клиента, поэтому в этом
  конфиге комментарии не добавляются — несмотря на расширение `.jsonc`. Проверка
  «вырезать комментарии и разобрать» это не ловит: она доказывает JSONC-валидность,
  а не способность клиента прочитать файл.
- **17.09.2026. Локальная Ollama на этом ПК.** Нативная Ollama слушает
  `localhost:11434` (модель `nomic-embed-text`, 768); Docker Ollama не
  используется. Пул соединений к Ollama ограничен (`OLLAMA_MAX_CONNECTIONS`,
  по умолчанию 4).
- **18.09.2026. Рендер документов на этом ПК.** `pandoc` и `wkhtmltopdf` не
  установлены, однако рендер доступен штатными средствами macOS:
  `/usr/bin/qlmanage` строит PNG первой страницы для docx, xlsx, pptx и pdf,
  связка `pypdf` + `sips` даёт PNG всех страниц PDF, а MS Office (Word, Excel,
  PowerPoint) позволяет вручную экспортировать полный PDF. Поэтому
  `scripts/document_artifacts.py render` использует лестницу по формату:
  для PDF — `sips` (все страницы), для docx/xlsx/pptx — `soffice` → `qlmanage`.
  LibreOffice пользователь ставит отдельно: после установки
  `soffice` лестница получает полный headless PDF автоматически, без изменений
  в коде. Экспорт из MS Office остаётся ручным ускорителем: он требует GUI и
  согласия на автоматизацию.
- **18.09.2026. PDF-приложения на этом ПК.** Установлен Foxit PDF Reader
  (`/Applications/Foxit PDF Reader.app`, 2026.1.2.70304). CLI-хелперов в бандле
  нет, поэтому в скриптовую лестницу рендера он не входит: это ручной просмотр,
  аннотирование и заполнение форм.
- **18.09.2026. Python в `.venv` без CA-бандла.** У интерпретатора
  `/Library/Frameworks/Python.framework/Versions/3.12` путь `openssl_cafile`
  указывает на несуществующий `etc/openssl/cert.pem`, а `SSL_CERT_FILE` не
  задан. Из-за этого любой HTTPS из Python падает с
  `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`
  (в браузере Chrome сообщение выглядит как `unable to verify the first
  certificate`), хотя curl и Chrome работают: они используют связку ключей
  macOS. Решение — явный trust-контекст: `scripts/figma_read.py` строит
  `ssl.create_default_context` из `SSL_CERT_FILE`, иначе из `certifi`;
  `certifi` объявлен в `requirements-tools.txt`. Для остальных Python-задач это
  же правило: не полагаться на дефолтный CA path интерпретатора.
- **18.09.2026. Канал Figma.** Решением владельца штатный канал для Figma в этом
  клиенте — браузерный (CDP/Playwright), только для публичных файлов и без
  корпоративных сессий. Реализация: `scripts/figma_read.py` (Playwright;
  `--cdp-url` для отдельного Chrome с `--remote-debugging-port`). Анонимно
  доступны скриншот фрейма PNG и панель слоёв с именами и node id;
  inspect/Dev Mode с CSS-значениями закрыт («Sign up to comment, edit, inspect
  and more») и отдаётся как typed gap `PROPERTIES_REQUIRES_LOGIN`.
  chrome-devtools MCP не годится как CDP-endpoint: он стартует Chrome с
  `--remote-debugging-pipe`, порт не публикуется. Доступность `figma.com` с этой
  машины нестабильна: в 14:00–15:00 наблюдались 6/6 таймаутов при рабочем
  `example.com`, поэтому канал может вернуть `NAVIGATION_FAILED` — это сетевой
  блокер, а не дефект инструмента. Измеряемые свойства узла берутся вторым
  каналом — `figma_read.py properties` через Figma REST
  (`X-Figma-Token`), токен читается из `figma_token` в `.env` и никогда не
  печатается; без токена возвращается `NO_FIGMA_TOKEN`. Это снимает зависимость
  от браузера и нестабильного домена для измерений.
- **18.09.2026. OCR.** Установлен tesseract `5.5.3` с пакетом
  `tesseract-lang` (162 языка, включая `rus` и `eng`), через него работает
  `document_artifacts.py ocr`. Apple Vision как провайдер отклонён: на этом ПК
  он поддерживает только `en-US, fr-FR, it-IT, de-DE, es-ES, pt-BR`, и без
  языковой модели кириллица распознаётся латинскими похожими буквами
  («Отчёт» → `OTueT`) — то есть даёт правдоподобный, но неверный текст. Перед
  OCR проверяются языковые данные tesseract: отсутствующий язык даёт typed gap
  `NO_OCR_LANGUAGE`. `ocrmypdf` и ghostscript не ставились: они нужны только для
  поискового PDF со слоем текста, а не для чтения скана.
- **18.09.2026. Python-зависимости документного конвейера.** В `.venv`
  добавлены `python-docx`, `openpyxl`, `python-pptx` (объявлены ранее),
  `xlrd` (legacy `.xls`), `defusedxml` (безопасный разбор недоверенных OOXML) и
  `reportlab` (генерация PDF с нуля); `pypdf` и `Pillow` уже были. Манифест —
  `requirements-tools.txt`, соответствие `.venv` проверяет
  `scripts/tests/test_tools_requirements.py`.
- **18.09.2026. Браузеры Playwright в двух venv расходятся.** `slider-autotests/.venv`
  (playwright 1.58) ждёт `chromium_headless_shell-1208`, а control-plane `.venv`
  после `playwright install chromium` получает `…-1228`. Установка одной сборки не
  покрывает вторую, поэтому перед UI-прогонами проверяйте наличие нужной версии в
  том venv, из которого запускаются тесты, и при необходимости выполняйте
  `playwright install chromium` именно в нём.
- **19.09.2026. Деплой-вебхук Editor (обновлён 25.09.2026).** Ручной запуск сборки
  Редактора:
  `http://193.168.3.106:8001/docs#/default/run_bash_script_bash__script_name__post`
  (POST `/bash/{script_name}`, скрипт `editor-build.sh`). Адрес внутренний,
  без внешней публикации. Скрипт запускается в фоне (`Popen`,
  `start_new_session=True`), ответ возвращается сразу после старта процесса,
  результат сборки приходит в Telegram. Поддерживаются query-параметры
  `frontend_commit` и `backend_commit`: указанный хеш перед сборкой переключает
  соответствующий репозиторий (fetch + reset --hard на этот commit); без
  параметра выполняется `git fetch origin && git reset --hard origin/stage`.
  Несуществующий хеш даёт FAIL в Telegram. Это позволяет затемплейтить на olddev
  ветку задачи (`frontend_commit=<sha>`) до merge в `stage`. Обычный деплой
  Редактора по-прежнему идёт через merge в `stage` и хук `build.sh` с
  юнит-тестами; вебхук — основной путь выборочной проверки ветки и актуализации
  после обновления бэка.
- **19.09.2026. Figma без VPN.** Домен `figma.com` с этого ПК доступен
  нестабильно (без VPN периодически не резолвится), тогда как `api.figma.com`
  работает всегда — браузерный Figma-канал (`figma_read.py readiness`) может
  отдавать `NAVIGATION_FAILED` при рабочем REST-канале; это не дефект
  инструмента. Браузерный канал использовать только при доступном домене,
  измерения — через REST по токену.
- **22.09.2026. Rstest и sandbox bind.** При запуске unit-тестов Editor из
  ограниченного процесса Rstest иногда получает `EPERM` на bind
  `0.0.0.0:3000`. Повторный запуск с разрешённым сетевым процессом проходит
  штатно; это локальное ограничение запуска, а не ошибка теста или продукта.
- **23.09.2026. Системный Chrome может блокировать автономный UI-прогон.** На
  этом ПК периодически появляется модальное окно macOS «Приложение Google
  Chrome неожиданно завершило работу». Пока пользователь не закроет его,
  повторный запуск не является автономным и не доказывает стабильность
  инструментария. Для сценариев без требования к существующей браузерной
  сессии использовать отдельный bundled Playwright Chromium в headless-режиме.
  После одной автоматической попытки восстановления повторное появление окна
  классифицировать как `BLOCKED BY ENV` с зависимостью от действия пользователя,
  а не как продуктовый дефект.
- **25.09.2026. Глобальные плагины OpenCode.** Через
  `opencode plugin <module> --global` на этот ПК установлены сторонние плагины
  OpenCode (глобальный конфиг `~/.config/opencode/opencode.jsonc`):
  `@tarquinen/opencode-dcp` (dynamic context pruning, AGPL-3.0),
  `opencode-ignore` (ограничение доступа агента к файлам, MIT),
  `opencode-pty` (интерактивный PTY, MIT). Источник — маркетплейсы
  `opencode-plugin-market.web.app` (живой каталог, CLI `ocx`) и `opencode.cafe`
  (live-каталог пуст, данные лежат в репозитории). `opencode-tokenscope` в npm
  отсутствует, `@zenobius/opencode-background` (alpha) не ставился. Это локальная
  клиентская настройка: в проектный `opencode.json` и tracked-контур не
  выносится (портативность и паритет Codex/OpenCode). Историческая проверка запуска выполнена без ошибок плагинов;
  повторный запуск допустим только по прямому запросу пользователя в указанной
  им ранее использованной сессии с вручную настроенной моделью.
- **25.09.2026. Локальный Playwright MCP вместо remote.** Корпоративный плагин
  по умолчанию грузит remote-MCP `playwright` (`loaded ... mcp:["playwright",
  "context7","z.ai"]`), который на этом ПК стабильно недоступен
  (`server unavailable ... key=playwright type=remote status=failed`) и даёт
  регулярные таймауты. В проектном `opencode.json` ключ `playwright` переопределён
  локальным stdio-сервером
  `npx -y @playwright/mcp@latest --headless --isolated --no-sandbox
  --viewport-size 1920x1080` (официальный пакет Microsoft). Проверено в новой
  сессии: `browser_navigate` + `browser_snapshot` на `example.com`.
  Требуется Node/npx и браузеры Playwright (есть в
  `~/Library/Caches/ms-playwright`). Ключи `context7` и `z.ai` не трогались.
- **25.09.2026. GitLab MCP: Bearer-токен, без OAuth.** Сервер
  `https://mcp.example.internal/gitlab` (`gitlab-mcp 1.28.1`) не является
  OAuth-сервером: `/.well-known/oauth-authorization-server` отдаёт `404`, а
  `POST` без токена — `401`. Доступ даёт только заголовок
  `Authorization: Bearer <token>`. Поэтому команда `opencode mcp auth gitlab`
  неприменима и завершается ошибкой
  `HTTP 404: Invalid OAuth error response ... nginx 404 Not Found`: OpenCode
  пытается OAuth-discovery на неподдерживающем его endpoint. В проектном
  `opencode.json` для `gitlab` задан `"oauth": false` (отключает авто-OAuth) и
  заголовок `Authorization: Bearer {file:.opencode/gitlab-token}`: OpenCode V2
  подставляет содержимое локального ignored-файла (`.opencode/*` исключён в
  `.gitignore`), а не переменную окружения. Файл обновляет лончер
  `scripts/launch-opencode-qa.sh` из проектного `.env` (атомарно, `umask 077`),
  а `scripts/prepare-writer-worktree.sh` связывает его в linked worktree.
  Поэтому штатный `opencode` без лончера тоже получает GitLab MCP, пока файл
  существует; отсутствующий или пустой файл даёт `401`
  (`gitlab SSE error: Non-200 status code (401)`) — это симптом «нет токена», а
  не дефект `opencode.json`. После смены значения в `.env` достаточно запустить
  лончер: он перезапишет файл. Запускать OpenCode только по прямому запросу
  пользователя в указанной им ранее использованной сессии; модель выбирает и
  настраивает пользователь вручную. Проверка токена без вывода
  секрета: `POST https://mcp.example.internal/gitlab` с
  `Authorization: Bearer $gitlab_token` и телом MCP `initialize` → `200`
  `serverInfo.name=gitlab-mcp`.

- **26.10.2026. CLI `opencode` не всегда в PATH git-bash.** Исполняемый файл
  лежит в `%APPDATA%\npm` (`opencode.cmd`); в части shell-сессий после
  перезапуска клиента команда `opencode` не находится. Симптом: `opencode
  service get password`/`opencode reload` падают с «command not found». Обход:
  вызывать по полному пути (`/c/Users/<user>/AppData/Roaming/npm/opencode`).

### Playwright MCP: деградация и штатный standalone-канал (28.09.2026)
- Симптом: локальный MCP playwright (`npx @playwright/mcp`) в длинной сессии
  начинает отвечать таймаутами (`ctx.newPage()`, `page.goto('file://…')`,
  `browser_snapshot`), а в `run_code_unsafe` недоступны `require`/`fs`
  (ESM-контекст сервера). Зависшая вкладка с `beforeunload`-модалкой блокирует
  навигацию всего контекста (включая `page.goto` к токен-файлу).
- Recovery-правила: не повторять вызовы к зависшему процессу; подключать
  `page.on('dialog', d => d.accept())` заранее; локальные файлы не читать через
  `page.goto('file://…')` в активной вкладке — файловый доступ MCP ограничен
  рабочим каталогом репозитория и `.playwright-mcp` (тестовые документы класть в
  `.playwright-mcp/`); токены передавать через `context.addInitScript` из
  локального helper-скрипта, не через file://-навигацию.
- Штатный fallback (проверен): standalone Playwright из
  `slider-web-control-plane/.venv` (Python) или
  `slider-autotests/node_modules/playwright` (Node): headless chromium,
  `accept_downloads=True`, собственные пути download/video в
  `.reports/<task>/video/`. Рабочие примеры удаляются вместе с каталогом задачи
  после приёмки; используйте приведённый рецепт как шаблон.
- Первая деградация инструмента — сразу `tool_health_receipt` (симптом, recovery,
  evidence повторного запуска) и переключение на standalone, а не серия повторов.

### Обязательный source pre-execution gate: удалён (28.10.2026)

- Плагин `.opencode/plugins/source-gate.js`, его конфиг `.opencode/source-gate.json`
  и тест удалены: обязательный gate на поисковые receipts больше не существует,
  source discovery идёт по `graphify-first`.
- Исторический контекст (30.09.2026): gate блокировал разрешённые операции
  (`git status/log/fetch/push`, фильтры конвейера `| head`, `sed -i`, `ls` вне
  проекта, локальные `node`-скрипты), потому что искал имена инструментов в
  любой позиции команды. Классификация по сегментам снизила ложные блокировки,
  но плагин оставлен не был.

- **01.10.2026. Устаревший `/Volumes/SliderCS/.env` ломал TLS в task-worktree.**
  В корне тома лежал старый `.env` с `SSL_CERT_FILE` на путь до переезда
  (`/home/qa/slider/slider-autotests/.venv/.../certifi/cacert.pem`).
  Task-worktree автотестов не имеет собственного `.env`, поэтому `load_dotenv`
  поднимался на уровень выше и брал значение оттуда: `httpx` падал с
  `FileNotFoundError` ещё на импорте тестов. Тогда в созданные worktree добавили
  симлинки `.venv` и `.env` на основной чекаут, устаревший `/Volumes/SliderCS/.env` удалён (копия —
  в локальном temp), существующие worktree долинкованы. Проверка: в worktree
  `readlink .env` и `readlink .venv` указывают на `slider-autotests`, а импорт
  `config.settings` не меняет `SSL_CERT_FILE` на несуществующий путь.

- **02.10.2026. Кеш шаблонов в task-worktree — реальная копия, не симлинк.**
  UI-тестам нужен `data/template_json_cache/template_1765.json` (путь жёстко задан
  в `tests/ui/test_editor_layers.py`), но картовый генератор
  `scripts/codemap-generate.mjs` читает этот путь как файл и на симлинке-каталоге
  падает с `errno -21 EISDIR`. Для старых worktree использовали копию каталога.
  Сейчас ветки переключаются в основном каталоге с уже настроенными `.venv`,
  `.env` и `data/template_json_cache`; копирование не требуется.
  Проверка: в worktree `readlink data/template_json_cache` → ошибка (это каталог),
  а `node scripts/codemap-generate.mjs --root .` проходит без EISDIR.

### OpenCode: TLS-ошибка и сетевые таймауты (08.10.2026)

- Симптом: при отправке сообщения Codex-модели в TUI OpenCode появилась ошибка
  `unknown certificate verification error`. В том же диагностическом окне
  наблюдались DNS-таймаут `dig` и connect timeout Node к OpenAI. Отдельно Python
  сообщал `unable to get local issuer certificate`.
- Причина: не установлена. Сетевые таймауты подтверждают нестабильность доступа,
  но не доказывают причину TLS-ошибки. Для Python нужно отдельно учитывать
  описанную выше проблему CA-бандла; успешный запрос из другого рантайма не
  доказывает исправность доверенных сертификатов Bun/TUI. Причастность плагина,
  VPN, DNS или цепочки сертификатов пока не подтверждена.
- Что проверено: после сбоя четыре коротких CLI-запроса к `gpt-6.1-sol`
  получили ответ «ПИНГ»; запрос Node к `auth.openai.com` вернул HTTP 200.
  Это evidence восстановления этих каналов в момент проверки, а не проверки TUI.
  Повторная проверка TUI остаётся за пользователем (решение 08.10.2026).
- При повторе: сохранить время, точный текст ошибки, версии OpenCode/Bun,
  состояние VPN и результаты DNS/HTTPS-проверок из того же процесса или
  рантайма. Сопоставить до/после штатного перезапуска клиента. Не отключать
  проверку TLS и не менять авторизацию только на основании сетевого таймаута.
- Повторный вход в настольный Codex также наблюдался; причина отзыва или
  обновления сессии неизвестна. Связь с OAuth-входом OpenCode не доказана.
  Токены и содержимое хранилищ авторизации в журнал не переносятся.

### WSL без пользовательской systemd-сессии: локальный MCP-мост (21.10.2026)

- Симптом: в OpenCode `mcp connect failed`,
  `MCP server process exited with code 1: Failed to connect to bus`.
- Причина: после перезапуска WSL пользовательская systemd-сессия не поднялась
  (`loginctl show-user unix` → `User ID 1000 is not logged in or lingering`),
  поэтому `systemctl --user` в локальном `~/.local/lib/context-wsl/connect.sh`
  завершался с ошибкой, а общий брокер и мост Ollama не запускались. Это
  локальное состояние ПК, а не дефект репозитория.
- Исправление: `connect.sh` (локальный, вне git) при недоступности
  `systemctl --user` поднимает `shared.py server` и `bridge.cjs` напрямую под
  `flock`, затем подключает клиента. Резервная копия — `connect.sh.bak-20261021`.
- Проверка: `codebase_health` → `[OK] External Qdrant`, `[OK] Ollama`;
  два одновременных клиента дают ровно один брокер и один мост.
- Ограничение: без linger сервисы не переживают перезапуск WSL, но поднимаются
  при первом обращении MCP.
- 21.10.2026 linger включён без root (`loginctl enable-linger unix` →
  `Linger=yes`): пользовательская systemd-сессия поднялась, поэтому
  `context-shared.service` и `context-ollama-bridge.service` работают
  под systemd и переживают перезапуск WSL. Fallback в `connect.sh` остаётся
  страховкой для сессии без пользовательского менеджера.

### Переустановка ОС qa-pc: работа без WSL (22.10.2026)

- Симптом: после переустановки Windows второй ПК не поднимал локальные MCP
  (`slider-context`, `playwright`): обёртка
  `scripts/run-opencode-project-mcp.mjs` на win32 жёстко требовала WSL-путь
  чекаута, GitLab MCP отдавал 401 (нет `.opencode/gitlab-token`).
- Решение владельца: WSL и Docker на этом ПК не возвращаются (ресурсы),
  source discovery — нативными инструментами (`graphify-first`; файл гейта
  удалён 28.10.2026).
- Что сделано: в обёртке добавлена нативная Windows-ветка — `slider-context`
  стартует из локального `.venv\Scripts\python.exe`, `playwright` — через
  `npx -y @playwright/mcp@latest` со `shell: true` (уважает `OPENCODE_NPX`);
  неизвестный компонент на нативной Windows даёт типированную ошибку. Контрактные тесты:
  `node scripts/tests/test-opencode-project-mcp.mjs` (10/10). Токен GitLab MCP
  восстановлен в ignored `.opencode/gitlab-token` из `gitlab_token` (`.env`),
  подтверждено `whoami` через MCP. Python 3.12.10 установлен per-user, созданы
  `.venv` в control-plane и `slider-autotests`; на Windows интерпретатор —
  `.venv\Scripts\python.exe`, а не macOS `./.venv/bin/python`. Старые записи
  выше про WSL-мост считаются историческими для этого ПК.
- Проверка: smoke initialize обоих MCP (`slider-context` PASS), совпадение
  `main` с `origin/main`, чистый `git status`.

- **23.10.2026. Git-bash на этом ПК: экранирование и запуск фоновых процессов.**
  Симптомы и решения (все проверены в реальных сценариях):
  1. `node` `spawn(..., {shell: true})` из git-bash падает
     (`spawn cmd.exe ENOENT`) — фоновые серверы запускать самим bash
     (`cmd > log 2>&1 & echo $! > pid`), а не из node.
  2. Аргументы Windows-CLI, начинающиеся с `/` (`/create`, `/api/config`),
     MSYS превращает в `C:/Program Files/Git/...` — префикс
     `MSYS_NO_PATHCONV=1`.
  3. `$var` в `powershell -Command "..."` съедается bash-двойными кавычками —
     писать `.ps1`-файл и запускать `powershell -File`.
  4. Кириллица в `curl -d '...json...'` ломает UTF-8 (OEM-кодировка консоли),
     а `\\` в JSON схлопываются слоями кавычек (даёт фальшивый
     `Path is not absolute` 500 на `POST /api/session`) — JSON-пейлоады писать
     через `node -e ... writeFileSync` в файл и передавать `curl -d @file`; в
     JS-коде внутри heredoc использовать прямые слэши (`C:/Users/...`).
  5. `.venv` в linked worktree отсутствует — python-тесты запускать бинарником
     venv основного чекаута
     (`C:/home/qa/sliderCS/slider-web-control-plane/.venv/Scripts/python.exe`).
  6. `session_move` в worktree не перезапускает MCP-серверы сессии: Сократ
     недоступен (typed reason `tool-unavailable`, полный реестр пуст), а
     MCP-серверы продолжают работать со старым конфигом. Обновлённый конфиг
     подхватывается командой `opencode reload`.
  Как проверить: любой из сценариев выше повторить после переустановки ОС —
  симптомы воспроизводятся стабильно.

- **26.10.2026. Брандмауэр Windows блокирует входящий ICMP.** Симптом: с Mac
  `ping 127.0.0.1` даёт 100% потерь, и это ошибочно читается как «ПК
  недоступен» — при этом TCP-порты отвечают. Причина: правила
  firewall на этом ПК разрешают TCP, но входящий ICMP не разрешён. Что
  сделано: доступность пира проверять TCP-пробами
  (`curl -m 4 http://<peer>:<port>/status`), а не ping'ом; ARP-таблица для
  поиска пира по соседям остаётся рабочим (именно так был найден новый адрес
  127.0.0.1).

- **28.10.2026. Docker и OrbStack удалены с qa-mac.** Проекты перестали
  зависеть от контейнеров, а локальный Docker держал только сервисный контейнер
  поискового индекса. Удалены: контейнер поискового индекса, образы `qdrant/qdrant` и
  `slider-editor-build-base`, том поисковых данных (30.55 GB), build cache
  (25.7 GB), cask OrbStack вместе с `/Applications/OrbStack.app`, CLI `docker`,
  `docker-compose`, `orb`, `orbctl`, `kubectl`, launchd
  `dev.orbstack.OrbStack.privhelper` и легаси `com.docker.socket`, данные
  `~/.orbstack`, `~/OrbStack`, `~/.docker`, блоки Docker/OrbStack в `~/.zshrc` и
  `~/.zprofile`. Освобождено ≈26 GB.
  MCP: в `~/.codex/config.toml` блок устаревшего поискового MCP закомментирован
  (был `required = true` и ломал старт клиента), в
  `~/.config/opencode/opencode.jsonc` — `enabled = false`; резервные
  копии `*.bak-remove-docker-20261028T075529` сохранены намеренно. Ограничение:
  `~/Library/Group Containers/HUAQ24HBR6.dev.orbstack` защищён TCC и не удаляется
  без Full Disk Access. Также на ПК нет `ripgrep` (`rg: command not found`) —
  поиск по исходникам идёт через `grep`.
  Проверка: `which docker` → not found, `brew list --cask` → только `codex`,
  `lsof -nP -iTCP:16333 -sTCP:LISTEN` пуст.

- **28.10.2026. Конвертер на olddev: пер-пользовательский лок и 429.**
  Симптом: `POST /pptx_to_web/api/convert` возвращает 429
  `{"success":false,"error":"Too Many Requests. Expires at: <ms>"}` на всех
  запросах после первого. Причина: лок конвертации в Redis на пользователя —
  новый convert запрещён, пока есть незавершённая конвертация либо завершённая
  менее 2 минут назад; `Expires at` — момент истечения TTL ключа пользователя
  (на практике до ~10 минут). Воспроизведено трижды после батчевого прогона
  конвертерных тестов (`large.pptx` 51,9 МБ, `oversized.pptx` 70,7 МБ).
  Что сделано: повторные прогоны разнесены по времени и по аккаунтам
  (`QA_ACCOUNT=VALID|SECOND|THIRD` в `slider-autotests/.env`). Как проверить:
  после батча выждать TTL + 2 минуты либо взять другой аккаунт.
  Это не дефект 28928; UX-риск (понятность сообщения 429 при повторном импорте)
  остаётся кандидатом в отдельную задачу.

- **16.11.2026. OpenCode 2.3.0: гонка RPC у плагина opencode-dcp и уход проектных
  плагинов из реестра после `opencode reload`.**
  Симптом 1 (intermittent, сторонний плагин): TUI-setup DCP вызывает
  `client.status()` до регистрации серверной части RPC `dcp`; сервер бросает
  `RPC is unavailable: dcp`, reconciliation репортит
  `plugin operation failed stage=setup role=cli`, плагин TUI-диалогов DCP не
  подключается до следующего старта. Воспроизведение редкое (3 подряд прогона
  2026-11-16 — чисто; исторический случай 2026-11-12 в логе). Лечение:
  перезапуск сессии/сервера; правка кэша стороннего пакета не делается,
  версия 3.2.0 — последняя. Кандидат на issue upstream
  (Opencode-DCP/opencode-dynamic-context-pruning).
  Симптом 2 (локальный сервис): после правки подключения плагинов и
  `opencode reload` работающий сервис `opencode serve --service` теряет из
  реестра все локальные плагины проекта (`.opencode/plugins/*.js`: agent-telemetry,
  figma-context-gate, skill-router) — остаются только config-driven
  (`openai-account-groups`, example-org, dcp). Свежий запуск сервера rediscovery
  выполняет корректно. Лечение: рестарт сервиса (новая сессия).
  Проверка: `opencode api GET "/api/plugin?location.directory=<путь проекта>"`.
