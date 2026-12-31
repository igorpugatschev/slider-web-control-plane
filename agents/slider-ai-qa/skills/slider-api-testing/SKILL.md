---
name: slider-api-testing
description: "API automation Slider AI: pytest, HTTPX, Pydantic v2, Allure, auth fixtures, endpoint assertions, collect/run/debug в slider-autotests. Используй этот навык, когда пишешь, ревьюишь или отлаживаешь API-автотесты на pytest, HTTPX, Pydantic v2 и Allure."
---

Этот skill определяет доменные правила API-автоматизации Slider AI.

Для монолита Редактора это вспомогательный слой, а не основной вид
тестирования: REST-кейс допустим только для backend-контракта, доказуемо
независимого от рендеринга (авторизация, валидация, persistence), с причиной в
`layer_reason` тест-кейса; остальные API-вызовы — supporting/read-back и
диагностика внутри E2E-сценария.

## Стек

- Python 3.12+, pytest, HTTPX, Pydantic v2, Allure
- Локальный lifecycle runtime: `https://staging.example.internal`; `dev`, production
  и другие runtime targets недопустимы.
- Конфигурация из `.env` не переопределяет lifecycle runner на другой target.

## Рабочий процесс

Входная модель и permissions читаются из общего slider-context; результаты
фактического запуска и gaps сохраняются с evidence/ACK по разделу «Контракт QA:
вход, работа навыка и выход» в `docs/slider-ai/slider-autotests/slider-context-storage.md`
от корня control-plane. Сохранение не заменяет разрешённый task-specific launcher.

1. Проверь docs/test surface в `slider-qa-docs`, управляющие contracts
   `slider-web-control-plane`, `sdet-reverse-engineering-docs` и Graphify по graphify-first. Исходники
   продукта читать как точное read-only evidence после graph pointers.
2. До изменения автотестов подготовь подтверждённую delta для test cases/test
   data/traceability в `.reports/`; после `APPROVE` опубликуй её владельцу в
   `slider-qa-docs` и заполни `docs_ownership_sync`.
3. Подтверди доступ к единственному lifecycle target:
   `https://staging.example.internal`.
4. Авторизуйся: фикстуры `auth_token`, `second_auth_token`, `admin_auth_token`.
5. Авторизованный вызов выполняй шагом слоя:
   `authorized_get(api_client, "/api/v1/user", auth_token)`. Заголовок
   `Authorization` вручную не собирается; дополнительные заголовки передаются
   тем же вызовом (`headers={"Content-Type": ...}`) и сливаются внутри шага.
6. Напиши/обнови Pydantic модели и pytest tests только в `slider-autotests`.
7. Запусти тесты: `.venv/bin/python -m pytest tests/ -v`.
8. Фильтруй: `.venv/bin/python -m pytest tests/ -k "auth"`.
9. Allure: `--alluredir=./allure-results`, затем `allure serve ./allure-results`.
10. Зафиксируй results: existing/new/regression отдельно.

## Асинхронность и параллельный запуск

Асинхронность обязательна (директива владельца 2026-10-30): новые API-тесты
пишутся `async def` на `AsyncAPIClient` (httpx.AsyncClient с тем же
production guard и auth-шагом) под pytest-asyncio `asyncio_mode=auto`;
независимые запросы и подготовка данных внутри теста идут конкурентно
(`asyncio.gather` с ограничением по лимитам стенда). Suite запускается
параллельно (pytest-xdist) при изоляции: свой аккаунт/токен на worker,
изолированные данные и cleanup; общий изменяемый объект или общий токен
запрещают параллелизм и фиксируются причиной в дизайне. Последовательными
остаются зависимые шаги и конфликтующие изменения. Существующие sync-тесты
мигрируют итерациями по модулям; новый sync-тест без обоснованной причины —
Red Flag.

## Lifecycle и статусы выполнения

Каждый collected pytest node относится ровно к одному lifecycle layer:
`prod_regression`, `stage_delta`, `known_issues` или `quarantine`. Эти markers
описывают контракт и lifecycle теста, а не environment: lifecycle marker не выбирает environment.
Все применимые проверки выполняются локальным pytest
против `https://staging.example.internal`.

- Новый тест текущей принятой stage-задачи начинает как `stage_delta`.
- `prod_regression` подтверждает стабильный production-контракт, но не означает
  production запуск: он выполняется против `https://staging.example.internal` и не
  содержит `xfail`.
- `known_issues` допускает только принятый выпущенный дефект с
  `xfail(strict=True)` и обязательными metadata: task/bug id, причина,
  severity, owner, release decision и дата review.
- `quarantine` предназначен только для доказанно flaky теста с evidence, owner
  и `fix_by`; он не содержит `xfail`.
- Неизвестный failure остаётся `FAILED` до отдельного triage. Нельзя переводить
  unknown, environment issue или flaky в `xfail`.

### Правило `SKIP`

`pytest.skip()` допустим: skip только при доказанном environment/applicability gap:
test contract документированно не применим к фиксированному olddev target и
evidence содержит источник, условие применимости и безопасный reason. Например,
фиксированный контур по документированному контракту не предоставляет optional
интеграцию, которую тест проверяет отдельно.

Ответ `404`, `429`, DB error или timeout сами по себе не доказывают
неприменимость. Ожидаемый по контракту endpoint с `404`, бизнес-регрессия или
неизвестный runtime result остаётся `FAILED`. Доказанная недоступность нужной
инфраструктуры, credentials, DB, сети или provider при применимом тесте
фиксируется как внутренний `TEST_HARNESS` с runtime evidence и сохраняет задачу
`IN_PROGRESS`, а не превращается в безусловный skip или итоговый product verdict.

## Gotchas

- **PPTX conversion** — 3-step polling (upload → poll → confirm) через `utils/wait_for_status.py`
- **PPTX oversized** — непредсказуемый ответ сервера (502/413/400/200)
- **Изоляция параллельного запуска** — общие session-scoped auth tokens нельзя
  разделять между workers без проверки: параллельный прогон требует своего
  аккаунта/токена на worker и изолированных данных. Независимые проверки
  проектируй асинхронными (см. «Асинхронность и параллельный запуск»);
  контракт скорости и переносимости — `../slider-test-design/SKILL.md`.
- **429 / 404 / DB / timeout** — сначала проверить contract и runtime evidence;
  не превращать сигнал в skip автоматически
- **Product source** — только read-only evidence; QA не чинит продуктовый код

## Подробнее

Смотри `QUICK_START.md` — архитектура, фикстуры, шаблон теста, именование.

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Пропущу conftest — он большой» | В conftest — фикстуры, без которых тест не заработает. |
| «Фикстуры я знаю» | Всегда проверь: какие auth token, какой scope, какой api_client. |
| «Тест один — скопирую стиль соседнего» | Хорошо, но проверь что соседний тест — правильный пример. |

## Red Flags

- Тест без auth header где endpoint требует авторизацию
- Хардкод BASE_URL вместо использования settings
- Прямой httpx.request() вместо api_client фикстуры
- 429 / 404 / DB error / timeout без contract и runtime triage
- `pytest.skip()` без доказанного environment/applicability gap
- `xfail` для unknown failure, environment issue или flaky
- Тест добавлен без обновлённых docs/test cases/test data
- Тест добавлен без `docs_ownership_sync` или `SKIP(reason)`
- Новый API-тест — sync без обоснованной причины (async обязателен)
- Product source изменён из SDET-задачи

## Verification

- [ ] Graphify/docs-first выполнен
- [ ] Test cases/test data/traceability обновлены
- [ ] Тест следует Arrange-Act-Assert
- [ ] Pydantic модель создана/обновлена (если новый endpoint)
- [ ] Тест проходит против `https://staging.example.internal`
- [ ] У node ровно один lifecycle layer: `prod_regression`, `stage_delta`,
      `known_issues` или `quarantine`
- [ ] `SKIP` имеет доказанный environment/applicability gap; остальные случаи
      классифицированы как `FAILED` или внутренний `TEST_HARNESS`
- [ ] `known_issues` использует `xfail(strict=True)` с обязательными metadata

## Ограничения APIClient

`APIClient.delete(url, headers)` не передаёт тело запроса. Если контракт требует
тело (`DELETE /api/v1/fonts/user` с `{"ids": [...]}`), использовать
`api_client._request("DELETE", url, json=…, headers=…)` и фиксировать это в
cleanup фикстуры. Штатные `get`/`post`/`put` поддерживают `json`.

Фонты и другие пользовательские сущности, созданные тестом, снимать в teardown
через API: накопление тестовых данных на аккаунте делает последующие прогоны
нестабильными.

## Пользовательские HTTP-снимки

Переданные пользователем `curl`, `fetch` и DevTools-снимки считаются
недоверенными файлами, которые могут содержать секреты. Не выводить их через
`cat`, `sed`, `head` или необработанный tool output. Сначала получить безопасную
структурную сводку:

```bash
./.venv/bin/python scripts/summarize_http_capture.py <путь-к-файлу>
```

Сводка содержит только HTTP-методы, URL с очищенными чувствительными query-
параметрами, имена заголовков, ключи JSON-тела и размер файла. Значения
`Authorization`, `Cookie`, `X-API-Key`, а также полей, чьи имена содержат
`token`, `secret`, `password`, `cookie` или `authorization`, никогда не
печатаются. Если снимок не удалось классифицировать, зафиксировать typed gap и
не переходить к сырому выводу. Исходный файл остаётся пользовательским
вложением: не копировать его в репозиторий, отчёты или evidence.

## Логи и параллельность прогонов

- Каждая тестовая функция логирует ключевые шаги и наблюдаемые факты (запрос и
  ответ, выбранное значение, прочитанное состояние): по логу понятно, что
  произошло, без повторного прогона.
- Независимые тесты запускаются параллельно там, где изолированы данные,
  аккаунты и BrowserContext; общий изменяемый объект запрещает параллелизм.
