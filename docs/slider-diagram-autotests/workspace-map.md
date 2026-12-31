# Workspace map автотестов SliderDiagram

## Логические зоны

| Zone ID | Доступ | Содержимое |
| --- | --- | --- |
| `codexCli` | `read-write` | Agent layer, prompts, hooks и runbook-и |
| `chartsAutotests` | `full` | Автотесты, fixtures, helpers, CI и framework docs |
| `sliderChartsMsOffice` | `read-only-update-only` | Desktop Office/VSTO/WebView2 source |
| `sliderChartsCore` | `read-only-update-only` | TypeScript/Svelte/chart-core source |

Физические paths в этом документе намеренно отсутствуют. Их задаёт ignored
`.codex-hook-local/slider-diagram.windows.json`.

## Разрешённые операции

### `codexCli`

- читать agent/control-plane контракты;
- изменять только утверждённый slider-web-control-plane write-set;
- выполнять локальные checks и commits после gates.

### `chartsAutotests`

- создавать и менять tests, fixtures, helpers, CI и team-facing docs;
- использовать task branch, выбранную для конкретной работы;
- выполнять framework tests и commits после отдельных gates.

### Product zones

Для `sliderChartsMsOffice` и `sliderChartsCore` разрешены:

- read-only source analysis;
- `git status`;
- отдельно разрешённый remote update при clean worktree.

Запрещены authored edits, commit, merge, rebase, push и изменение product
configuration.

## Path policy

- Relative path разрешается только после выбора zone.
- Mapping zone → root берётся из local profile.
- После нормализации path обязан оставаться внутри mapped root.
- Unmapped zone, traversal и path вне зон блокируются.
- Secret/auth/token/key paths блокируются даже внутри writable zones.

## Project routing

Root router использует explicit project/scope, target repository/path и
project-specific terms. Ambiguous cross-project scope получает
`SCOPE_CLARIFICATION_REQUIRED`.
