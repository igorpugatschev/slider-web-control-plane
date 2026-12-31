# UI-тесты Slider AI — Справочник

## Настройка Playwright

```bash
playwright install chromium        # основной браузер
playwright install firefox webkit   # cross-browser
playwright install-deps chromium   # системные библиотеки
```

## Фикстуры

| Фикстура | Назначение |
|----------|------------|
| `page` | Чистая страница без авторизации (Phase 0) |
| `console_errors` | Сбор console.error в лог |
| `server_5xx` | Проверка отсутствия 5xx в ответах |
| `auth_storage_state` | Storage state после логина |
| `authed_context` | Browser context с авторизацией |
| `authed_page` | Страница с авторизацией (Phase 1+) |

## Шаблон UI-теста

```python
import allure
import pytest

@allure.feature("UI")
@allure.story("Dashboard")
@pytest.mark.ui
def test_dashboard_loads(authed_page):
    with allure.step("Открыть дашборд"):
        authed_page.goto("/dashboard")

    with allure.step("Проверить заголовок"):
        expect(authed_page.locator("h1")).to_be_visible()
```

## Локаторы

По приоритету:
1. Role: `page.get_by_role("button", name="Submit")`
2. Text: `page.get_by_text("Save")`
3. CSS: `page.locator(".header-title")`
4. `data-testid` — пока нет, запросить у фронта

## Allure + Playwright

```bash
.venv/bin/python -m pytest tests/ -m ui --alluredir=./allure-results \
  --screenshot=only-on-failure --tracing=retain-on-failure
```
