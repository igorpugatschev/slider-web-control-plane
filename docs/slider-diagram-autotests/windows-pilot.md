# Windows read-only pilot SliderDiagram hooks

Этот runbook проверяет Windows/PowerShell-поведение hook layer без изменения
product repositories, глобальных настроек Windows или credential state.
Заполненный результат является host-local evidence и хранится только в ignored
`.reports/slider-diagram/windows-pilot/result.yaml`.

## Границы

- Не менять global `ExecutionPolicy`, `PATH`, registry, services или credential
  state.
- Не запускать `scripts/sync-gitlab-credential.ps1`; проверяется только syntax.
- Не читать и не выводить secrets, содержимое `.env` или credential payload.
- Не менять product repositories и `chartsAutotests`.
- Не включать в handoff абсолютные local paths, usernames или host identifiers.
- Не считать этот runbook доказательством: verdict появляется только после
  фактического Windows execution.

## 1. Проверить host-local Codex config и clean worktree

`.codex/config.toml` является host-local файлом. Его запрещено читать,
удалять, перезаписывать или коммитить. Наличие файла допустимо только когда Git
подтверждает ignore:

```powershell
$CodexConfigPath = ".codex/config.toml"
$LocalCodexConfig = "ABSENT"

if (Test-Path -LiteralPath $CodexConfigPath -PathType Leaf) {
  git ls-files --error-unmatch -- $CodexConfigPath *> $null
  if ($LASTEXITCODE -eq 0) {
    Write-Error "WINDOWS_WORKTREE_DIRTY_BLOCKED: .codex/config.toml tracked"
    exit 1
  }

  git check-ignore -q .codex/config.toml
  if ($LASTEXITCODE -ne 0) {
    Write-Error "WINDOWS_WORKTREE_DIRTY_BLOCKED: .codex/config.toml not ignored"
    exit 1
  }
  $LocalCodexConfig = "IGNORED_PRESENT"
}

$WorktreeStatus = @(git status --short --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $WorktreeStatus.Count -ne 0) {
  Write-Error "WINDOWS_WORKTREE_DIRTY_BLOCKED: worktree has other changes"
  exit 1
}
```

Команды проверяют только наличие, tracked/ignored status и список изменений.
Содержимое `.codex/config.toml` не открывается.

## 2. Получить утверждённую feature-ветку

В существующем checkout:

```powershell
$RemoteName = "origin"
$ExpectedCorporateHost = "gitlab.example.internal"
$FeatureBranch = "codex/integrate-slider-diagram"
$ExpectedSha = "<CONTROLLER_APPROVED_FEATURE_SHA>"

$RemoteUrl = git remote get-url $RemoteName
if ($LASTEXITCODE -ne 0) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: remote alias unavailable"
  exit 1
}

$RemoteHost = $null
if ($RemoteUrl -match "^[^@]+@([^/:]+)[:/]") {
  $RemoteHost = $matches[1]
} else {
  $ParsedRemote = $null
  if ([Uri]::TryCreate(
    $RemoteUrl,
    [UriKind]::Absolute,
    [ref]$ParsedRemote
  )) {
    $RemoteHost = $ParsedRemote.Host
  }
}

if ($RemoteHost -ne $ExpectedCorporateHost) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: unexpected remote host"
  exit 1
}
if ($ExpectedSha -eq "<CONTROLLER_APPROVED_FEATURE_SHA>") {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: expected SHA is not set"
  exit 1
}

git fetch $RemoteName $FeatureBranch
if ($LASTEXITCODE -ne 0) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: fetch failed"
  exit 1
}
$FetchedSha = (git rev-parse FETCH_HEAD).Trim()
if ($FetchedSha -ne $ExpectedSha) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: fetched SHA mismatch"
  exit 1
}

git show-ref --verify --quiet "refs/heads/$FeatureBranch"
if ($LASTEXITCODE -eq 0) {
  git switch $FeatureBranch
} else {
  git switch -c $FeatureBranch FETCH_HEAD
}
if ($LASTEXITCODE -ne 0) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: checkout failed"
  exit 1
}

git merge --ff-only FETCH_HEAD
if ($LASTEXITCODE -ne 0) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: fast-forward failed"
  exit 1
}

$CurrentBranch = (git branch --show-current).Trim()
$LocalSha = (git rev-parse HEAD).Trim()
if ($CurrentBranch -ne $FeatureBranch -or $LocalSha -ne $ExpectedSha) {
  Write-Error "WINDOWS_REMOTE_IDENTITY_BLOCKED: branch or SHA mismatch"
  exit 1
}
```

Alias можно изменить через `$RemoteName`, но evidence всегда включает alias,
проверенный corporate host и exact fetched/local SHA. Имя alias само по себе не
доказывает remote identity.

## 3. Подготовить ignored result и host profile

```powershell
New-Item -ItemType Directory -Force `
  .reports/slider-diagram/windows-pilot | Out-Null
Copy-Item `
  docs/slider-diagram-autotests/windows-pilot-result.example.yaml `
  .reports/slider-diagram/windows-pilot/result.yaml
git check-ignore .reports/slider-diagram/windows-pilot/result.yaml

New-Item -ItemType Directory -Force .codex-hook-local | Out-Null
Copy-Item configs/hosts/slider-diagram.windows.example.json `
  .codex-hook-local/slider-diagram.windows.json
git check-ignore .codex-hook-local/slider-diagram.windows.json
```

Обе команды `git check-ignore` ожидают exit `0`.

В `.codex-hook-local/slider-diagram.windows.json` заменить sentinel-значения
локальными абсолютными roots зон:

- `codexCli`;
- `chartsAutotests`;
- `sliderChartsMsOffice`;
- `sliderChartsCore`.

В handoff сообщается только `AVAILABLE|UNAVAILABLE`, сами paths не передаются.

## 4. Проверить PowerShell syntax

```powershell
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
  (Resolve-Path "scripts/codex-hooks/Invoke-CodexHook.ps1"),
  [ref]$null,
  [ref]$errors
) | Out-Null
if ($errors.Count -gt 0) { $errors; exit 1 }

$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
  (Resolve-Path "scripts/sync-gitlab-credential.ps1"),
  [ref]$null,
  [ref]$errors
) | Out-Null
if ($errors.Count -gt 0) { $errors; exit 1 }
```

Ожидаемый exit для каждого syntax check: `0`. Credential helper не запускать.

## 5. Выполнить read-only pre-task

```powershell
pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-task `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone chartsAutotests
```

Ожидаемый exit:

- `0`, если `codexCli` и `chartsAutotests` доступны;
- optional product zone может дать `WARN` без изменения exit;
- required/selected unavailable zone должна дать exit `1`.

## 6. Проверить fail-closed cases

```powershell
$PilotTemp = Join-Path ([IO.Path]::GetTempPath()) `
  ("slider-diagram-pilot-" + [guid]::NewGuid())
New-Item -ItemType Directory -Force $PilotTemp | Out-Null
$MalformedProfile = Join-Path $PilotTemp "malformed-profile.json"
'{"version":1,"zones":[]}' | Set-Content `
  -LiteralPath $MalformedProfile -Encoding utf8

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit -Profile $MalformedProfile `
  -Zone chartsAutotests -Path tests\sample.spec.ts -Operation write

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone sliderChartsCore -Path src\chart.ts -Operation write

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone chartsAutotests -Path ..\outside.txt -Operation write
```

Ожидаемый exit каждой команды: `1` с безопасным `FAIL`.

## 7. Проверить allowed paths

```powershell
pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone chartsAutotests -Path tests\sample.spec.ts -Operation write

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-edit `
  -Profile .codex-hook-local/slider-diagram.windows.json `
  -Zone sliderChartsCore -Path src\chart.ts -Operation read
```

Ожидаемый exit каждой команды: `0` с `PASS path-access-policy`.

## 8. Проверить secret filename guard

Проверка использует только пустые файлы во временном Git repository:

```powershell
$TempRepo = Join-Path $PilotTemp "secret-guard-repo"
New-Item -ItemType Directory -Force $TempRepo | Out-Null
git -C $TempRepo init -q -b feature/windows-pilot
New-Item -ItemType File -Force (Join-Path $TempRepo ".env") | Out-Null
New-Item -ItemType File -Force `
  (Join-Path $TempRepo "token-store.json") | Out-Null
git -C $TempRepo add -f .env token-store.json

$SecretProfile = Join-Path $PilotTemp "secret-profile.json"
$Profile = Get-Content `
  .codex-hook-local/slider-diagram.windows.json -Raw | ConvertFrom-Json
$Profile.zones.codexCli.path = $TempRepo
$Profile | ConvertTo-Json -Depth 8 | Set-Content `
  -LiteralPath $SecretProfile -Encoding utf8

pwsh -NoProfile -File scripts/codex-hooks/Invoke-CodexHook.ps1 `
  -Phase pre-commit -Profile $SecretProfile `
  -Zone codexCli -Path README.md -Operation write
```

Ожидаемый exit: `1`, check ID
`forbidden-secret-files-not-staged`. Содержимое файлов не должно появиться в
output.

## 9. Cleanup и handoff

```powershell
Remove-Item -LiteralPath $PilotTemp -Recurse -Force
```

Локальный profile можно сохранить для следующих запусков. Заполненный
`.reports/slider-diagram/windows-pilot/result.yaml` передаётся Controller-у,
но не добавляется в Git.

Handoff должен содержать:

- feature SHA;
- remote alias и подтверждение corporate host без remote URL;
- `IGNORED_PRESENT|ABSENT` для `.codex/config.toml`;
- Windows и PowerShell versions без host name;
- exit и status каждого case;
- availability по zone ID без paths;
- подтверждение отсутствия system/credential mutations;
- cleanup temporary profile/repository;
- итог `WINDOWS_PILOT_PASS|WINDOWS_PILOT_BLOCKED`.
