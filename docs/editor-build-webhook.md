# Перезапуск сборки Editor

`editor-build-webhook.sh` запускает `editor-build.sh` через внутренний
webhook-сервис сборки редактора на GitLab.

Это вариант `olddev` деплоя этапа `testing`. Единая точка с обязательным
выбором варианта — `scripts/editor-deploy.sh --target olddev <frontend-sha>
<backend-sha>` (локальный вариант — `--target local`, см.
[нативный стенд](slider-ai/local-editor-native-stand.md)).

```bash
./scripts/editor-build-webhook.sh
```

Успешный ответ сервиса:

```json
{"success":true}
```

По умолчанию используется внутренний адрес `http://193.168.3.106:8001` и
таймаут 900 секунд. Для другого окружения адрес и таймаут задаются без правки
скрипта:

```bash
EDITOR_BUILD_WEBHOOK_URL=http://build-host:8001 \
EDITOR_BUILD_WEBHOOK_TIMEOUT=1200 \
./scripts/editor-build-webhook.sh
```

Скрипт проверяет HTTP-ошибки и требует `success=true`; подробный лог сборки
нужно смотреть в сообщении build-сервиса или в карточке Bitrix.

`{"success":true}` — только acknowledgment запроса, не доказательство сборки.
Терминальный результат сборки предоставляет пользователь отдельным сообщением
с `build:<id>` (frontend/backend SHA). После ack ждать этого сообщения: не
опрашивать endpoint в поисках результата, не начинать testing и не запускать
повторную сборку без новой явной команды. Acknowledgment и timeout не являются
terminal evidence.

## Проверка фактически загруженного Editor

После авторизации откройте любую презентацию по адресу
`https://staging.example.internal/dashboard/edit_pres?presentation_id=<ID>` и
посмотрите ответ документа в сетевом журнале браузера. В предпоследней строке
ответа должен быть marker вида:

```text
/*! Last hash: 548eb51a4 */
```

Значение после `Last hash:` — короткий hash коммита Editor, bundle которого
загружен в текущем редакторе. Сопоставляйте его с commit SHA ветки `stage`,
полученным через GitLab MCP или из сообщения сборки. Для проверки достаточно
самого marker: cookies, `Authorization`, query-параметры и полный HAR в
репозиторий не сохраняются и в отчёты не копируются.

Если marker отсутствует или hash не совпадает с ожидаемым `stage`, результат
считайте неподтверждённым и повторите проверку после обновления страницы и
завершения деплоя.

Для повторяемой проверки через уже авторизованный Chromium используйте CDP:

```bash
./.venv/bin/python scripts/editor_runtime_state.py \
  --cdp-url http://127.0.0.1:9222 \
  --presentation-id 13615
```

Скрипт возвращает JSON со статусом `PASS`, `UNCONFIRMED` или `BLOCKED` и не
выводит cookies или заголовки авторизации. В браузере должна быть активна
авторизованная сессия; при отсутствии CDP-сессии сначала запустите Chromium с
удалённой отладкой и войдите в olddev вручную.

### REST-вариант

Backend предоставляет `POST /api/v1/auth/login` с JSON-полями `email` и
`password`. Полученный access token можно использовать без браузера:

```bash
SLIDER_EMAIL='user@example.com' \
SLIDER_PASSWORD='...' \
./.venv/bin/python scripts/editor_runtime_state.py --rest --presentation-id 13615
```

При наличии уже выданного токена достаточно задать `SLIDER_ACCESS_TOKEN`.
Секреты используются только в памяти процесса, не сохраняются и не печатаются.
