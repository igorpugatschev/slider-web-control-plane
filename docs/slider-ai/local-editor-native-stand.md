# Нативный локальный стенд редактора (qa-pc2, режим 1)

Статус: запуск приостановлен — локальный стенд не использовать до отдельного
распоряжения пользователя. Владелец: qa-pc2. Справочная конфигурация сохранена;
основной [маршрут QA](editor-qa-levels.md) начинается на olddev.

## Назначение и границы

Для назначенного пакетного маршрута применяется
[локальная интеграция → stage → olddev](local-stage-regression.md): собственные
merge допускаются только в отдельном disposable-клоне с историей. Ограничения
исходного product-клона и различие локального PASS со стендовым сохраняются.

- Локально поднимается **только фронт редактора** (`yarn dev`). Бэкенд,
  PostgreSQL, Redis и данные презентаций — на **olddev** через dev-proxy.
- Под «dev-сервером» всегда понимается `staging.example.internal`.
  `dev.example.internal` — приёмочный стенд тимлида: в PROXY_URL и примерах не
  использовать.
- Продуктовый репозиторий `slider-web-editor` — read-only: агент не создаёт
  ветки, файлы и коммиты. Единственное одобренное исключение — untracked
  `.env.local`. Замечания к документации продукта передаются разработчикам
  текстом, не правками.
- Описанный `yarn dev` не является production-сборкой. Обязательная
  трёхуровневая схема отменена; этот runbook не разрешает локальный запуск.

## Одноразовая установка (выполнена 2026-10-23)

- Переносимый Node **v22.22.0**:
  `C:\Users\qa\sliderCS\runtimes\node-v22.22.0-win-x64` (zip с nodejs.org,
  SHA256 сверен по SHASUMS256). Системный Node (v22.23.4) не заменялся —
  важен именно точный v22.22.0: на других версиях исторически падали
  юнит-тесты.
- yarn 1.22.22: `corepack enable && corepack prepare yarn@1.22.22 --activate`
  внутри переносимого каталога (shims пишутся в свою папку; в системный
  `C:\Program Files\nodejs` corepack без админ-прав падает с EPERM).
- `yarn install` — успешно (~745s). Optional-модуль `canvas` не собрался
  (нет Visual Studio C++ Build Tools) — yarn помечает как безопасно
  игнорируемый; на юнит-тестах не сказалось.
- Верификация версии Node: `yarn test:unit` — 375 файлов, 4517 тестов, все
  PASS (~3м12с).
- `.env.local` создан в корне репозитория редактора (игнор через
  `.gitignore: *.local`), фактический состав:

```dotenv
VITE_OUT_DIR="dist/"

PUBLIC_USE_AUTH=true
PROXY_URL=https://staging.example.internal

PUBLIC_LLM_MODEL=
PUBLIC_TEMPLATE_CHANGE_TEXT_MODEL=
PUBLIC_GIGACHAT_BATCH_TEXT_MODEL=GigaChat-2-Max
PUBLIC_LLM_STRICT_SCHEMA_MODELS=gpt://,yandexcloud/,slidergpt
PUBLIC_LLM_LOGS=false
```

## Запуск и health-check

```bash
export PATH="/c/home/qa/sliderCS/runtimes/node-v22.22.0-win-x64:$PATH"
cd /c/home/qa/sliderCS/slider-web-editor && yarn dev
```

- Порт **3010** (`rsbuild.config.ts: server.port`), а не 3000, как написано
  в README редактора.
- Health-check: `curl -s -o /dev/null -w "%{http_code}" http://localhost:3010/`
  → `200`; `.../auth` → `308` (redirect от olddev — прокси жив).
- После изменения `.env.local` нужен полный перезапуск `yarn dev`.

## Параллельные инстансы и тестовые аккаунты

Одновременно допустимы **до трёх** локальных фронтендов разных версий: каждая
задача получает свой рабочий клон, свой `.env.local` (прокси-цель у всех одна —
olddev) и свой порт. Два `yarn dev` из одного клона не запускать: они делят
`.env.local` и rspack-кэш.

| Слот | Порт | Аккаунт | Назначение |
| --- | --- | --- | --- |
| 1 | 3010 | `VALID_*` | первая задача |
| 2 | 3011 | `SECOND_*` | вторая задача |
| 3 | 3012 | `THIRD_*` | третья задача |

- Для тестов используются только эти три аккаунта; четвёртый слот не заводится
  и не резервируется.
- `QA_CONTENT_*`, `ADMIN_*`, `EMPTY_*` — **служебные**: вызываются только своими
  модулями (`tests/conftest.py`, `tests/test_db_smoke.py`,
  `tests/ui/conftest.py` и его content-тесты) и не используются как свободный
  аккаунт или параллельный слот.
- Аккаунт — это логин в браузере, а не настройка сборки: сессия живёт в
  `localStorage` своего origin, поэтому `127.0.0.1:3010/3011/3012` независимы.
  Один аккаунт нельзя держать одновременно на двух инстансах или локально и на
  стенде. У разных аккаунтов свои библиотеки презентаций на общем olddev —
  копии автосейва одной задачи не попадают в другую.
- Креды остаются в `slider-autotests/.env`; в `.env.local` редактора и в evidence
  попадает только имя переменной (префикс).
- Evidence прогона фиксирует распределение явно:
  `accounts.parallel_slots: ["VALID", "SECOND"]` и
  `accounts.service: [{ "prefix": "QA_CONTENT", "purpose": "<модуль>" }]`.
  Гейт — `scripts/lib/qa-task-evidence.mjs` (`PARALLEL_ACCOUNT_PREFIXES`,
  `SERVICE_ACCOUNT_PREFIXES`): служебный префикс в слотах, слот без purpose в
  `service`, повтор префикса и четвёртый слот блокируют запуск.

Рабочий клон задачи — disposable-копия точного SHA в ignored-каталоге
control-plane (product-клон остаётся read-only):

```bash
git clone /Volumes/SliderCS/slider/slider-web-editor .reports/qa-editor/<task-id>/editor
git -C .reports/qa-editor/<task-id>/editor checkout <full-sha>
cp -Rc ../slider-web-editor/node_modules .reports/qa-editor/<task-id>/editor/  # APFS clonefile
```

На macOS launcher принимает порт и клон (Windows-эквивалент — тот же
`yarn dev --port` в своём клоне):

```bash
SLIDER_EDITOR_ROOT=.reports/qa-editor/<task-id>/editor sh scripts/native-editor-mac.sh setup
SLIDER_EDITOR_ROOT=.reports/qa-editor/<task-id>/editor sh scripts/native-editor-mac.sh run --port 3011
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:3011/     # 200
```

Границы изоляции: backend, БД и данные у всех инстансов общие (olddev), поэтому
параллельно корректны frontend-only задачи либо задачи с одинаковым
backend-SHA; изменения бэкенда проверяются последовательно. Локальный PASS
каждого инстанса не равен стендовому PASS.

## Два варианта деплоя этапа testing

На этапе `testing` деплой выполняется только по отдельной команде пользователя.
Вариант по умолчанию — `olddev`; `local` (локальный стенд) — только в крайнем
случае по отдельному распоряжению пользователя. Без команды на деплой действует
`WAITING_DEPLOY`.

| Вариант | Команда | Evidence | Что доказывает |
| --- | --- | --- | --- |
| `local` | `sh scripts/editor-deploy.sh --target local --task-id <id> --frontend-sha <sha> --port 3011 [--apply] [--start]` | `deployment.mode=native-local` (нативный стенд) или `docker-sandbox`, `deployment.target=local`, `deployment.receipt=local:<port>-<sha8>` | работает именно этот фронтенд-клон на этом SHA; backend и данные — текущие olddev |
| `olddev` | `sh scripts/editor-deploy.sh --target olddev --frontend-sha <frontend-sha> --backend-sha <backend-sha>` | `deployment.mode=editor-build`, `deployment.target=olddev`, `deployment.receipt=build:<id>` | собран и задеплоен стенд на exact SHA фронта и бэка |

- `--target local` без `--apply` печатает план: клон
  `.reports/qa-editor/<id>/editor`, копирование `node_modules`/`.env.local`,
  порт и receipt. `--apply` выполняет подготовку, `--start` дополнительно
  запускает dev-сервер; подготовка не переключает существующий клон на другой
  SHA и не занимает занятый порт.
- `--target olddev` без `--dry-run` вызывает
  `scripts/editor-build-webhook.sh`; ack/timeout не terminal evidence, нужен
  build receipt и runtime SHA.
- Локальный receipt допустим только в `mode: testing` и не заменяет
  stage-regression: целевой регресс после merge выполняется на подтверждённой
  сборке стенда. Стендовый receipt, в свою очередь, не доказывает локальную
  версию фронтенда.
- Evidence без `deployment.target` для локальных режимов блокируется
  валидатором `scripts/lib/qa-task-evidence.mjs`; для `editor-build` и
  `stage-auto-deploy` поле сверяется с режимом, если указано.

## Вход и работа с презентациями

Логин — локальная форма `/auth/login`, сессия устанавливается через прокси
на olddev (JWT при этом кладётся в localStorage — им же авторизуются
dashboard-API, см. ниже).

С коммита `e7dc4309f` (stage, `builder/proxy.ts`: `proxiedPaths`,
`rewriteProxyResponse`, `absolutizeNextImagePath`) dev-сервер проксирует и
страницы дашборда (`/dashboard`, `/dashboard/presentations|templates|team|
trash|settings`, `/_next`). Локальный стенд повторяет полный продуктовый
флоу (проверено живьём 2026-10-23):

1. после авторизации открывается дашборд (`/dashboard` →
   `/dashboard/presentations`, карточки презентаций, списки — API 200);
2. из дашборда создаётся/открывается презентация
   (`/dashboard/edit_pres?presentation_id=<id>`) — в локальном редакторе;
3. выход из редактора возвращает на дашборд.

Прокси-цель — `staging.example.internal`. Вне прокси остался `/plans`
(редирект лицензии из `main.tsx`) — на локальном стенде этот путь не
обслуживается.

## Сохранение — факты разбора (2026-10-23)

- Ctrl+S забинден: `useInitHotkey.ts` → `'mod+s': save` → `savePresentation()`.
  (`useHotKey.ts` со своим `save` — мёртвый код-заглушка, не используется.)
- Два endpoint-а (`services/api/export.ts`):
  - `POST /api/rest_presentation` — `mode:get` загрузка и `mode:set`
    сохранение презентации целиком;
  - `POST /api/slider_web/export` — слайд-уровень: обложки и скриншоты
    (`action: save/move/add/delete`).
- **Копию при сохранении создаёт бэкенд**: `mode:set` на id_pres=15200 вернул
  `{"presentation_id":16927,"success":true}` — фронт принял новый id и
  переписал URL. Почему бэкенд копирует (владелец, состояние презентации или
  политика черновиков) — вопрос разработчикам; это поведение бэкенда, оно
  одинаково проявится и на стенде, прокси его просто транслирует.
- После открытия презентации автосейв срабатывает **без правок пользователя**
  (стек действий `SlideStore.actionStack` обрабатывает `savePresentation`) —
  только что открытая презентация может сразу скопироваться на бэкенде.
- Следствие: активная локальная работа плодит **копии презентаций на общем
  olddev**. Учитывать при чистке тестовых данных.

## Воркэраунд для ИИ-сценариев (приём пользователя)

ИИ-генерация падает на презентации без шаблона («Шаблоны не найдены»):
пайплайн строит промпты от структуры шаблона
(`BuildPromptUseGeneration.js`, `TemplateStore.list`). Приём для локальной
проверки ИИ-сценариев:

1. На olddev завести пустую презентацию с нужным шаблоном (эталон).
2. Размножать её штатным механизмом копирования презентаций на olddev —
   копии попадают в БД.
3. Открывать копии локально по `presentation_id` и проверять ИИ-сценарии
   на подготовленном шаблонном контексте.

### Механика «новая презентация из шаблона» (разбор 2026-10-23)

- Шаблон = презентация с `isTemplate=true` и `templateList` (editor:
  `saveAsTemplate` собирает структуру клиентски; «мои шаблоны» дашборда —
  такие презентации, в карточке `web_id` = id презентации-носителя).
- Отдельного endpoint «создать из шаблона» нет: и «Дублировать» шаблона,
  и «Создать новую презентацию» из карточки шаблона опираются на
  дублирование носителя — `POST /api/v1/dashboard/template/duplicate
  {id_pres: web_id}` (аналогично `presentation/duplicate`). Готовые и
  свои шаблоны — `GET /api/v1/dashboard/templates` (пагинация) + категории
  `/api/v1/template/category`.
- Редакторные маршруты: `edit_pres?presentation_id=` — обычная презентация;
  `edit_web_template?presentation_id=` — режим редактирования шаблона
  (в т.ч. `presentation_id=0` для нового).
- **Dashboard-API доступен с локального стенда** (проверено живым циклом
  2026-10-23): логин редактора кладёт JWT в localStorage
  (`access_token`/`refresh_token` на origin localhost:3010). Запросы к
  `/api/v1/dashboard/*` через прокси с заголовком `Authorization: Bearer
  <access_token>` работают. Голый fetch без заголовка получает
  `401 Access is denied` — не считать это границей стенда.
- Живо проверенный цикл получения презентации из шаблона:
  1. `GET /api/v1/dashboard/templates?page=1&limit=10` (Bearer) → 200,
     шаблон «Новый шаблон» id=1336, web_id=16855;
  2. `POST /api/v1/dashboard/template/duplicate {"id_pres":16855}`
     (Bearer) → 200, создана копия id=1350 «Копия Новый шаблон»,
     web_id=16929;
  3. `edit_pres?presentation_id=16929` локально → 200, редактор открылся
     со слайдами шаблона.
- Следствие для автотестов: fixture «новая презентация из шаблона»
  создаётся двумя fetch-запросами из контекста локальной страницы
  (токен берётся из localStorage), без UI дашборда.

## Ограничения и паритет-риски

| # | Ограничение | Следствие |
| --- | --- | --- |
| 1 | ИИ-генерация на презентации без шаблона падает («Шаблоны не найдены») | Новые/пустые без шаблона — через воркэраунд ниже или на olddev |
| 2 | `IS_GIGACHAT_SANDBOX = import.meta.env.DEV` — локально всегда true | LLM-маршрутизация локально может идти по sandbox-ветке; ИИ-поведение не паритетно стенду |
| 3 | Websearch выключен (`PUBLIC_HAS_WEBSEARCH=false`), `canvas` не собран | Эти зоны вне локального контура |
| 4 | Dev-сборка rspack (lazy compilation, all-in-one chunk, sourcemap) | Сборочные дефекты прода локально невоспроизводимы |
| 5 | ws-прокси не настроен (`ws: true` отсутствует) | Реалтайм-механики через websocket локально не работают |
| 6 | CRLF-шум снапшотов после тестов (autocrlf) | Не дефект; фантомный dirty-state при проверке чистоты репо |
| 7 | `/plans` не проксируется | Редирект лицензии из редактора ведёт в никуда |

Диагностический шум, не связанный со стендом: React-предупреждения о
`data-testResolution`/`data-dataIsModificated` (camelCase-пропсы в DOM) и
404 на отсутствующих медиа-файлах данных olddev.

## Профиль для автотестов

С коммита `e7dc4309f` локальный стенд и olddev функционально эквивалентны
для редакторных сценариев (дашборд + редактор + сохранение через прокси).
Сценарии проектируются **одним набором «стенд редактора»** с параметром
окружения — базовый URL: `http://localhost:3010` или
`https://staging.example.internal`. Различаются только данные аккаунта и
sandbox-флаг ИИ (см. ограничения). Копии презентаций и шаблонов для
прогонов создаются штатным дублированием (`dashboard/template/duplicate`,
`presentation/duplicate` — доступны в обоих окружениях), id копий — в
fixture. Финальный вердикт по задаче — по-прежнему на olddev/stage с
frozen SHA.

## Замечания разработчикам (передать, не править самим)

`README.MD` и `.env.local.example` редактора устарели: порт 3010, а не 3000;
`USE_AUTH=1` не читается — нужен `PUBLIC_USE_AUTH=true` (значение — литерал
`true/false`); примеры указывают на `dev.example.internal` вместо фактического
дефолта `staging.example.internal`; не описано поведение локального режима
(сразу редактор, презентация без шаблона, падение ИИ-генерации). Отдельный
вопрос: политика copy-on-save на `rest_presentation mode:set` (evidence:
15200 → 16927) — задокументировать или подтвердить ожидаемость.
