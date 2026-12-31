# Windows local setup для SliderDiagram hooks

## Разделение policy и profile

Tracked policy:

```text
configs/codex-hooks.slider-diagram.json
```

Tracked пример без реальных paths:

```text
configs/hosts/slider-diagram.windows.example.json
```

Локальный ignored profile:

```text
.codex-hook-local/slider-diagram.windows.json
```

Локальный Codex config:

```text
.codex/config.toml
```

Оба пути являются host-local и должны быть ignored. `.codex/config.toml`
запрещено читать, удалять, перезаписывать или коммитить. Windows preflight
может продолжаться при его наличии только после успешного
`git check-ignore -q .codex/config.toml` и при пустом выводе
`git status --short --untracked-files=all`. Иначе применяется
`WINDOWS_WORKTREE_DIRTY_BLOCKED`.

Скопируйте структуру example и задайте четыре локальных root mapping:
`codexCli`, `chartsAutotests`, `sliderChartsMsOffice`,
`sliderChartsCore`. Не коммитьте полученный профиль.

Альтернативный profile передаётся явно:

```text
--profile <path>
```

## Hook phases

После реализации runner команды имеют вид:

```powershell
pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-task `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone chartsAutotests
```

Перед edit указываются zone, path и operation. Wrapper не должен менять
global `ExecutionPolicy`, PATH, registry или services.

## Fail-closed

- Malformed profile всегда блокирует phase.
- Missing mapping блокирует `pre-edit` и `pre-commit`.
- Required zone, выбранная через `--zone`, блокирует `pre-task`, если root
  недоступен.
- Optional unavailable repository может дать `WARN`.
- Forbidden staged secret всегда даёт `FAIL`.

## Host-local infrastructure

Git credentials, auth state и caches
остаются локальными. Они не переносятся в tracked policy, docs или reports.
Отсутствие локального профиля не компенсируется guessed path.

## Read-only pilot

После настройки profile выполните
[Windows read-only pilot](windows-pilot.md). Результат создаётся из
[tracked шаблона](windows-pilot-result.example.yaml) только в ignored
`.reports/slider-diagram/windows-pilot/result.yaml`.
