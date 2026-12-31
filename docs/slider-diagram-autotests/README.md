# SliderDiagram autotests: навигация и владение

Этот раздел описывает task-neutral QA process SliderDiagram внутри slider-web-control-plane.
Исполняемые тесты, fixtures, helpers и CI принадлежат логической зоне
`chartsAutotests`; product repositories используются только как source feed.

## Владение

| Артефакт | Владелец |
| --- | --- |
| Agent prompts, hooks и control-plane rules | `codexCli` |
| Tests, fixtures, helpers, CI и framework docs | `chartsAutotests` |
| Office/VSTO/WebView2 product source | `sliderChartsMsOffice` — read-only |
| Chart core product source | `sliderChartsCore` — read-only |
| Runtime tracker и task evidence | ignored `.reports/slider-diagram/` |

## Навигация

- [Agent entrypoint](../../agents/slider-diagram-autotests/README.md)
- [Workspace map](workspace-map.md)
- [QA process](qa-process.md)
- [Windows local setup](windows-local-setup.md)
- [Windows read-only pilot](windows-pilot.md)
- [Windows pilot result template](windows-pilot-result.example.yaml)
- [Feature audit process](feature-audit-process.md)

## Главные границы

- Project scope определяется root router до загрузки nested contract.
- Общие правила не расширяют project-specific write boundaries.
- Физические Windows paths задаются только ignored host profile.
- Product source нельзя изменять.
- Operational task state не хранится в tracked документации.
- auth являются host-local и не синхронизируются.
