[CmdletBinding()]
param(
    [string]$EnvPath = (Join-Path $HOME ".codex\local-secrets.env"),
    [string]$VariableName = "GITLAB_PERSONAL_TOKEN",
    [string]$HostName = "gitlab.example.internal",
    [string]$UserName = "oauth2"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Read-DotEnvValue {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path,
        [Parameter(Mandatory = $true)]
        [string]$Name
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Локальный vault не найден"
    }

    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match "^\s*#" -or [string]::IsNullOrWhiteSpace($line)) {
            continue
        }
        if ($line -match "^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$") {
            if ($matches[1] -ne $Name) {
                continue
            }
            $value = $matches[2].Trim()
            if (
                ($value.StartsWith('"') -and $value.EndsWith('"')) -or
                ($value.StartsWith("'") -and $value.EndsWith("'"))
            ) {
                $value = $value.Substring(1, $value.Length - 2)
            }
            return $value
        }
    }

    throw "Запрошенная переменная отсутствует в локальном vault"
}

$token = Read-DotEnvValue -Path $EnvPath -Name $VariableName
if ([string]::IsNullOrWhiteSpace($token)) {
    throw "Запрошенная переменная пуста"
}

$git = Get-Command git -ErrorAction Stop
$credential = @(
    "protocol=https"
    "host=$HostName"
    "username=$UserName"
    "password=$token"
    ""
) -join "`n"

$credential | & $git.Source credential approve
if ($LASTEXITCODE -ne 0) {
    throw "Git credential approve завершился с ошибкой для host $HostName"
}

Write-Host "Git credential сохранён для host $HostName."
