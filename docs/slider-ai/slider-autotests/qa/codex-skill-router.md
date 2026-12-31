# Codex Skill Router

## Назначение

`codex-skill-router` — локальный Codex hook для `slider-web-control-plane`. Он подсказывает
релевантные repo skills по трём сигналам: bounded project scan, user prompt и
результаты tool calls.

Router не заменяет:

- `AGENTS.md`;
- Graphify-first policy;
- Context7 для актуальной документации библиотек/API/CLI;
- ручной выбор агента и проверку фактов.

## Где находится

- Hook config: `.codex/hooks.json`
- Router script: `scripts/codex-skill-router.js`
- Routing rules: `configs/codex-skill-router.directions.json`
- Tests: `scripts/tests/test_codex_skill_router.py`

## Как работает

Codex вызывает router на событиях:

- `UserPromptSubmit` — до обработки пользовательского prompt;
- `PostToolUse` — после tool call независимо от имени инструмента
  (`matcher: .*`), включая `exec`, `js` и MCP tools.

Hook не доказывает успех вложенной команды. Отдельный выключенный по умолчанию
канал [SQLite-телеметрии](../../../agent-telemetry.md) наблюдает технические
события, не добавляя собственного контекста и не меняя подсказки роутера.

OpenCode использует тот же CLI через `.opencode/plugins/skill-router.js`:
V2 `session.prompt` соответствует `UserPromptSubmit`, успешный
`tool.execute.after` — `PostToolUse`. Подсказки накапливаются до следующего
`session.context` только своей сессии; результат инструмента не изменяется.
Плагин не загружает skills автоматически и не доказывает их полезность.

На `UserPromptSubmit` router также делает bounded project scan: смотрит root
files/directories, один уровень вложенности и небольшие manifest-файлы
(`package.json`, `pyproject.toml`, `requirements*.txt`, `pytest.ini`).
Generic files вроде `README.md` и `AGENTS.md` сами по себе не являются
достаточным сигналом, чтобы не превращать подсказки в шум.

Если есть уверенное совпадение, router возвращает
`hookSpecificOutput.additionalContext` со списком skills и короткой причиной.
Если совпадений нет, router молчит.

Одинаковый набор рекомендаций выдаётся один раз на сессию, рабочий каталог и
тип события, в том числе после промежуточного другого набора (A → B → A).
`--force` отключает дедупликацию для диагностики. Изменённый набор может
повторять отдельные skills: это не учёт фактической загрузки навыков.

## Trust flow

После изменения `.codex/hooks.json` или команды hook откройте в Codex CLI:

```text
/hooks
```

Проверьте source, command, timeout и matcher. Trust включайте только после
проверки diff.

## Отключение

На одну сессию:

```bash
CODEX_SKILL_ROUTER=off codex
```

Для полного отключения удалите или закомментируйте hook entry в
`.codex/hooks.json`, затем снова проверьте `/hooks`.

## QA-профиль

Роутер по умолчанию использует профиль `qa`: `default_profile: "qa"` в
`configs/codex-skill-router.directions.json` ограничивает число подсказок до
трёх. Общий лимит `maxSuggestions: 8` сохраняется и возвращается явным
opt-out:

```bash
CODEX_SKILL_ROUTER_PROFILE=default codex
```

Переменная `CODEX_SKILL_ROUTER_PROFILE` имеет приоритет над конфигом; `qa`
задаёт тот же лимит явно. Профиль задаётся числом подсказок и списком
`priority_skills`: `slider-qa-loop` при сигнале полного цикла имеет приоритет
перед `slider-ui-testing`, а в UI-only сценарии `slider-ui-testing` сохраняется
при обрезке. Список `always`, дедупликация и локальные сигналы
остаются прежними; профиль не запускает навыки и не меняет разрешения. Проверка
профиля есть в `--self-test` и в контрактном тесте
`test_qa_profile_is_default_with_explicit_optout`.

## Проверка

```bash
./.venv/bin/python -m pytest scripts/tests/test_codex_skill_router.py -q
node scripts/codex-skill-router.js --self-test
node --test scripts/tests/test-opencode-v2-plugins.mjs
./scripts/check-agent-layer.sh
git diff --check
```

## Troubleshooting

- Router ничего не подсказывает: проверьте `CODEX_SKILL_ROUTER`, trust через
  `/hooks`, текущий `cwd` и наличие matched terms в
  `configs/codex-skill-router.directions.json`.
- Router слишком шумит: сузьте `match`/`paths` для конкретного direction и
  добавьте тест на silence для ложного сигнала.
- Skill не найден: проверьте копию в `.agents/skills/<skill>` и запустите
  `node scripts/check-codex-skills.js`.
- Hook не запускается в проекте: убедитесь, что project `.codex/` layer trusted.
- OpenCode: `OPENCODE_SKILL_ROUTER=off` отключает адаптер; общий
  `CODEX_SKILL_ROUTER=off` отключает канонический роутер в обоих клиентах.
- `CONFIG_UNAVAILABLE`, `ROUTER_FAILED`, `ROUTER_INVALID_OUTPUT` означают
  неисправность канала, а не отсутствие совпадений. Диагностика не выводит
  prompt, содержимое tool results или stderr дочернего процесса.
- Автотесты проверяют CLI и зарегистрированные V2 hooks на синтетических
  событиях. Live-паритет требует отдельного наблюдения в Codex с trusted
  hooks и OpenCode; экономия токенов ими не доказана.
