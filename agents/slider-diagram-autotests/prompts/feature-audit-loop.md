# Prompt: feature audit loop SliderDiagram

Используй
`agents/slider-diagram-autotests/feature-audit-loop.md`.

## Вход

```yaml
project: slider-diagram
mode: manual-full | manual-targeted | event
scope: <feature-or-scenario>
run_id: <stable-local-run-id>
tracker: .reports/slider-diagram/<run-id>/tracker.json
```

## Обязательные границы

- Root router должен однозначно выбрать `slider-diagram`.
- `codexCli` меняется только как control-plane.
- `chartsAutotests` содержит только team-facing framework artifacts.
- `sliderChartsMsOffice` и `sliderChartsCore` остаются
  `read-only-update-only`.
- Host profile, credentials, auth, cache и index state не коммитятся.
- Operational tracker/report остаются в ignored `.reports/slider-diagram/`.

## Выполнение

1. Выполни `pre-task` для required zone.
2. Зафиксируй scope и evidence sources.
3. Обновляй только явно переданный ignored tracker.
4. Перед каждым edit выполни path/access check.
5. Продолжай независимые сценарии после finding.
6. Запусти только релевантные tests/checks.
7. Заверши записи статусами `passed`, `blocked` или
   `documented-defect`.
8. Верни compact summary и artifact cleanup.

Не выполняй product source edits, global Windows mutation
index/update или credential mutation без отдельного разрешения.
