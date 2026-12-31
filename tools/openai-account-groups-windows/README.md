# Группы OpenAI и лимиты: перенос на Windows

Пакет для OpenCode V2 (исходная проверенная версия API — 2.3.0).
Создаёт группы `Codex (<email>)` и `ChatGPT (<email>)`, подписи моделей
и блок «Лимиты OpenAI» в боковой панели открытой сессии.
Модели берутся из каталога соответствующей учётки; подписка и доступные
модели на другом ПК могут отличаться. Пакет не переносит прочие настройки Mac.

## Подготовка

Обе нужные учётки уже должны быть авторизованы через `/connect` на Windows.
Нужны их **локальные credentialID** и email. ID с Mac не подходят.
Установщик их запрашивает, но не извлекает из хранилища OAuth.

Безопасный штатный способ получить ID через интерфейс Windows пока не
подтверждён. Если ID неизвестны, **не запускайте установку наугад**:
нужна локальная проверка доступного API/интерфейса OpenCode на Windows.
Не выгружайте `/api/credential`: текущая версия возвращает также секреты.
Не присылайте базу, токены или полный вывод этого endpoint.

## Установка

Распакуйте весь ZIP. В PowerShell перейдите в каталог пакета:

```powershell
# Сначала просмотр предполагаемого действия (запросит email и ID):
.\install-openai-account-groups.ps1 -WhatIf
# Установка:
.\install-openai-account-groups.ps1
```

Если Windows блокирует скачанный скрипт, сначала проверьте его содержимое
и примените `Unblock-File .\install-openai-account-groups.ps1`.
Не отключайте ExecutionPolicy для всей машины.

Параметры для повторяемого запуска:

```powershell
.\install-openai-account-groups.ps1 `
  -CodexEmail 'first@example.test' -CodexCredentialId 'cred_LOCALFIRST' `
  -ChatGPTEmail 'second@example.test' -ChatGPTCredentialId 'cred_LOCALSECOND'
```

Используйте реальные локальные ID вместо примеров.
По умолчанию каталог — `$HOME\.config\opencode`, либо
`$env:XDG_CONFIG_HOME\opencode`, если переменная задана.
Для другого каталога укажите `-ConfigRoot 'D:\config\opencode'`.
Общий `opencode.json(c)` не меняется: используется discovery каталога
`plugins\openai-account-groups`. Не добавляйте вторую копию этого плагина
через `plugins` в конфиге.

В OpenCode выполните `/reload`, откройте сессию:

- `/models`: две группы и правильные подписи;
- `/openai-usage`: лимиты обеих учёток;
- боковая панель: «Лимиты OpenAI»;
- при несовпадении email и credentialID запрос должен отклоняться,
  а не уходить через другую учётку.

Node.js нужен только для автономного запуска проверок:

```powershell
node --test plugin/test/*.test.mjs
```

## Безопасность и откат

В `accounts.json` записываются только email, подписи и локальные ID.
OAuth разрешается через OpenCode во время работы, email проверяется в памяти.
Авторизация отправляется только на backend ChatGPT.
В ZIP нет токенов, базы OpenCode, Keychain, cookies и скрипта `usage.py`.
Не добавляйте их при пересылке пакета.

При повторной установке прежний каталог перемещается в
`<ConfigRoot>\plugin-backups\openai-account-groups-<случайный ID>`.
Для отката остановите использование плагина, переместите текущий каталог
вне `plugins`, верните выбранный backup как `plugins\openai-account-groups`,
выполните `/reload`. Для удаления также переместите каталог вне `plugins`.
После проверки удалите ненужные резервные копии: они содержат email и ID.

Проверки маршрутизации и загрузки привязок выполняются на Mac.
В PowerShell 7 на Mac проверены `-WhatIf`, установка и повторная установка
с резервной копией. Windows PowerShell 5.1 и живой OpenCode на Windows
требуют отдельной проверки.
