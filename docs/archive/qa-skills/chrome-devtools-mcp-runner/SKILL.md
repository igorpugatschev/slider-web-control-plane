---
name: chrome-devtools-mcp-runner
description: Chrome DevTools MCP для Slider AI UI smoke/E2E: snapshot-first, console/network/perf диагностика, runtime evidence без product source write.
---

## Назначение

Скилл для `@ui-tester`: запуск и диагностика MCP-сценариев из `tests/ui_mcp/smoke_cases.json`.

Это **ускоритель**, а не базовый канал: portable-база и typed gaps описаны в
`browser-runtime-evidence` (`../browser-runtime-evidence/SKILL.md`). Отсутствие
MCP не делает runtime-проверку невозможной и не является gap.

## Когда использовать

- `full-release-sdet` — runtime UI/CDP этап release SDET workflow
- Ad-hoc UI диагностика (console errors, 5xx, perf)

## Пререквизиты

1. MCP server `chrome-devtools` подключен.
2. Chrome доступен (isolated профиль рекомендуется).
3. Есть каталог сценариев: `tests/ui_mcp/smoke_cases.json`.

## Основной паттерн (snapshot-first)

1. `navigate_page`
2. `take_snapshot`
3. Найти `uid` нужного элемента
4. `click` / `fill` / `press_key`
5. `wait_for`
6. `list_console_messages`
7. `list_network_requests`
8. `take_screenshot` (только при FAIL)

## Smoke workflow (минимум)

### Case 1: auth_login
- Открыть `/auth/login`
- Ввести credentials
- Проверить переход на dashboard
- Проверить console error == 0 и network 5xx == 0

### Case 2: dashboard_load
- Открыть `/dashboard`
- Дождаться списка презентаций
- Проверить console/network

### Case 3: editor_open_first_presentation
- Открыть первую презентацию
- Проверить загрузку canvas/sidebar
- Проверить console/network

## Диагностика падений

При каждом FAIL обязательно фиксировать:
- `console_errors` (error-level)
- `network_5xx` (URL + status)
- `screenshot_path`
- `failed_step`
- `hypothesis` (вероятная причина)

## Performance (опционально)

Если включено в кейсе:
- LCP target: <= 2500ms
- CLS target: <= 0.10
- INP target: <= 200ms

## Артефакты

Сохранять в:

`.reports/ui-mcp/{YYYY-MM-DD}/`

- `summary.md`
- `results.json`
- `screenshots/*.png`

## Формат результата

```markdown
## UI MCP Smoke Result

| Case | Status | Console Errors | Network 5xx | Artifacts |
|------|--------|----------------|-------------|-----------|

### Failures
- <case>: <failed_step> — <reason>

### Recommendations
- <fix/next action>
```

## Anti-Patterns

- Не использовать `take_screenshot` вместо `take_snapshot` для поиска элементов
- Не завершать FAIL без console/network evidence
- Не хардкодить селекторы без проверяемого fallback
