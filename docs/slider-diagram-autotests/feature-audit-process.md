# Feature audit process автотестов SliderDiagram

## Назначение

Процесс поддерживает связь между функциональностью SliderDiagram,
requirements, автоматизированным покрытием, defects и retests. Он является
частью slider-web-control-plane control-plane и не переносит agent-facing инструкции в
`chartsAutotests`.

## Режимы

- `manual-full` — полный audit явно заданного feature scope.
- `manual-targeted` — проверка выбранного scenario/risk.
- `event` — bounded обработка failed/flaky/drift signal.

## Operational lifecycle

Run получает ignored каталог:

```text
.reports/slider-diagram/<run-id>/
```

Минимальные артефакты:

```text
tracker.json
terminal-report.md
```

Tracker path передаётся явно. Validator, если он применим, проверяет именно
переданный путь и не создаёт default tracked state.

После переноса принятого task-neutral результата:

1. Проверить обратные ссылки.
2. Удалить завершённый operational tracker/report.
3. Не создавать архивную tracked копию.
4. Сохранить только активный reusable process knowledge.

## Поля tracker entry

```yaml
id:
scope:
initial_state:
action:
expected:
actual:
evidence: []
affected_zone:
status: passed | blocked | documented-defect
next_action:
cleanup:
```

## Terminal rules

- `passed` требует выполненного сценария и достаточного evidence.
- `blocked` требует root blocker и безопасного next action.
- `documented-defect` требует воспроизводимых expected, actual, evidence и
  affected source.
- Finding не разрешает product source mutation.
- Независимые сценарии продолжаются после finding.

## Ownership

- Process/prompt/hook: `codexCli`.
- Framework delta: `chartsAutotests`.
- Product source: `sliderChartsMsOffice` и `sliderChartsCore`, read-only.
- Runtime artifacts: ignored `.reports/slider-diagram/`.
