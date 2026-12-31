# SliderDiagram Codex hooks

Hook layer проверяет локальную Windows-конфигурацию до действий агента. Tracked
policy содержит только логические зоны; физические пути задаются в ignored
profile `.codex-hook-local/slider-diagram.windows.json` либо через `--profile`.

## Команды

```powershell
node scripts/codex-hooks/run-codex-hook.js --phase pre-task --zone chartsAutotests

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit `
  -Zone codexCli `
  -Path docs/example.md `
  -Operation write
```

Exit code `0` означает `PASS` или `PASS+WARN`, `1` — отказ policy/check,
`2` — ошибка CLI. Для `pre-edit` и `pre-commit` обязательны `--zone` и
`--path`. Hook не выполняет Git update и не меняет
системные настройки Windows.

Локальный profile создаётся из
`configs/hosts/slider-diagram.windows.example.json`; sentinel-значения runtime
не принимает. Операционные отчёты хранятся только в ignored
`.reports/slider-diagram/`.
