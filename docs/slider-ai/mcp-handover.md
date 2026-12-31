# Handover: MCP-контур агента QA (для второго писателя)

Адресат: второй писатель (сейчас — `qa-pc`).
Назначение: какие MCP-серверы использует агент, как они поднимаются, откуда
берутся и как проверить работоспособность. Секреты здесь не приводятся — только
имена переменных и пути.

## 1. Что реально подключено

| Сервер | Тип | Назначение | Как поднимается | Источник истины |
| --- | --- | --- | --- | --- |
| `slider-context` | local (stdio) | переносимый intake: Bitrix, Yandex Wiki, Figma REST (7 инструментов, включая `slider_figma_get_file`) | лаунчер `scripts/run-slider-context-mcp.sh` → `.venv/bin/python scripts/slider_context_mcp.py` | `configs/mcp/slider-context.json` |
| `gitlab` | remote | MR/pipelines/issues корпоративного GitLab | `https://mcp.example.internal/gitlab`, заголовок `Authorization: Bearer {env:GITLAB_TOKEN}` | `opencode.json` |
| `playwright` | local (stdio) | UI-бrowser automation (headless, изолированный контекст) | `npx -y @playwright/mcp@0.0.83 --headless --isolated --no-sandbox --viewport-size 1920x1080` (версия закреплена в нативной Windows-ветке обёртки) | `opencode.json` |

Официальный hosted Figma MCP (`https://mcp.figma.com/mcp`) в обычном конфиге
не регистрируется, чтобы не отображаться в `mcp list` выключенным. QA получает
макеты через `slider-context`; для design-to-code канал добавляют отдельно.

Дополнительные инструменты (chrome-devtools, web-reader/search, zread) приходят
из клиентского plugin-слоя (`~/.config/opencode/opencode.jsonc`: `@example-org/…`,
`@tarquinen/opencode-dcp`, `opencode-ignore`, `opencode-pty`) и в проектном MCP
блоке не объявлены — проверяйте их наличие в своём клиенте отдельно.

## 2. Как получить и установить

1. **slider-context**: Python-venv проекта (`./.venv`, зависимости из
   `requirements-tools.txt`); секреты — в проектном `.env` (имена:
   `CORP_FIGMA_TOKEN`, `GITLAB_TOKEN`, `YANDEX_WIKI_OAUTH_TOKEN`,
   `YANDEX_WIKI_ORG_ID`). Значения выдаёт владелец.
2. **Playwright MCP**: `npx` (Node 18+), первого запуска достаточно.

## 3. Проводка в клиенте

- Проектный конфиг: `opencode.json` (клиент идёт вверх от cwd до корня
  worktree); глобальный: `~/.config/opencode/opencode.jsonc` (только `plugin`).
  Проектный выигрывает (deep-merge).
- Канон проектного MCP — `configs/mcp/slider-context.json`; подключения
  сверяются через `scripts/sync-agent-client-environment.py --check`.
- Конфиг читается **один раз при старте** — после правки нужен перезапуск
  клиента.

## 4. Проверка работоспособности (receipts)

- `slider-context`: stdio `tools/list` → 7 инструментов, включая
  `slider_figma_get_file`; smoke на макете `6976-74787` → `status: RESOLVED`,
  `channel: figma-rest-api`.
- `gitlab_whoami` → корпоративная identity; read-инструменты MR/issue доступны.
- Playwright MCP: любой UI-smoke открывает страницу в headless-контексте.

## 5. Что нужно запросить у владельца

1. Значения токенов для проектного `.env` (имена см. §2) — в чат/документы не
   переносятся.

## 6. Черновик сообщения в канал писателей (публикуется после одобрения владельца)

```text
### <UTC> · slider-web-control-plane · MCP-контур агента

Передаю контур MCP для второго писателя: slider-context (7 инструментов:
Bitrix/Wiki/Figma REST),
gitlab (remote, Bearer test-token), playwright (npx, headless). Конфиг —
проектный opencode.json + канон configs/mcp/*.json; читается при старте.
Figma MCP отключён решением владельца, максимум данных берётся корпоративным
токеном через slider-context. Полный handover: docs/slider-ai/mcp-handover.md.
Прямые push в main ранее выполнены по явной инструкции владельца; далее
работаю ветка+MR.
```


## 7. Токены и ключи для MCP (передача вне git)

Значения секретов в репозиторий, отчёты и чат не попадают. Ниже — только имена,
назначение и места хранения; значения передаются защищённым каналом.

| Переменная | Для чего | Где хранится у первого писателя |
| --- | --- | --- |
| `CORP_FIGMA_TOKEN` | `slider-context` → `slider_figma_get_*` (Figma REST) | проектный `.env` |
| `GITLAB_TOKEN` | remote-MCP `gitlab` (`Authorization: Bearer`) и GitLab REST через `slider-context` | локальный vault `~/.codex/local-secrets.env` |
| `YANDEX_WIKI_OAUTH_TOKEN` | `slider_wiki_read_page` (Yandex Wiki REST), нужен scope `wiki:read` | передаётся владельцем **отдельным пакетом** |
| `YANDEX_WIKI_ORG_ID` | Yandex Wiki REST (ID организации) | передаётся владельцем **отдельным пакетом** |
| `bitrix24_login`, `bitrix24_password` | Bitrix REST reader (`scripts/bitrix-task-read.py`) | проектный `.env` |

Порядок передачи:

1. Значения выгружаются в отдельный файл с правами `600`, содержащий только
   перечисленные переменные (текущий комплект: 4 значения — Figma, GitLab, Bitrix
   login/password; Yandex Wiki — отдельный пакет владельца).
2. Файл передаётся второму писателю вне git — по согласованному каналу
   (SSH/локальная сеть), после чего значения переносятся в его локальный
   `.env`/vault с правами `600`.
3. Файл-комплект после переноса удаляется; в репозитории остаются только имена
   переменных.
