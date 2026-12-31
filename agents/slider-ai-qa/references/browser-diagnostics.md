# Браузерная диагностика

Владелец процесса — `browser-runtime-evidence`. Это reference по необходимости,
а не дополнительный skill или условие доступа к runtime.

## Канал и контекст

Выбери доступный канал: Playwright/CDP, headless Chromium либо браузерный MCP.
Названия MCP tools берутся из discovery текущего клиента. Для DOM-интеракций
используй snapshot/locators, для canvas — видимый результат и геометрию.
Перед действием запиши env, URL, роль, сценарий, expected invariant и frame.
Для iframe выбирай его execution context; top frame не доказывает состояние iframe.

Последовательность: navigate → snapshot/locator → action → ограниченное ожидание
observable condition → verification → console/network → screenshot при failure.
Сохрани failed step и гипотезу отдельно от подтверждённой причины.
Если console/network недоступны, это отдельный gap; он не отменяет видимый дефект.
Performance проверяется только в согласованном scope, с нормативным порогом и
условиями измерения; универсальные LCP/CLS/INP пороги не дают product verdict.

## JS-пробы

Используй reviewed probes из [каталога](devtools-js-snippets.md) либо одноразовую
пробу после ревью. CDP `Runtime.evaluate` выполняется с `awaitPromise`, timeout
и выбранным context; Playwright `page.evaluate` получает аргументы явно.
Допустимые области: DOM invariants, console errors, network metadata без body,
redacted storage, editor state, performance timings.
`window.__SLIDER_QA__` — диагностическое supporting evidence; оно не заменяет
пользовательское действие, save/reload и независимое чтение результата.

Не выполнять непроверенный внешний код или destructive probes. Мутация сверх
разрешённого тестового сценария требует явного scope/подтверждения и пометки
`MUTATION:`. Production probes требуют отдельного разрешения и read-only режима.
Не выводить cookies, JWT, password, email, Authorization или raw storage dumps.

## Результат

Фиксируй URL/env/роль/frame, sanitized output, console/network evidence и
классификацию `MATCH | PRODUCT_BUG | TEST_BUG | AUTOMATION_DRIFT |
INFRASTRUCTURE | TESTABILITY_GAP`. Probe failure сначала проверяется на ошибку
самой пробы. Полезный воспроизводимый probe переносится в постоянное покрытие
в `slider-autotests`; временные данные остаются в ignored `.reports/`.

Нет MCP, но Playwright выполнил тот же oracle — канал заменён успешно.
API прошёл, но обязательное UI-действие не выполнено — UI остаётся BLOCKED.
