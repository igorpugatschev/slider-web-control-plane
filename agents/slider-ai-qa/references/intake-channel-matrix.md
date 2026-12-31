# Матрица intake-каналов и возможностей клиента

Канал выбирается под задачу, а не под удобство клиента. Общий контекст
собирается из нескольких взаимодополняющих read-only источников: проектные
Bitrix HTTP API, Yandex Wiki REST и Figma REST дают переносимые структурированные
данные; авторизованный браузер Bitrix и визуальный просмотр Figma добавляют
форматирование, медиа, компоновку и состояния. Ни один канал сам по себе не
доказывает полноту остальных. Для каждого источника сохраняются channel,
provenance, hash/status и расхождения; при конфликте нельзя молча выбрать
один канал или объявить неполный ответ `RESOLVED`. Wiki reader требует OAuth
с `wiki:read` и ID организации. Рабочий результат сохраняется в общей БД,
а ignored bundle остаётся диагностическим экспортом.
Недоступный обязательный шаг
получает typed blocker. Явное ограничение пользователя на канал имеет приоритет
(см. `AGENTS.md`). Выбранный канал и основание фиксируются в state; старые
receipts не доказывают текущую авторизацию.

## Канонический вход для задачи

Локальный поиск связей исходников на qa-mac доступен через штатный
[Graphify MCP](../../../docs/graphify-mcp.md). Подключение проектное;
AST-граф не заменяет intake требований и чтение документации.

Основной рабочий вход — сбор в общую БД по
[контракту QA](../../../docs/slider-ai/slider-autotests/slider-context-storage.md#контракт-qa-вход-работа-навыка-и-выход),
а не разрозненные чтения с единственной копией в stdout:

```bash
./.venv/bin/python scripts/slider_context_collect.py <task-url> --context-home "$HOME/.local/state/slider-context" --scope task:slider-ai:<ID> --session-id <current-session>
```

Сначала подтверди один общий сервис/каталог для всех сессий. Для MCP передай
`scope_id` и `session_id` в `slider_context_fetch_task` и точечные reader-tools.
Нужны квитанции БД; отсутствие gaps у сборщика пока означает `UNKNOWN` полноты,
не готовность продукта. Медиаподготовка не подтверждает смысловой просмотр.

Прежняя файловая команда сохраняется для совместимости и диагностики:

```bash
./.venv/bin/python scripts/context_fetch.py fetch <task-url>
```

Результат — `.reports/context/<task-id>/`: `bitrix.json` (описание, чат задачи,
вложения, ссылки с сохранённым `node-id`), отдельные Wiki-источники, артефакты
макетов и `manifest.json`
с `sha256`, каналом, временем и typed gaps по каждому источнику. Повторный
запуск сравнивает хеши и не перечитывает неизменённое (`changed_sources`);
`--refresh` форсирует перечитывание Bitrix/Figma; Wiki читается при каждом
запуске, чтобы не использовать устаревшее требование. Поля статусов честные: чат отдаёт
`MESSAGES_READ | EVIDENCED_EMPTY | NOT_READ`, вложения —
`FILES_READ | READ_EMPTY | NOT_READ`, поэтому «пусто» отличимо от
«не прочитано». Figma тянется сначала REST-каналом (при `figma_token`), иначе
авторизованным браузером.

Чат задачи читается отдельным каналом: он живёт в мессенджере
(`/online/?IM_TASK=chatNNN`), а встроенная панель страницы задачи может быть
пуста при живом чате. Передавайте ссылки явно:

```bash
./.venv/bin/python scripts/context_fetch.py fetch <task-url> \
  --chat-url "https://<portal>/online/?IM_TASK=chatNNN&IM_MESSAGE=<msg-id>"
```

`scripts/bitrix_chat_read.py` читает историю со скроллом до стабилизации и
возвращает сообщения с id, автором, временем, текстом, ссылками и медиа.

Медиа чата скачивается в живой сессии по `data-src`
(`disk.api.file.download`): `unified link` отдаёт HTML портала, поэтому файл по нему
не получить. Формат определяется по сигнатуре, одноразовые токены в артефакты не
попадают; недоступное медиа помечается typed gap `MEDIA_DOWNLOAD_UNSUPPORTED`.

Атрибуция автора частичная: системные события автора не имеют, поэтому
`author_attribution` бывает `partial`. Статус встроенной панели при пустом
результате — `UNVERIFIED_EMPTY`, а не «пусто»: он не доказывает отсутствие
сообщений.

Отдельный вход нужен, когда Bundle не покрывает шаг: column snapshot, Wiki и
связанные карточки читаются своими каналами ниже.

| Канал | Контракт | Canonical | Fallback | Нет канала в клиенте |
| --- | --- | --- | --- | --- |
| Bitrix карточка: описание, полный чат и inventory вложений | обязателен | `scripts/bitrix-task-read.py --task-url <url>` или `--task-id <id>`: прямой HTTP API, CSRF refresh и pagination без запуска Chrome; bundle — `scripts/context_fetch.py fetch <task-url>` | Codex IAB обновляет авторизацию и проверяет визуальное форматирование; Chrome/DOM верификатор `bitrix-browser-verify.py` — только связь файл↔комментарий и расхождения API/UI, не замена REST | отсутствие IAB не блокирует REST; task-level файлы без метаданных или непрочитанный диапазон → `INCOMPLETE_CONTEXT` |
| Bitrix media completeness | обязателен при наличии media | `scripts/bitrix-media-fetch.py <url\|id>`: скачивает содержимое вложений чата и файлов задачи в `.reports/bitrix-media/<id>/`, кадры видео через ffmpeg, локальные транскрипты звука через faster-whisper (без внешних API); изображения и кадры модель читает напрямую; окружение поднимает `scripts/setup_media_tooling.py`. Файлы карточки (`fileIds`, `[disk file id=NNN]`) скачиваются read-only через `/bitrix/tools/disk/uf.php?attachedId=<id>&action=download&ncc=1` (disk-модуль закрыт: `disk.file.get` без `DOWNLOAD_URL`, `disk.attachedObject.get` → `22002`), имя и MIME берутся из `Content-Disposition`/`Content-Type` | IAB/Chrome — только визуальная перепроверка отдельных вложений и диагностика расхождений | инструментарий отсутствует → `setup_media_tooling.py` (без .venv — `VENV BLOCKED`); `access_denied` и другие не-`downloaded` статусы → непрочитанный медиа-контекст (`INCOMPLETE_CONTEXT`), не product verdict |
| Bitrix linkage-верификация (rendered view) | опционален: спорная связь файл↔комментарий, сложный чат, проверка полноты истории | `scripts/bitrix-browser-verify.py --task-id <id> --output .reports/<файл>.json [--compare-to <rest.json>]`: headless Chrome, history pump докачивает всю историю у верхней границы диалога, снимает сообщения/медиа/файлы со связью `message_id`; `--compare-to` сверяет покрытие с REST-выгрузкой `bitrix-task-read.py` | REST `bitrix-task-read.py` остаётся каноническим инвентарём и текстами; браузер — верификатор и rendered view, скачивание вложений остаётся за `bitrix-media-fetch.py` | чат/карточка не загрузились → `BITRIX TASK INTAKE BLOCKED`; `AUTH REFRESH REQUIRED` → обновить сессию IAB; расхождение с REST фиксировать в evidence задачи |
| Yandex Wiki | обязателен при ссылке | `scripts/yandex_wiki_read.py --mode resolve` через read-only REST; `scripts/context_fetch.py fetch` собирает Wiki links и manifest | браузер только по отдельному явному решению пользователя | нет OAuth/прав → `AUTH`/`ACCESS`; URL отсутствует → `INCOMPLETE_CONTEXT`; транспорт → `CONNECTIVITY`; без автоматического browser fallback |
| Figma | обязателен при `FIGMA_DESIGN` | `scripts/figma_read.py properties <url>` через REST при наличии токена: точный узел, свойства и тексты | визуальный просмотр макета даёт компоновку и состояния; REST-свойства и изображение рассматриваются вместе | без токена → `NO_FIGMA_TOKEN`; недоступный домен → `NAVIGATION_FAILED`, private file → `LOGIN_REQUIRED`, REST 401/403 и CDN 403 → `AUTH`/`ACCESS`, не `RESOLVED` |
| Анализ исходников | обязателен | [Graphify-first](../skills/graphify-first/SKILL.md) для всех моделей и ПК: ensure выбранного source-bound графа, реальный query, точные исходники и Git diff | typed scoped fallback после штатного восстановления; результат сохраняется с точным SHA/path и provenance | наличие MCP не подтверждает freshness; отсутствие дополнительных индексов не блокирует работу |
| Exact diff и attribution | обязателен при наличии MR/commit | GitLab MCP read-first | read-only Git CLI | non-blocking gap: MR/discussions/pipeline/job log отмечаются в `gitlab_evidence` |
| Runtime olddev | обязателен для `testing` | chrome-devtools MCP + изолированный Chrome в debug-режиме | — | без CDP обязательный product oracle недостижим → `BLOCKED` после одной recovery |
| Нативный PowerPoint/системные диалоги | дополнительный, по scope | `scripts/run-agent-desktop.mjs` CLI или штатный MCP; установка/preflight — `scripts/setup-agent-desktop.mjs`, правила — `docs/agent-desktop.md` | ручной сценарий пользователем | отсутствующая установка → `INSTALL_BLOCKED`; нет OS permission → `AUTH_BLOCKED`; неполный AX → testability gap; не замена browser evidence |
| Автоматизация | обязателен при `IMPLEMENT` | `.venv/bin/python -m pytest` в `slider-autotests`, probes через `scripts/runtime_probe_runner.py` | — | отсутствие `.venv` → `VENV BLOCKED`, fallback на системный Python запрещён |

Политика разрешений клиента входит в ту же матрицу: если прогоны
(`.venv/bin/python -m pytest`, `node scripts/*`, `./scripts/*.sh`) требуют
подтверждения на каждый вызов, это фиксируется как трение процесса, а не как
блокер. Запрет `node -e` закрывает только JS-однострочники — пробы оформляются
файлом в ignored `.reports/`.

Ограничения браузерного Figma-канала (проверено на живом файле):

- панель слоёв доступна анонимно: `[data-testid="layer-row"]` и
  `[data-testid$="-layers-panel-row"]` дают имя и node id слоя;
- inspect/Dev Mode закрыт: Figma показывает «Sign up to comment, edit, inspect
  and more», поэтому CSS-значения из панели свойств недоступны;
- chrome-devtools MCP нельзя использовать как CDP-endpoint: он запускает Chrome
  с `--remote-debugging-pipe`, порт не публикуется; `--cdp-url` работает только
  с отдельным Chrome, поднятым с `--remote-debugging-port`;
- Figma CDN блокирует headless по User-Agent: тот же URL с обычной строкой
  Chrome отдаёт 200, а с `HeadlessChrome` — 403 «Request blocked». Поэтому
  ридер запускает реальный Chrome с обычным UA; при 403 канал возвращает
  `WAF_BLOCKED`, при таймаутах — `CONNECTIVITY` после серии повторов.
- доступность `figma.com` с рабочей машины нестабильна: при 6/6 таймаутах
  домена канал даёт `NAVIGATION_FAILED`, и это environment-блокер, а не product
  вердикт.

REST-канал включается токеном `figma_token` в `.env` (создаётся в Figma:
меню аккаунта → Settings → Security → Personal access tokens → Generate new
token; значение показывается один раз). Требуемые scopes: `file_content:read`
(nodes и рендер узла) и `file_metadata:read` (имя и версия файла); опционально
`file_comments:read`, если нужно читать комментарии на канвасе. Scope
`files:read` не используется — deprecated и избыточно широкий. Токен действует
от имени аккаунта, поэтому доступны только расшаренные файлы; истёкший токен
даёт `401 AUTH`, чужой файл — `403 ACCESS`.

Отсутствие канала фиксируется typed причиной (`CONNECTIVITY`, `AUTH`, `ACCESS`,
`INCOMPLETE_CONTEXT`, `ORACLE_GAP`) и не размножается по карточкам: одна
recovery и один повтор, затем `BATCH_READINESS_BLOCKED` либо честный handoff с
gaps.
