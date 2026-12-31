# Локальные плагины OpenCode V2

## Запуск на Mac с OpenCode 2.0.32

Регулярная команда: `./scripts/open-opencode-controller-session.sh`.
Shell-launcher определяет V2 и вызывает `scripts/launch-opencode-qa-v2.mjs`:
отдельный сервер получает проектный `.env`, TUI подключается к нему через
`--server`. Старые `--port`, `--hostname`, `--model` не передаются в TUI V2.
Выбранная владельцем модель `ExampleOrg-Corporate/GLM-5.3-Flash` проверяется через
API существующей сессии; отсутствующая сессия не создаётся. Общий фоновый
сервис не перезапускается. Занятый порт 4096 требует закрыть прежний QA-сервер;
launcher не завершает чужие процессы. При выходе из TUI завершается только
его собственный сервер. Секреты в параметры команд и отчёты не передаются.

Проверка без TUI, prompt и обращения к модели:
`OPENCODE_QA_CHECK=1 ./scripts/open-opencode-controller-session.sh`.
Она проверяет сессию, загрузку плагинов и статусы MCP и закрывает свой сервер.
Активация реестров V2 асинхронна: пустой список и `pending` не означают PASS.
До открытия TUI launcher ждёт обязательные плагины и конечные статусы MCP.
Для GitLab launcher синхронизирует `.env` в ignored `.opencode/gitlab-token`
атомарно с правами `600`. При тестировании с временным `.env` рабочий файл
не меняется; отдельный путь задаётся через `OPENCODE_QA_TOKEN_FILE`.
Контрактный тест: `node --test scripts/tests/test-launch-opencode-v2.mjs`.

В пользовательском глобальном конфиге V1-плагины `opencode-ignore`,
`opencode-pty`, `opencode-openai-codex-auth`, `opencode-qwencode-auth` не должны
оставаться активными без подтверждённой поддержки V2: они вызывают ошибку
default definition. Их отключение не удаляет сохранённые credentials;
корпоративный плагин и проектные gates сохраняются.

Три проектных плагина в `.opencode/plugins/` экспортируют default definition
с устойчивым `id` и `setup(context)` для OpenCode 2.0.30. Именованные фабрики
и `server` сохранены для V1 и существующих контрактных тестов. Новая runtime
зависимость не добавлена: `Plugin.define` в SDK 2.0.30 возвращает definition
без преобразования.

Адаптер `scripts/lib/opencode-v2-plugin.mjs` связывает V2 `session.prompt`,
`session.context` и `tool.execute.before/after` с существующей логикой.
Вход берётся из `event.input`, результат — из `event.result.content` только
для completed; error не создаёт receipt. Подсказки добавляются как текстовые
SystemPart, данные сессий изолированы.

Сохраняются привязка receipt к session/repository/HEAD, бюджет
трёх чтений, Figma skill/context/screenshot gate и существующие явные fallback.
Наличие загружаемого плагина не доказывает доступность самого MCP.

Проверки из корня проекта:

```sh
node --test scripts/tests/test-opencode-v2-plugins.mjs
node --test scripts/tests/test-opencode-figma-context-gate.mjs
opencode api plugin.list --param 'location[directory]=<абсолютный путь проекта>'
```

Пути MCP проверяются отдельно:

```sh
node --test scripts/tests/test-opencode-project-mcp.mjs
./.venv/bin/python -m pytest scripts/tests/test_launch_opencode_qa.py -q
```

В `opencode.json` нет абсолютных путей конкретного писателя. Проектный
`scripts/run-opencode-project-mcp.mjs` вычисляет корень своего checkout.
На Linux/macOS он вызывает штатный shell-launcher. В Windows для WSL UNC
он вызывает `wsl.exe --distribution <имя> --cd <Linux-корень> --exec sh ...`,
не Windows CMD. Playwright/npx также запускается внутри целевого окружения.

Локальный ignored `.opencode/mcp-local.json` может назначить компоненту
собственный `script` — абсолютный путь целевого окружения. Если в linked
worktree писателя overlay отсутствует, `run-opencode-project-mcp.mjs` берёт
профиль основного checkout, поэтому MCP поднимается в любой сессии. На qa-pc
профиль содержит только локальные пути и не отправляется на Mac. Не переносить
туда секреты: профиль содержит только пути. Без override Mac продолжает
использовать launcher своего checkout и собственную инфраструктуру.

После обновления перезапустить используемый экземпляр OpenCode и проверить
список плагинов: `slider.figma-context-gate`, `slider.skill-router`. Простое
исчезновение ошибки загрузки не заменяет проверку готовности через
`runtimeReady`. Сторонние глобальные npm-плагины и плагины других
проектов этим изменением не обновляются.

Общий source-маршрут всех моделей Codex/OpenCode —
`graphify-first`; навык автоматически обнаруживается в `.agents/skills/`.
Проверка: `node scripts/tests/eval-graphify-first.mjs`.

При миграции фактический `plugin.list` установленного OpenCode 2.0.30
с явным location WSL-проекта подтвердил `active` у всех трёх локальных плагинов.
Запрос без location может показать пустой список домашнего каталога — это
не проверка проектной загрузки. Модель и агентская сессия для диагностики не нужны.

Windows → WSL initialize для Slider Context проверен без модели. Авторизация GitLab — отдельная проверка, исправление путей не означает её
восстановления. Секреты и авторизация не меняются.

Контракт: https://opencode.ai/v2/docs/build/plugins/migrate-v1/

На Windows фоновые вызовы Node в `skill-router`, Git в source-gate и процессы
проектного MCP-launcher запускаются с `windowsHide: true`. Это предотвращает
всплывающие консоли при отправке промпта и проверке инструментов, сохраняя
стандартные потоки MCP и результат проверок. Регрессия скрытия консоли входит
в `node --test scripts/tests/test-opencode-v2-plugins.mjs`.
