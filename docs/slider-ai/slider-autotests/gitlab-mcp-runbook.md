# GitLab MCP runbook для QA-control

## Назначение

Runbook описывает безопасное использование корпоративного GitLab MCP в
QA-control flow проекта `slider-autotests`. Canonical policy хранится в
`docs/slider-ai/slider-autotests/mcp-allowlist-policy.md`; этот файл описывает
практический порядок проверки и сбора evidence.

## Секреты

- endpoint: `https://mcp.example.internal/gitlab`;
- переменная токена: `GITLAB_TOKEN`;
- локальный vault: `~/.codex/local-secrets.env`;
- значения токенов, `Authorization` header, PAT, CI variables и plaintext
  credentials не выводятся в отчёты, логи, Markdown и финальные ответы.

## Health check

1. Проверить локальную регистрацию MCP:

   ```bash
   codex mcp get gitlab
   ```

2. Убедиться, что native GitLab MCP read tools присутствуют в callable tool
   registry. Наличие `gitlab` в `codex mcp list` без callable tools не является
    успешным preflight; зафиксировать `mcp-tool-unavailable` и перейти к Git по SSH.
3. Проверить identity без вывода токена: `whoami`.
4. Для `native-mcp` проверить writable QA/SDET-проекты:

   ```text
   get_project(project_id: 32)
   get_project(project_id: 17)
   ```

5. Пользовательский QA/SDET ownership allowlist:

   ```text
   slider-web-control-plane — current remote: GitHub, GitLab MCP not applicable
   slider-autotests — pugachevigor/slider-autotests, project_id: 32
   slider-qa-docs — pugachevigor/slider-qa-docs, project_id: 17
   charts-autotests — owned, GitLab identity NOT_RESOLVED/NOT_VISIBLE
   ```

Если `whoami` или `get_project` возвращают `401`, `403` или project not found,
зафиксировать ошибку MCP и не менять токен в репозитории. Разрешён независимый
read-only доступ по SSH после проверки точного host/namespace/project; успех SSH
не означает восстановления авторизации MCP.

## Обязательный evidence channel

Для одного QA run выбирается ровно один channel:

```yaml
gitlab_evidence_channel:
  channel: native-mcp|git-readonly-fallback
  fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable|mcp-auth-unavailable|mcp-project-preflight-failed
  preflight: pass|blocked|not-available-via-fallback
```

`native-mcp` — первичный канал. `git-readonly-fallback` напрямую по SSH разрешён
при доказанной недоступности tools, transport, авторизации (401/403) или
identity/project preflight. Обязательная попытка прямого JSON-RPC не нужна.
SSH host/namespace/project и доступ проверяются отдельно; причину сбоя MCP
сохранить в evidence. Fallback не расширяет разрешения на push, merge, build,
deploy или authored edits в product source.
Fallback доказывает только remote refs, source sync и exact diff; MR, issues,
discussions, pipelines и GitLab identity получают
`not-available-via-fallback`.

Исполняемый fallback использует read-only remote inspection с явными refspecs:

```bash
git -C <repo> ls-remote git@gitlab.example.internal:<namespace>/<project>.git refs/heads/stage
git -C <repo> fetch git@gitlab.example.internal:<namespace>/<project>.git \
  +refs/heads/prod:refs/remotes/origin/prod \
  +refs/heads/stage:refs/remotes/origin/stage
git -C <repo> rev-parse origin/prod
git -C <repo> rev-parse origin/stage
```

Read tools разрешены для всех проектов, видимых токену, когда проект относится
к текущей задаче. `git clone` разрешён в явно выбранный локальный каталог как
read-only подготовка; перед clone проверяются project identity, target path и
отсутствие конфликтующего checkout. Clone не расширяет write scope и не
разрешает push, branch creation или remote mutation.

## Read-first сценарии

GitLab MCP используется как read-first live GitLab/MR/branch/CI evidence:

- подтвердить remote `prod`/`stage` refs и SHA;
- получить MR metadata, MR diff и discussions для intent/attribution;
- повторно проверить `stage` после индексации;
- проверить pipeline/job status только как optional diagnostics;
- прочитать очищенный job log;
- прочитать remote файл, если нужен exact remote content.

Рекомендуемый порядок для targeted-feature QA:

1. При наличии сохранить `telegram_success`, `runtime_bundle_identity`,
   `version_endpoint` или `server_deployment_report` как optional diagnostics.
   Эти данные и их совпадение с `stage` не являются условием начала QA.
2. Через `native-mcp` проверить ожидаемый project/remote для каждого product
   repo из scope либо заранее зафиксировать разрешённый fallback reason.
3. Получить remote `stage` выбранным channel как `stage_sha_before_index`.
4. MR/commits/tasks собрать в `change_inventory`; количество MR не ограничено,
   а MR diff не является primary release scope.
5. Для каждого local repo проверить clean worktree и
   выполнить `fetch --prune`, `switch stage`, `pull --ff-only origin stage`.
6. Доказать `local_stage_sha == remote_stage_sha == stage_sha_before_index`,
   сверить source freshness по `graphify-first` с receipts в `context_gate_v1`.
7. Повторно получить remote `stage` тем же channel как
   `stage_sha_after_index`; при изменении остановиться с
   `STAGE MOVED DURING INDEX`.
8. Тем же channel получить актуальный remote `prod_sha` и построить exact tree diff
   `prod_sha..stage_sha_after_index`. `prod` не checkout-ить и не индексировать.
9. `list_pipelines`/jobs/logs использовать только если evidence доступен и
   полезен для диагностики. Отсутствие pipeline не блокирует QA при Telegram
   success и успешном olddev smoke.

GitLab evidence добавляется в финальный отчёт как `gitlab_evidence`.

## Write-gated сценарии

Write tools заблокированы по умолчанию и разрешимы только для проекта из
четырёхэлементного QA/SDET ownership allowlist после доказанного exact
host/namespace/project ID. Неразрешённая identity не считается совпадением по
похожему имени. Для product repositories и любых других проектов write tools
запрещены. Перед любым допустимым write tool агент останавливается с
`GITLAB WRITE BLOCKED` и ждёт explicit human approval.

Approval должен назвать:

- `project_id`;
- target branch/ref, MR id, issue id или pipeline id;
- конкретный tool/action;
- безопасный preview payload без секретов;
- ожидаемый rollback/cleanup, если действие меняет состояние.

Без такого подтверждения запрещены `create_branch`, `create_or_update_file`,
`create_merge_request`, `comment_on_mr`, `approve_mr`, `merge_mr`,
`create_issue`, `comment_on_issue`, `update_issue`, `retry_pipeline`,
`cancel_pipeline`.

## Failure modes

| Сбой | Действие |
| --- | --- |
| `401 Unauthorized` | Проверить наличие `GITLAB_TOKEN` в runtime/vault; не выводить значение |
| `403 Forbidden` | Сохранить ошибку MCP; для refs/diff разрешён независимый read-only Git по SSH, права токена не считать восстановленными |
| project not found | Проверить `project_id: 32` и namespace, не искать широким write scope |
| stale ref | Зафиксировать remote SHA и сравнить с локальным `git fetch`/`git diff` |
| missing pipeline | Указать `pipeline_evidence: not-found`; не блокировать runtime-confirmed deploy |
| local stage mismatch | Остановиться с `LOCAL STAGE SYNC BLOCKED`; не использовать локальный source для verdict |
| stage changed during index | Остановиться с `STAGE MOVED DURING INDEX`; получить новое deployment evidence и повторить sync/update |
| runtime SHA отсутствует, не совпадает или marker устарел | Зафиксировать optional diagnostics и продолжить по source freshness gate |
| raw log contains secret-like data | Остановиться, не коммитить raw log, сохранить только очищенный summary |

## Conversion

GitLab MCP-находка не является покрытием сама по себе. Каждая находка получает
conversion status:

- `automated`;
- `manual-only`;
- `blocked-by-testability`;
- `blocked-by-env`;
- `rejected-noise`.

Deployment evidence не равно `APPROVE`. MR diff не равен release scope. Pipeline
green и job log не равны runtime evidence.

## Запрещено в отчётах

- токены, PAT, cookies, JWT, Authorization headers;
- CI variables и secret-like строки из job logs;
- raw private URLs и персональные данные;
- полные raw logs без очистки;
- утверждение, что GitLab MCP заменяет Graphify, pytest или runtime evidence.

## Формула источников

```text
GitLab MCP = live prod/stage SHA, MR/commit/task attribution и optional CI evidence.
prod_sha..stage_sha = primary release scope.
local stage @ stage_sha = runtime-aligned source tree.
direct reads = exact-content для changed files.
pytest/runtime = поведенческое доказательство.
```
