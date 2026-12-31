param(
    [ValidateSet("pre-task", "pre-edit", "pre-commit", "post-task")]
    [string]$Phase = "pre-task",
    [string]$Profile = "",
    [string]$Zone = "",
    [string]$Path = "",
    [ValidateSet("read", "write", "update")]
    [string]$Operation = "read"
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Runner = Join-Path $ScriptDir "run-codex-hook.js"
$RunnerArgs = @("--phase", $Phase, "--operation", $Operation)

if (-not [string]::IsNullOrWhiteSpace($Profile)) {
    $RunnerArgs += @("--profile", $Profile)
}
if (-not [string]::IsNullOrWhiteSpace($Zone)) {
    $RunnerArgs += @("--zone", $Zone)
}
if (-not [string]::IsNullOrWhiteSpace($Path)) {
    $RunnerArgs += @("--path", $Path)
}

& node $Runner @RunnerArgs
exit $LASTEXITCODE
