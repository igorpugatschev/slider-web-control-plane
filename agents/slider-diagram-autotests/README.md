# Agent layer автотестов SliderDiagram

Этот каталог содержит project-specific правила slider-web-control-plane для развития
автотестов SliderDiagram. Физические пути рабочих копий не фиксируются:
каждый Windows host связывает логические зоны с локальными roots через
ignored profile.

## Рабочие зоны

| Zone ID | Доступ | Назначение |
| --- | --- | --- |
| `codexCli` | `read-write` | Prompts, runbook-и и control-plane |
| `chartsAutotests` | `full` | Tests, fixtures, helpers, CI и team-facing docs |
| `sliderChartsMsOffice` | `read-only-update-only` | C#/.NET/VSTO/WebView2 source feed |
| `sliderChartsCore` | `read-only-update-only` | TypeScript/Svelte/chart-core source feed |

`read-only-update-only` не разрешает authored edits, commit, merge, rebase
или push в product source. Обновление source допускается только отдельным
безопасным Git flow при clean worktree и явном разрешении.

## Старт задачи

1. Убедиться, что root router выбрал `slider-diagram`.
2. Запустить hook `pre-task` с ignored Windows profile и zone текущей задачи.
3. Проверить Git status только в применимых зонах.
4. Определить тестируемый слой: Office/VSTO desktop, WebView2 integration или
   TypeScript/Svelte chart core.
5. Создавать framework-артефакты только в `chartsAutotests`.
6. Не читать активные env/auth/token/key-файлы.
7. Перед изменением пути выполнить hook `pre-edit`.
8. Перед commit выполнить hook `pre-commit`.

Task branches `chartsAutotests` выбираются по задаче. Постоянное имя рабочей
ветки не задаётся этим control-plane.

## Feature audit

Для ручного или событийного анализа фич, user stories, failed/flaky tests,
contract drift и UX/logical mismatch используется
[`feature-audit-loop.md`](feature-audit-loop.md).

Operational tracker, task reports и evidence хранятся только в ignored
`.reports/slider-diagram/<run-id>/`. В tracked tree остаются лишь
task-neutral правила процесса.

## Навигация

- [Workspace map](../../docs/slider-diagram-autotests/workspace-map.md)
- [QA process](../../docs/slider-diagram-autotests/qa-process.md)
- [Windows local setup](../../docs/slider-diagram-autotests/windows-local-setup.md)
- [Feature audit process](../../docs/slider-diagram-autotests/feature-audit-process.md)
