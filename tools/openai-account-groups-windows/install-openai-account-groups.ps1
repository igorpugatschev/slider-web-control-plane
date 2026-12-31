#requires -Version 5.1
[CmdletBinding(SupportsShouldProcess)]
param(
    [string]$ConfigRoot,
    [string]$CodexEmail,
    [string]$CodexCredentialId,
    [string]$ChatGPTEmail,
    [string]$ChatGPTCredentialId
)
$ErrorActionPreference = 'Stop'
if (-not $ConfigRoot) {
    $base = if ($env:XDG_CONFIG_HOME) { $env:XDG_CONFIG_HOME } else { Join-Path $HOME '.config' }
    $ConfigRoot = Join-Path $base 'opencode'
}
if (-not $CodexEmail) { $CodexEmail = Read-Host 'Email первой учётки (Codex)' }
if (-not $CodexCredentialId) { $CodexCredentialId = Read-Host 'Локальный credentialID первой учётки (cred_...), НЕ токен' }
if (-not $ChatGPTEmail) { $ChatGPTEmail = Read-Host 'Email второй учётки (ChatGPT)' }
if (-not $ChatGPTCredentialId) { $ChatGPTCredentialId = Read-Host 'Локальный credentialID второй учётки (cred_...), НЕ токен' }
foreach ($email in @($CodexEmail, $ChatGPTEmail)) {
    if ($email -notmatch '^[^@\s]+@[^@\s]+$') { throw 'Некорректный email.' }
}
foreach ($id in @($CodexCredentialId, $ChatGPTCredentialId)) {
    if ($id -cnotmatch '^cred_[A-Za-z0-9]+$' -or $id -match 'REPLACE') { throw 'Нужен локальный credentialID вида cred_..., не токен и не пример.' }
}
if ($CodexEmail -eq $ChatGPTEmail -or $CodexCredentialId -eq $ChatGPTCredentialId) {
    throw 'Укажите две разные учётки и два разных локальных ID.'
}
$source = Join-Path $PSScriptRoot 'plugin'
if (-not (Test-Path (Join-Path $source 'index.mjs'))) { throw 'Каталог plugin отсутствует. Распакуйте весь ZIP.' }
$destination = Join-Path $ConfigRoot 'plugins\openai-account-groups'
$accounts = @(
    [ordered]@{ providerID = 'openai'; label = 'Codex'; email = $CodexEmail; credentialID = $CodexCredentialId },
    [ordered]@{ providerID = 'openai-chatgpt'; label = 'ChatGPT'; modelLabel = "ChatGPT: $ChatGPTEmail"; email = $ChatGPTEmail; credentialID = $ChatGPTCredentialId }
)
if ($PSCmdlet.ShouldProcess($destination, 'Установить плагин и локальные привязки без переноса OAuth')) {
    if (Test-Path $destination) {
        $backupRoot = Join-Path $ConfigRoot 'plugin-backups'
        New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
        $backup = Join-Path $backupRoot ("openai-account-groups-" + [guid]::NewGuid().ToString('N'))
        Move-Item -LiteralPath $destination -Destination $backup
        Write-Host "Предыдущая версия: $backup"
    }
    New-Item -ItemType Directory -Force -Path $destination | Out-Null
    Copy-Item -Path (Join-Path $source '*') -Destination $destination -Recurse
    $json = ConvertTo-Json -InputObject $accounts -Depth 4
    [IO.File]::WriteAllText((Join-Path $destination 'accounts.json'), $json, [Text.UTF8Encoding]::new($false))
    Write-Host "Установлено: $destination"
    Write-Host 'В OpenCode: /reload, затем /models и /openai-usage. Проверьте боковую панель в открытой сессии.'
}
