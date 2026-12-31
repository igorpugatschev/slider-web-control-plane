---
name: qa-frontend-scan
description: "Frontend surface scan Slider AI: security-заголовки (CSP, HSTS, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy), JS-ошибки и failed network requests в консоли, битые ссылки (404, redirect chains, dead links) на фронтенд-страницах для pre-release, CI gate или content audit. Используй этот навык, когда нужен любой из этих трёх сканов. Вызывается только явно: `$qa-frontend-scan`."
---

# QA Frontend Surface Scan

Три самостоятельные проверки фронтенд-поверхности Slider AI в одном навыке: заголовки безопасности, ошибки консоли, битые ссылки. Выполняй только запрошенные разделы.

## Когда использовать

- Pre-release smoke всех фронтендов Slider AI
- CI gate перед деплоем
- Регресс после обновления зависимостей, миграции или редизайна
- Content audit после обновления страниц

## 1. Security headers

| Заголовок | Ожидание | Балл |
|-----------|----------|------|
| Content-Security-Policy | Присутствует, без `unsafe-inline`/`unsafe-eval` | 1 |
| Strict-Transport-Security | `max-age>=31536000; includeSubDomains` | 1 |
| X-Frame-Options | `DENY` или `SAMEORIGIN` | 1 |
| X-Content-Type-Options | `nosniff` | 1 |
| Referrer-Policy | `strict-origin-when-cross-origin` или строже | 1 |
| Permissions-Policy | Ограничены camera, microphone, geolocation | 1 |

Оценка: A (6/6), B (5/6), C (3-4/6), D (1-2/6), F (0/6).

Быстрая проверка:

```bash
curl -sI https://<host> | grep -iE '^(content-security-policy|strict-transport-security|x-frame-options|x-content-type-options|referrer-policy|permissions-policy):'
```

CSP-анализ: искать `unsafe-inline` без `nonce-`, `unsafe-eval`, wildcard в `script-src`. Проверять все окружения (stage, dev, prod) и несколько страниц.

## 2. Console errors

Формализует фикстуру `console_errors` из `tests/ui/conftest.py`:

```python
@pytest.fixture
def console_errors(page):
    errors: list[str] = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    return errors
```

Фильтр шума (CDN, метрики, favicon):

```python
def _filter_critical(errors: list[str]) -> list[str]:
    noise = ("Failed to load resource", "favicon", "metrika", "yandex_metrika",
             "google-analytics", "gtag", "vk.com/rtrg", "ERR_BLOCKED_BY_CLIENT")
    return [e for e in errors if not any(p in e for p in noise)]
```

Smoke на страницу:

```python
@pytest.mark.ui
def test_page_clean(page, console_errors, server_5xx, path):
    page.goto(path)
    page.wait_for_load_state("networkidle")
    assert not server_5xx, f"5xx on {path}: {server_5xx}"
    assert not _filter_critical(console_errors), f"Console errors on {path}: {_filter_critical(console_errors)}"
```

| Тип | Пример | Критичность |
|-----|--------|-------------|
| JS Error | `TypeError: Cannot read property 'map' of undefined` | CRITICAL |
| Failed Request | `GET /api/user — 500` | CRITICAL |
| CSP Violation | `Refused to load script` | CRITICAL |
| Deprecation | `document.domain setter is deprecated` | WARNING |
| Mixed Content | `Loading HTTP image on HTTPS page` | WARNING |

Готового скрипта в active layer нет: используй pytest UI fixtures или добавь проектный скрипт в `$SLIDER_AUTOTESTS_ROOT/scripts/`.

## 3. Broken links

Сбор ссылок через Playwright и проверка статусов через httpx:

```python
links = page.evaluate("""() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
  text: a.textContent.trim().substring(0, 50), href: a.href, isExternal: a.host !== location.host
}))""")
# httpx: HEAD, при отказе сервера — GET; 401 для auth-разделов ожидаем
```

Правила: проверять только внутренние ссылки (внешние → rate limit/бан); 404/500 = ошибка, 401 = ожидаемо; SPA с hash router требует JS-рендера; отчёт — broken / redirects / external (not checked) / passed.

## Gotchas

- Заголовки слетают при деплое; CSP различается по страницам и окружениям.
- HSTS виден только на первом запросе после редиректа HTTP→HTTPS; `Feature-Policy` — legacy-имя Permissions-Policy.
- Шум консоли от CDN/метрик/расширений фильтровать; часть ошибок возникает только при взаимодействии.
- `networkidle` может не дождаться ленивых загрузок.
- Некоторые серверы не отвечают на HEAD → fallback на GET.

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Заголовки не менялись — не проверяю» | Заголовки слетают при деплое. Проверять каждый релиз. |
| «JS ошибок не будет — страница статическая» | Даже статические страницы имеют ошибки CDN/шрифтов/аналитики. |
| «Ошибки сторонних скриптов — не наши» | Они ломают UX на нашей странице. |
| «HEAD достаточно для проверки ссылок» | Некоторые серверы не отвечают на HEAD — нужен fallback на GET. |
| «curl показал — тест не нужен» | curl — разовая проверка, тест — постоянная защита. |

## Red Flags

- CSP проверен только на одной странице; оценка не выставлена
- Permissions-Policy не проверен (слепая зона)
- Проверены не все страницы; ошибки сторонних скриптов пропущены без классификации
- Проверка внешних ссылок (риск rate limit) или SPA с hash router без JS-рендера

## Verification

- [ ] Все 6 заголовков проверены, оценка A/B/C/D/F выставлена, окружения покрыты
- [ ] Console errors классифицированы (наши / сторонние), deprecation залогированы
- [ ] Внутренние ссылки проверены: 404/500 = ошибка, 401 = ожидаемо, внешние исключены
- [ ] Отчёт сформирован по каждому запрошенному разделу
