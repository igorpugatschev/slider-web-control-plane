# Slider Context MCP — переносимый tool-plane контекста

## Назначение

Единый контракт доступа к контексту Slider AI для любого клиента (Codex,
OpenCode, Claude Code). Закрывает разрыв, найденный при анализе: модели
доступны через внешние провайдеры, но Bitrix/Figma/Wiki-инструменты были привязаны к
клиенту. Теперь контекст собирается одним локальным MCP-сервером поверх уже
существующих reader'ов.

Сервер делегирует авторизацию, pagination и нормализацию каноническим скриптам.
Помимо совместимых файловых reader-инструментов он предоставляет операции общего
SQLite-хранилища через локальный сервис. Контракты, запуск и границы переключения
рабочего процесса описаны в [runbook хранилища](slider-context-storage.md).

`slider_bitrix_get_task` вызывает `bitrix-task-read.py` с поддерживаемыми
`--task-id`/`--task-url` и `--output`. Reader сохраняет JSON в этот файл,
а stdout содержит текстовый статус: обёртка читает файл, не разбирает статус
как JSON. Ограничение времени задаётся у subprocess, а не CLI-флагом
`--timeout`, которого у reader нет. Предыдущий файл результата удаляется до
вызова; при ошибке/таймауте старые данные не возвращаются. После обновления
обёртки нужно пересоздать MCP host session, чтобы загрузился новый Python-код.

## Артефакты

| Слой | Путь |
| --- | --- |
| Сервер | `scripts/slider_context_mcp.py` (stdio, без внешних зависимостей) |
| Лончер | `scripts/run-slider-context-mcp.sh` (python из `.venv`) |
| Контракт bundle | `configs/schemas/slider-context-bundle.schema.json` |
| Источник истины настроек | `configs/mcp/slider-context.json` |
| Тесты | `scripts/tests/test_slider_context_mcp.py` |
| Делегирует в | `context_fetch.py`, `bitrix-task-read.py`, `yandex_wiki_read.py`, `figma_read.py` |

## Контракт context bundle

`scripts/context_fetch.py fetch <task-url>` кладёт bundle в
`.reports/context/<task-id>/` с `manifest.json`:

```text
schema_version, task_id, task_url, generated_at,
sources[]: { id, kind, status, channel, sha256, path, retrieved_at, last_successful_check, typed_gap },
coverage: { discovery, attachments, designs }, changed_sources[], gaps[]
```

`kind`: `BITRIX_CARD | BITRIX_CHAT | BITRIX_ATTACHMENT | YANDEX_WIKI_REQUIREMENT |
FIGMA_DESIGN`. Статусы честные: `пусто` отличимо от `не прочитано`
(`EVIDENCED_EMPTY` vs `NOT_READ`). Schema допускает `task_id` как число или
строку цифр (producer пишет строку).

## Инструменты MCP

| Инструмент | Назначение |
| --- | --- |
| `slider_context_fetch_task` | Собрать/обновить bundle задачи, вернуть сводку manifest |
| `slider_context_get_manifest` | Прочитать сохранённый manifest |
| `slider_context_validate_completeness` | Независимые оценки целостности, полноты и свежести; итоговый readiness |
| `slider_bitrix_get_task` | Сводка карточки и чата Bitrix24, метаданные вложений, ссылки и путь полного экспорта |
| `slider_wiki_read_page` | Страница Yandex Wiki через read-only REST reader |
| `slider_figma_get_node` | Свойства узла Figma и, при запросе, PNG-рендер |
| `slider_figma_get_file` | Полный Figma-контекст, дополнительные разделы и явные gaps |

Это семь совместимых reader-инструментов, не весь каталог операций сервера.
Для сохранения в общей БД сборщик и четыре granular reader принимают вместе
`scope_id` и `session_id`; нужен уже запущенный общий сервис. Без пары параметров
сохраняется файловый интерфейс. ACK записи возвращается как `context_receipt`;
успешный exit code без квитанции не доказывает сохранение.

В файловом валидаторе обязательны `BITRIX_CARD` и читаемый `BITRIX_CHAT`, отсутствие
typed gaps и структурных ошибок. Этого недостаточно для готовности: `integrity`
проверяет существование, разрешённый путь и SHA-256 файлов; `completeness` требует
явного coverage discovery/вложений/макетов; `freshness` — успешной проверки источников
не старше 900 секунд. Старое соответствие метаданных возвращается отдельно как
`metadata_verdict`. Только `VALID` + `COMPLETE` + `FRESH` дают итоговый `COMPLETE`
и `ready_for_use: true`. Недостающие доказательства дают `UNKNOWN`, не PASS.
Времена сборки и чтения cache не заменяют `last_successful_check`.
Подробные ограничения и ошибки — в runbook хранилища.

## Подключение клиента (stdio)

Для Codex обе обязательные support-интеграции подключаются из tracked
declarations одной идемпотентной командой с резервной копией текущего конфига:

```bash
./.venv/bin/python scripts/configure_codex_support_mcp.py
```

Команда добавляет `[mcp_servers.context7]` и
`[mcp_servers.slider-context]` в `~/.codex/config.toml`. После изменения
нужно пересоздать MCP host session и подтвердить callable tools реальными
read-only вызовами; наличие секции в TOML само по себе не является smoke.

```json
{
  "mcp": {
    "slider-context": {
      "type": "local",
      "command": ["/Volumes/SliderCS/slider/slider-web-control-plane/scripts/run-slider-context-mcp.sh"],
      "enabled": true
    }
  }
}
```

Креды читаются из проектного `.env` (`gitlab_token`, `yandex_wiki_oauth_token`,
`yandex_wiki_org_id` и др.) процессами reader'ов; значения секретов не попадают в
конфигурацию MCP.

## Границы

- Внешние Bitrix/Wiki/Figma читаются без изменения их состояния. Сервер может
  записывать локальный контекст, события, snapshots и checkpoints; это не разрешает
  product merge/deploy, публикацию принятой QA-базы или следующий этап.
- Файловые bundle и экспорты — ignored `.reports/`; общее хранилище — вне Git
  и `.reports/`, одинаковое для всех рабочих деревьев и сессий этого ПК.
- Сервер не дублирует логику reader'ов. Учётные данные остаются в локальном `.env`,
  а сохраняемые контекст и артефакты требуют проверки на чувствительные данные.
- Проверка: `./.venv/bin/python -m pytest scripts/tests/test_slider_context_mcp.py -q`.
