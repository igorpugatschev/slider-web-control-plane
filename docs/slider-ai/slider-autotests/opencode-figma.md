# Figma для OpenCode CLI

Проектная интеграция даёт OpenCode корпоративный QA-контур Figma и отдельный
optional design-to-code канал:

1. корпоративный read-only канал `slider_figma_get_node`, использующий
   `CORP_FIGMA_TOKEN` из проектного `.env`;
2. официальный remote MCP `https://mcp.figma.com/mcp`, который не входит в
   обычный конфиг и добавляется отдельно только для design-to-code;
3. проектный skill `figma-design-to-code`;
4. `.opencode/plugins/figma-context-gate.js`, который связывает Figma URL,
   загрузку skill и подходящий QA/design-to-code receipt до записи файлов.

Плагин загружается только при новом запуске OpenCode. Для QA логин и пароль
Figma не передаются агенту: `figma_read.py` читает `CORP_FIGMA_TOKEN` (или
`FIGMA_TOKEN`) напрямую из проектного `.env`; MCP-обёртка передаёт путь
`--env-path <repo>/.env` явно. Значение отправляется только в Figma REST API как
`X-Figma-Token`, не хранится в конфиге и не выводится в логи.

Официальный hosted MCP не входит в обычный `opencode.json`, чтобы не показывать
в `mcp list` выключенный сервер. Для отдельной задачи реализации по макету
добавьте его явно, перезапустите OpenCode и пройдите OAuth через `/mcps`:

```bash
opencode mcp add figma --url https://mcp.figma.com/mcp
opencode mcp list
```

Это отдельный opt-in, а не предусловие QA. OAuth-токены хранит сам OpenCode вне
репозитория. `CORP_FIGMA_TOKEN` не следует
подставлять в этот OAuth flow: REST token и OAuth credential hosted MCP — разные
контракты. По документации Figma к hosted MCP подключаются только клиенты из
Figma MCP Catalog; поэтому для OpenCode этот канал остаётся экспериментальным
до отдельной задачи и успешного auth/tool receipt.

## Scope первой версии

Для QA/визуальной сверки основной сценарий — `slider_figma_get_node` с
`image=true`: свойства узла и PNG через корпоративный REST token. Для
реализации по макету gate требует официальный `get_design_context` со
screenshot, variables/assets и Code Connect; REST response не выдаётся за
полный design context. Write-to-canvas не считается автоматически разрешённым:
внешняя мутация Figma требует прямой задачи пользователя и отдельного review
фактически доступных tools.

Gate активируется для actionable prompt с точной Figma `/design/` или `/make/`
ссылкой, а также когда такую ссылку возвращает `slider_context_fetch_task`.
Обычное упоминание ссылки не блокирует работу. Диагностическое отключение:

```bash
OPENCODE_FIGMA_GATE=off ./scripts/launch-opencode-qa.sh --session <указанный пользователем ID>
```

При доказанном сбое официального MCP разрешён один typed fallback:

```bash
OPENCODE_FIGMA_FALLBACK=auth-required ./scripts/launch-opencode-qa.sh --session <указанный пользователем ID>
```

Допустимые причины: `tool-unavailable`, `auth-required`, `access-denied`,
`rate-limited`. Fallback не превращает неполный REST/browser context в полный
Figma evidence.

## Оценка открытых решений

- [Figma MCP Server Guide](https://github.com/figma/mcp-server-guide) — основной
  источник: официальный репозиторий verified-организации Figma, hosted MCP и
  поддерживаемые skills.
- [OpenCode plugins](https://opencode.ai/docs/ru/plugins/) и
  [OpenCode MCP](https://opencode.ai/docs/ru/mcp-servers/) — официальный контракт
  project plugins, hooks, remote MCP и OAuth.
- `figma-to-code-mcp`, `figma-context-mcp` и другие community REST/PAT servers
  полезны как headless fallback, но не заменяют официальный hosted MCP: другой
  auth/security surface, неполный parity и дополнительная эксплуатация. У
  `figma-developer-mcp` исторически исправлялась command-injection уязвимость;
  это дополнительный аргумент не добавлять лишний локальный server без нужды.
- Не использовать community OAuth helpers, которые регистрируют OpenCode под
  именем другого клиента. Если штатный `opencode mcp auth figma` не проходит,
  сохранить `auth-required` и дождаться совместимого официального flow.
- Большие `get_design_context` могут быть усечены лимитом OpenCode. Gate не
  принимает output с явным truncation marker: запрос нужно дробить по видимым
  дочерним nodes, а не глобально повышать лимиты всех tools без review.

Отдельного зрелого OpenCode Figma plugin bundle, совмещающего официальный MCP,
skills и enforcement gate, на момент внедрения не найдено. Поэтому проектный
адаптер остаётся малым: он не форкает Figma server и не копирует его API.
