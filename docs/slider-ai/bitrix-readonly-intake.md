# Read-only intake карточек Slider AI из Bitrix24

## Назначение

Скрипты дают агентам три согласованных read-only уровня:

- канонический HTTP API reader одной командой без запуска Chrome;
- авторизация и визуальная проверка в Codex In-app Browser;
- Chrome/DOM transport только для диагностики расхождения API и UI либо
  редкого обновления secure storage state.

Канал не пишет комментарии, не меняет статус и не выполняет другие действия в
Bitrix24. На входе разрешены оба штатных UI-маршрута карточки Slider AI:

```text
https://tracker.example.internal/workgroups/group/16/tasks/task/view/<ID>/
https://tracker.example.internal/company/personal/user/<USER_ID>/tasks/task/view/<ID>/
```

Персональный маршрут немедленно канонизируется в URL группы `16`. Query,
fragment, другой host и другая рабочая группа остаются запрещены.

## Локальные секреты

Автоматический bootstrap читает только:

```text
bitrix24_login
bitrix24_password
```

из указанного локального `.env`. Значения не выводятся. В Git не коммитятся ни
`.env`, ни cookies, ни Playwright storage state.

Сессия хранится по умолчанию:

```text
~/.codex/browser-state/slider-ai-bitrix.json
```

Файл создаётся с правами `600`. Он является credential и не должен попадать в
`.reports`, логи или сообщения. Storage state сохраняет cookies, local storage
и IndexedDB, потому что Bitrix24 использует их совместно для восстановления
авторизованного SPA-контекста.

## Первичная авторизация

### Codex In-app Browser

Если task URL во встроенном браузере открыл login-page, агент импортирует
локальный модуль в том же Node REPL, где получен объект `Tab`, и выполняет одну
recovery:

```javascript
const bitrixAuth = await import(
  "/Volumes/SliderCS/slider/slider-web-control-plane/scripts/bitrix-iab-auth.mjs"
);
const result = await bitrixAuth.authenticateBitrixIab({
  tab,
  taskUrl,
  envPath: "/Volumes/SliderCS/slider/slider-web-control-plane/.env",
});
```

Модуль:

- допускает только exact task URL группы Slider AI;
- локально читает `bitrix24_login` и `bitrix24_password`;
- проверяет единственность видимых login/password полей;
- авторизует ту же IAB-вкладку;
- подтверждает возврат на exact task URL;
- возвращает только безопасный статус, task ID и URL.

Credentials не передаются через prompt, не печатаются и не сохраняются.
Штатного API импорта Playwright `storage_state` в Codex In-app Browser нет,
поэтому cookies между browser contexts не копируются.

Если same-tab recovery не вернула полный DOM карточки, агент автоматически
переходит к канонической команде ниже. Login-page, отсутствующая IAB-сессия или
недоступный DOM сами по себе не являются terminal blocker.

### Канонический HTTP API reader

Одна команда использует cookies существующего secure storage state, получает
CSRF из ответа Bitrix и читает `tasks.v2.Task.get`, затем весь task chat через
постраничные `im.v2.Chat.Message.list/tail`. Браузерный процесс не запускается:

```bash
./.venv/bin/python scripts/bitrix-task-read.py \
  --task-url https://tracker.example.internal/workgroups/group/16/tasks/task/view/28276/ \
  --resolve-linked-context \
  --output .reports/bitrix-intake/28276.json
```

Вместо `--task-url` можно передать чистый числовой ID: `--task-id 28276` —
он канонизируется в тот же group-16 URL (`resolve_task_id`, GET-only
allowlist). Аналогично `context_fetch.py fetch` принимает числовой ID вместо
ссылки. Невалидный ID — typed gap `BITRIX_TASK_ID_INVALID` / `BAD_TASK_ID`,
а не догадка.

`https://auth2.bitrix24.net` разрешён только как corporate auth/redirect host.
Он никогда не считается task source: успешный intake подтверждается только
возвратом на exact task URL `tracker.example.internal`.

Если session истекла, reader выполняет не более одной auth recovery и после
неё заново читает данные через HTTP API. Предпочтительный интерактивный способ
обновления — Codex IAB. Низкоуровневый Chrome bootstrap сохраняется для
диагностики. Ручной режим допустим
только если автоматическая авторизация доказанно не поддерживает фактический
corporate auth flow; он не является default step:

```bash
./.venv/bin/python scripts/bitrix-auth-bootstrap.py \
  --manual \
  --task-url https://tracker.example.internal/workgroups/group/16/tasks/task/view/28276/ \
  --env-path .env
```

Сессия сохраняется только после возврата на exact URL карточки исходного
портала. Task ID внутри OAuth `redirect_uri` не считается авторизацией.

## Получение task context

Успех требует полного readiness contract:

- exact task ID и URL;
- authenticated portal;
- title и загруженное description;
- загруженный comments container и завершённый проход виртуализированного чата;
- загруженный attachments context.

Пустой список комментариев или вложений допустим только при доказанно
загруженном соответствующем контейнере/контексте.

Пустое описание допускается только для HTTP API при `description_status:
empty_confirmed`, совпадении task ID и серверного `descriptionChecksum` с
SHA-256 пустой строки. Отсутствие поля, несовпадающий checksum и незавершённый
чат остаются блокерами. Это доказательство получения пустого поля, не готовности
требований: oracle извлекается из обсуждения, вложений и связанных карточек.
Проверка: `./.venv/bin/python -m pytest scripts/tests/test_bitrix_readonly_intake.py scripts/tests/test_bitrix_rest_read.py -q`.

### Delta manifest для повторного intake

Канонический JSON карточки используется как source inventory единого QA
task-state. Для каждого элемента сохраняются стабильная provenance и SHA-256:

- описание карточки;
- comment/message ID, timestamp и hash текста;
- attachment ID или устойчивый составной ID, filename, media type и hash;
- media analysis status и связанные scenario IDs;
- Wiki/Figma link и resolution status.

При повторном intake сравнивать manifest и анализировать только новые либо
изменённые элементы. Удалённые элементы помечать как source delta, а не молча
исключать. Page-wide assets и Bitrix theme media не включать в manifest.

Bitrix загружает карточку и task chat асинхронно. Reader ждёт продуктовые DOM-
признаки готовности до 60 секунд и не заменяет их фиксированным `sleep`.

### Обязательный проход виртуализированного чата

Одного snapshot DOM недостаточно: Bitrix первоначально показывает только
видимое окно переписки. Для полного context intake:

1. Найти `.bx-im-dialog-chat__scroll-container` и перейти в начало чата через
   нативный `scrollTo`. В Codex IAB `scrollTop` может быть read-only proxy,
   поэтому прямое присваивание не является переносимым контрактом.
2. Двигаться вниз шагом около `80%` высоты viewport; после каждого шага
   собирать сообщения по `.bx-im-message-base__wrap[data-id]`.
3. Дедуплицировать сообщения по `data-id`, не по тексту: одинаковый текст может
   быть двумя разными комментариями.
4. После достижения низа продолжить до двух одинаковых измерений
   `scrollHeight + messages_seen + media_seen`.
5. Ограничить проход `160` итерациями. Недостигнутый или нестабильный низ —
   `INCOMPLETE_CONTEXT`, а не частично успешный intake.
6. Сохранить `chat_scan`: число проходов, сообщений, медиа и stabilization
   receipt. Пустой чат валиден, если контейнер загружен и проход стабилен.

Сообщение сохраняется структурно: `id`, направление (`self`, `opponent`,
`system`), доступный author, date group, time, основной текст, reply quote и
признак редактирования. Плоский `comments[]` остаётся совместимым представлением,
но анализ и provenance должны опираться на структурный `messages[]`.

### Изображения и видео

Глобальный `pageAssets` не является источником task media. В него попадают
иконки, темы и фоновое видео интерфейса Bitrix; например, `neptune.webm` не
относится к карточке. Media inventory строится только из
`[data-viewer-type]` внутри конкретного сообщения и содержит:

- `data-object-id` как стабильный идентификатор;
- `data-viewer-type` (`image` или `video`);
- `data-title`;
- `data-unified-link` на `/picture/...` для изображения или `/media/...` для
  видео;
- `message_id` для связи с автором, временем и поясняющим текстом.

`data-src`, `data-viewer-preview`, `data-actions` и download URL с query не
сохраняются: они могут содержать временные параметры. Дубликаты удаляются по
`object_id`, а не по имени файла.

Каждое изображение открывается во встроенном браузере по `unified_link` и
проверяется после загрузки viewer. Для видео обязательны duration/resolution и
минимум три визуальные выборки: начало, середина и конец. Для длинного ролика
или смены нескольких сцен добавляются промежуточные точки. Нельзя делать вывод
о звуке, пока аудиодорожка действительно не проверена. Результат анализа
связывается с исходным `message_id`; thumbnail не считается анализом видео.

### Скачивание вложений карточки

`disk`-модуль на портале закрыт для этой сессии: `disk.file.get` возвращает
пустой `data` без `DOWNLOAD_URL`, `disk.attachedObject.get` — code `22002`,
`task.item.getfiles` — `2210204`. Поэтому `fileIds` задачи и bb-code маркеры
`[disk file id=NNN]` разрешаются в read-only ссылку
`/bitrix/tools/disk/uf.php?attachedId=<id>&action=download&ncc=1`: авторизованная
сессия получает байты файла, имя из `Content-Disposition` (`filename*` в UTF-8) и
MIME-тип из `Content-Type`. Это тот же обработчик, которым портал отдаёт
вложение карточки в интерфейсе, поэтому метаданные закрытого disk-модуля
(`NAME`, `DOWNLOAD_URL`) не нужны.

Typed-статусы manifest: `downloaded`, `access_denied` (ответ `401/403` либо
`200` с JSON `{"status":"error"}`, причина сохраняется в `reason`),
`skipped_no_download_url`, `blocked_html_response`, `skipped_oversize`,
`failed_network`, `failed_http`, `failed_write`. `access_denied` не считается
скачанным вложением: это непрочитанный медиа-контекст (`INCOMPLETE_CONTEXT`),
а не успех. Имя файла появляется только при скачивании, поэтому `media_kind`
для `TASK_FILE` определяется после загрузки: видео получает кадры, аудио —
транскрипт.

### Связанные задачи и поля карточки

Внутренние Bitrix URL исключаются из external requirement inventory. Ссылки
вида `/tasks/task/view/<ID>/` собираются отдельно, приводятся к
каноническому URL группы `16`, дедуплицируются по task ID и не смешиваются с
requirement links. Все доступные `[data-task-field-id]` сохраняются в
`task_fields`, чтобы не терять постановщика, исполнителя и другие поля при
изменении раскладки карточки.

## Ошибки

| Статус | Значение |
|---|---|
| `CONNECTIVITY` | Стабильное подключение не подтверждено после одного read retry |
| `AUTH` | Credential bootstrap или повторная авторизация не завершились |
| `INCOMPLETE_CONTEXT` | После одного read retry карточка не дала полный context |
| `BITRIX OUTPUT BLOCKED` | Вывод направлен за пределы ignored `.reports/` |

`BITRIX AUTH REFRESH REQUIRED` является внутренним сигналом canonical CLI:
скрипт сам запускает credential bootstrap и выполняет ровно один повтор чтения.
При `CONNECTIVITY` или `INCOMPLETE_CONTEXT` выполняется один bounded read retry.
Terminal blocker объявляется только после этой recovery с одной из трёх typed
причин. Циклические login, locator или transport retries запрещены.

## Внешние requirement/design sources

Reader извлекает `http(s)` links из description, comments и attachments,
удаляет query/fragment, дедуплицирует URL и сохраняет provenance. Категории:

- `YANDEX_WIKI` — requirement source; ссылка сохраняется в inventory, а
  `scripts/context_fetch.py fetch` читает страницу через read-only REST,
  записывая URL, hash, channel и typed gap в manifest;
- `FIGMA` — public read-only design source без credentials;
- `OTHER` — inventory only, автоматически не открывается.

Если Wiki-ссылка нужна для oracle, перед первым чтением в run проверь
`./.venv/bin/python scripts/yandex_wiki_read.py --mode readiness`. Для clone
нужны `yandex_wiki_oauth_token` с `wiki:read` и `yandex_wiki_org_id` в локальном
`.env`; заголовок организации выбирается по типу организации. Ошибка
`AUTH`/`ACCESS`/`CONNECTIVITY`/`INCOMPLETE_CONTEXT` блокирует только зависимый
Wiki source. Браузер не включается автоматически.
