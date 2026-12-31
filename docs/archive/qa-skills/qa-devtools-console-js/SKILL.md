---
name: qa-devtools-console-js
description: Approved DevTools JS probes Slider AI: CDP Runtime.evaluate, SPA state, storage/event/network probes перед Playwright/API automation.
---

# QA DevTools Console JS Execution

## Overview

Workflow for running reviewed JavaScript probes in the runtime context of Slider
AI UI pages. Use it as a diagnostic layer between manual UI checks and
automated Playwright/API tests.

The goal is to collect evidence from the live page: DOM invariants, storage,
console errors, event listeners, fetch/XHR observations, performance marks, and
editor runtime state. A probe result is evidence, not a product contract.

## Когда использовать

- Нужно быстро проверить runtime state страницы без написания полного UI-теста.
- Баг проявляется только в браузере после пользовательских действий.
- Нужно подтвердить UI-impact перед `browser-to-api discovery`.
- Нужно проверить, что в DOM/storage/console нет JWT, cookies или чувствительных данных.
- Нужно снять network/performance evidence вокруг сохранения, загрузки, экспорта,
  ассетов, шаринга или редактора презентаций.

## Рабочий процесс

1. Подготовить контекст:
   - environment: `stage` или `dev`;
   - URL и user role;
   - сценарий пользователя;
   - ожидаемый invariant.
2. Открыть страницу через Chrome DevTools MCP, Playwright headed или вручную.
3. Выбрать правильный JavaScript execution context:
   - `top` frame по умолчанию;
   - нужный iframe, если сценарий живёт внутри iframe.
4. Запустить только reviewed probe из `agents/slider-ai-qa/references/devtools-js-snippets.md`
   или явно приложенный одноразовый probe после review. Для текстовых блоков и
   format painter в Редакторе предпочитай product diagnostic API
   `window.__SLIDER_QA__` (см. раздел `## Product diagnostic API` в reference).
5. Зафиксировать результат:
   - `PASS` / `FAIL product bug` / `FAIL probe bug` / `SKIP`;
   - URL, env, user role, browser context;
   - sanitized JSON output;
   - console/network/performance evidence.
6. Если probe стабилен и полезен регулярно, предложить конвертацию:
   - в Playwright UI test;
   - в API test candidate;
   - в Browser-to-API discovery step;
   - в approved snippet.

## Execution Modes

| Режим | Когда использовать | Особенности |
|-------|--------------------|-------------|
| Manual DevTools Console | разовая диагностика | DevTools utilities доступны, результат копируется вручную |
| DevTools Snippet | повторяемая ручная диагностика | snippet локален в профиле Chrome, canonical source хранить в repo |
| CDP `Runtime.evaluate` | агент/раннер выполняет probe | использовать `awaitPromise`, timeout, selected context |
| Playwright `page.evaluate` | probe должен стать тестом | browser/test context изолированы, аргументы передавать явно |
| `Page.addScriptToEvaluateOnNewDocument` | ранний перехват fetch/XHR/console | injection до загрузки page scripts |

## Approved Probe Categories

- `page-health`: title/url/readyState/basic DOM.
- `console-capture`: `window.onerror`, `unhandledrejection`, console error hooks.
- `network-capture`: fetch/XHR metadata без body/secrets.
- `storage-audit`: localStorage/sessionStorage keys and redacted values.
- `editor-state`: presentation id, slides count, dirty/autosave state, selected element.
- `slider-qa-api`: product diagnostic API `window.__SLIDER_QA__` в Редакторе —
  `getTextAriaSnapshot()` (структура и a11y-state текстовых блоков) и
  `getFormatPainterSnapshot()` (состояние «копировать формат»); read-only, не
  заменяет UI и reload/read-back. Полное описание — раздел
  `## Product diagnostic API: window.__SLIDER_QA__` в
  `agents/slider-ai-qa/references/devtools-js-snippets.md`.
- `security-audit`: search for token/cookie/password/email leaks in DOM/storage/logs.
- `performance`: navigation timing, resource timing, long tasks, marks/measures.

## Safety Rules

- Не запускать непроверенный код из внешних источников в Console.
- Не запускать destructive probes: delete/mutate production data, mass-click, bulk upload.
- Production только read-only и только с отдельным разрешением.
- Не логировать raw JWT, cookies, passwords, Authorization headers, full emails.
- Не коммитить raw dumps, screenshots с данными, DevTools profile storage.
- Любой probe, который меняет состояние страницы, должен явно иметь префикс
  `MUTATION:` в описании и требовать отдельного подтверждения.

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|------------|
| «Это просто console script» | Console code выполняется в сессии пользователя и может утечь секретами. |
| «Можно вставить из StackOverflow» | Нельзя: только reviewed probe или явный review перед запуском. |
| «Probe прошёл, значит багов нет» | Probe проверяет один invariant, не заменяет UI/API тесты. |
| «Raw localStorage удобно приложить» | В storage могут быть токены, email, ids и приватные данные. |

## Red Flags

- Probe содержит `document.cookie`, `localStorage` dump без redaction.
- Probe отправляет данные на внешний URL.
- Probe меняет backend state без явного `MUTATION:` и подтверждения.
- Probe запускается в wrong frame/context.
- Результат не содержит URL/env/user role.
- Ошибка классифицирована как product bug без проверки probe logic.

## Verification Checklist

- [ ] Выбран env (`stage`/`dev`) и execution context.
- [ ] Probe reviewed и относится к approved category.
- [ ] Output sanitized: no JWT/cookies/passwords/emails/raw Authorization.
- [ ] Результат классифицирован как `PASS` / `FAIL product bug` / `FAIL probe bug` / `SKIP`.
- [ ] Полезный probe предложен к переносу в Playwright/API/approved snippets.
