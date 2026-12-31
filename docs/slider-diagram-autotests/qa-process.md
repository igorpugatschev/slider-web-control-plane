# QA process автотестов SliderDiagram

## Цель

Развивать воспроизводимое автоматизированное покрытие SliderDiagram, используя
product repositories как read-only источник поведения и зависимостей.

## Слои продукта

- Office/VSTO desktop и PowerPoint/Excel integration.
- WinForms/WebView2 bridge.
- TypeScript/Svelte chart editor и chart core.

Конкретный тестовый стек и команда запуска определяются существующим
`chartsAutotests` contract. slider-web-control-plane не навязывает framework implementation.

## Workflow задачи

1. Root router выбирает `slider-diagram`.
2. Hook `pre-task` проверяет profile, required zones, context и Git status.
3. Определяются affected layer, user flow, риски и evidence.
4. Product source читается без authored mutations.
5. Существующее покрытие проверяется в `chartsAutotests`.
6. Missing tests/helpers создаются только в `chartsAutotests`.
7. Перед edit и commit выполняются соответствующие hook phases.
8. Запускаются task-relevant tests.
9. Результат и cleanup сообщаются пользователю.

`chartsAutotests` использует task branches по обычному Git workflow.
Control-plane не закрепляет постоянное имя рабочей ветки.

## Evidence и verdict

Test exit code сам по себе не доказывает продуктовый результат. Для
применимого сценария фиксируются:

- initial state;
- действие;
- наблюдаемый результат;
- supporting logs/API/DOM evidence по применимости;
- cleanup и residual risk.

Неизвестный expected result не угадывается. Сценарий получает blocker и
product-decision next action.

## Feature audit

Регулярный и событийный audit описан в
[`feature-audit-process.md`](feature-audit-process.md). Его operational
tracker/report находятся только в ignored `.reports/slider-diagram/`.
