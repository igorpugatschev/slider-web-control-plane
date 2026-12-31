# Testing Patterns Reference

Адаптация под стек Slider AI QA: pytest, HTTPX, Pydantic v2, Allure.

## Test Structure (Arrange-Act-Assert)

```python
def test_presentation_created():
    # Arrange
    payload = {"title": "Test", "template_id": 1}
    headers = {"Authorization": f"Bearer {auth_token}"}

    # Act
    r = api_client.post("/api/v1/editor/presentation", json=payload, headers=headers)

    # Assert
    assert r.status_code == 200
    data = r.json()
    assert data["title"] == "Test"
    assert "id" in data
```

## Test Naming

Имена тестов и тест-файлов — **функциональные**: предмет и проверяемое свойство.
Номер карточки Bitrix в имени файла/функции запрещён — он не описывает поведение и
стареет. Связь с задачей живёт в трёх местах: `@allure.story("ID: ...")`/docstring,
`issue_id` правила слоя в `config/test_layers.yaml` и ссылка в тест-кейсе.

```python
# Файлы
tests/ui/test_editor_team_library_permissions.py      # предмет + свойство
tests/ui/test_editor_smart_repeat_fit_text_width.py
tests/ui/test_editor_pptx_import_link_color.py

# Функции: [module]_[action]_[outcome]
def test_auth_login_success():           # [module]_[action]_[outcome]
def test_auth_login_invalid_email():     # error case
def test_auth_refresh_expired_token():   # edge case
```

Легаси-имена с номером (до появления правила) перечислены в allowlist валидатора
`scripts/check_test_naming.py` в `slider-autotests`; новые нарушения валидатор
блокирует. Переименование — только вместе с обновлением селектора слоя,
`impact_mapping.json`, inventory-отчёта и ссылок в `slider-qa-docs`.

## HTTPX Patterns

```python
# Фикстура уже есть в conftest.py
r = api_client.get("/api/v1/health", headers=headers)
r = api_client.post("/api/v1/auth/login", json=payload)
r = api_client.put("/api/v1/user", json=data, headers=headers)
r = api_client.delete("/api/v1/editor/presentation/1", headers=headers)
```

## Pydantic v2 Assertions

```python
from models.presentation import PresentationResponse

data = r.json()
model = PresentationResponse(**data)
assert model.title == "Test"
assert model.id > 0
```

## Allure Reporting

```python
import allure

@allure.story("AUTH-001: Login with valid credentials")
@allure.feature("Authentication")
def test_auth_login_success():
    ...
```

## Fixture Scoping

```python
# session-scoped (conftest.py)
auth_token           # основной пользователь
second_auth_token    # для IDOR-тестов
admin_auth_token     # для admin-эндпоинтов
db_client            # БД (read-only)

# module-scoped
first_presentation_id       # для SEC-тестов
presentation_json_template  # для SEC-тестов

# function-scoped
api_client  # HTTPX-клиент
```

## Mock Boundaries

```
Mock this:              Don't mock:
├── External APIs       ├── Internal business logic
├── Database (read)     ├── Data transformations
├── File system         ├── Validation
└── Time/Date           └── Pure functions
```

## Контракт фикстуры раньше дефекта

Объект, собранный через API «руками», проверяется против модели из исходника
**до** прогона и до любого вывода о дефекте: по маршруту
[`graphify-first`](../skills/graphify-first/SKILL.md) найти тип и сеттер, затем
проверить точные исходники. При пробеле графа использовать предусмотренный
навыком scoped fallback с зафиксированной причиной.

- Кейс 27634: фикстура ставила `item.link = true` вместо строки URL, а в коде
  `textItemHadBlockLink()` делает `Boolean(item.link?.trim())` → падало
  `TypeError: t.trim is not a function`, и экспорт «ломался» из-за фикстуры, а не
  продукта. Верный контракт: `item.link` — строка URL, `linkData = {link,
  originalTextColor}` обязателен, при установке цвет `background2`, при снятии
  `link = ''` и `linkData = undefined`.
- Для объектов со сложной моделью предпочитать **UI-создание** + read-back через
  API; ручная сборка JSON допустима, но только с проверкой контракта read-back-ом.
- Неизвестный контракт фикстуры — fixture/testability gap, а не дефект продукта.
  `ORACLE_GAP` означает отсутствие независимого ожидаемого результата; не
  подменяй им неисправность инструмента или непрочитанный источник требований.

## Докажи путь наблюдения до вердикта

Для save/export/import сначала найти и прочитать цепочку обработчиков по
[`graphify-first`](../skills/graphify-first/SKILL.md), определить, какой контрол
и какой канал реально выполняют действие, и только затем строить пробу.

- Кейс 28438 (T9): кнопка «Сохранить» = локальный `applySettings()` без сети, а
  персистенция — при выходе (`ScreenShotStore.addImageStack(s.id, 'save')` →
  `ScreenshotHelper` → `POST /api/slider_web/export {action:'save'}`). Проба ждала
  сетевой save сразу после клика и 5 раз повторила неверный сценарий.
- Кейс 27634: экспорт PPTX — клиентский (PptxGenJS `exportToPPTX` → `writeFile`);
  серверный `GET /api/slider_web/export` (500) к пользовательскому пути не относится.
- Пока путь не доказан — статус `BLOCKED_VERIFICATION`/typed gap, не PRODUCT_BUG.

### Один вертикальный smoke до расширения пробы

В разрешённом `testing` сначала проверь один минимальный пользовательский путь,
а не весь набор комбинаций. Прочитай контракт используемого helper и один рабочий
вызов: возвращаемый тип, переходы UI и момент завершения действия. Подтверди
реальную точку входа (включая parent/iframe), валидную фикстуру и активное состояние
контрола; пустой список шаблонов не проверяет генерацию. Для persistence-сценария
зафиксируй фактический запрос, возвращённый ID и независимый read-back/reopen.
Не добавляй сохранение в сценарий, где оно не относится к проверяемому риску.

Ошибка tuple/locator, лишний клик после закрытия панели или повторная обработка
route — сначала `TEST_BUG`, не продуктовый FAIL. После исправления повтори адресно
сломанный путь и только затем расширяй комбинации. Общая готовность окружения не
доказывает этот контракт. Результат внеси в существующий checkpoint/сводку без
нового readiness-документа; этот smoke не разрешает runtime в `context-review`.

## Test Anti-Patterns

| Anti-Pattern | Problem | Fix |
|---|---|---|
| Тест без assert | Всегда проходит | Добавить assert |
| Shared mutable state | Тесты влияют друг на друга | Setup/teardown per test |
| Skip навсегда | Мёртвый код | Удалить или починить |
| Хардкод URL | Ломается при смене окружения | Использовать settings |
| Тест эндпоинта без auth | Пропускает auth-баги | Всегда с auth |
