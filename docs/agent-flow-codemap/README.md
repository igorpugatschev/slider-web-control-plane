# Карта навыков и QA-флоу

Эта карта дополняет архитектурную `docs/codemap/` и показывает семантические
связи настроек, Markdown-навыков, источников контекста, prompts, состояний и
исполняемых gates. Scope охватывает инициализацию модельно-нейтрального клиента,
`context-review → testing → acceptance → delivery` и ретроспективу процесса.

Источником основной структуры является `configs/agent-flow-codemap.json`, а
полный inventory entrypoint-промтов и специализированных режимов хранится в
`configs/prompt-flow-registry.json`. Schema v2 разделяет dependency edges и
доказанные переходы flow. Стадии имеют тип
`sequence`, `gate`, `one_of` или `optional`; поэтому API/UI-ветвление и
условный browser evidence не отображаются как безусловная линейная цепочка.
Каждая связь и каждый переход обязаны иметь точные `path` и уникальный
`locator`; генератор не реконструирует отношения по сходству текста.

Независимый минимальный состав control-plane задан константами
`REQUIRED_CORE_*` в генераторе, а не редактируемым manifest. Навыки сверяются
с `configs/skills-manifest.json`, их routing — с
`configs/codex-skill-router.directions.json`, канонические и discovery-копии —
побайтно.

Обновление:

```bash
node scripts/generate-agent-flow-codemap.mjs
```

Проверка без изменения файлов:

```bash
node scripts/check-agent-flow-codemap.mjs
```

Результаты:

- `agent-flow-codemap.json` — узлы, связи, флоу, dependencies и gaps;
- `agent-flow-codemap.html` — автономный интерактивный граф: выбор узла
  показывает входящие/исходящие связи, flows и test evidence;
- `agent-flow-codemap.lock` — fingerprints всех evidence-файлов.

Карта публикует отдельно базовые process flows и `prompt_flows`. Каждый
tracked-файл `agents/slider-ai-qa/prompts/*.md` обязан присутствовать в
реестре со статусом, owner skill, mode, state/approval contract и переходом к
следующему prompt. Активный prompt с client lock-in, неизвестным state contract
или отсутствующим flow блокирует общий gate.

- `agent-docgraph.json` — автоматически извлечённые Markdown-ссылки, code paths,
  registry transitions и упоминания навыков только из tracked-файлов;
- `agent-docgraph.html` — читаемая таблица фактических документных связей;
- `agent-docgraph.lock` — digest всех просканированных Markdown-файлов.

Документный граф обновляется и проверяется отдельно:

```bash
node scripts/generate-agent-docgraph.mjs
node scripts/generate-agent-docgraph.mjs --check
```

Курируемые связи и переходы проверяются по JSON-картам; фактические
Markdown-ссылки — по документному графу. `codebase_graph_query` для Markdown
не используется: его AST-граф предназначен для импортов исходного кода.

`MISSING_EVIDENCE_*`, broken edge/flow, отсутствие обязательного узла или
flow, непокрытый обязательный skill, orphan node, drift зеркал навыка и
critical node без теста блокируют общий `scripts/check-agent-layer.sh`.
JSON и HTML также показывают полный inventory навыков из manifest: какие из
них представлены узлами основной карты, какие остаются специализированными и
какими router directions они активируются.

Mutation-тесты доказывают отрицательное поведение gate: удаление обязательного
узла, разрыв перехода, неоднозначный locator и отсутствие route должны давать
типизированный gap.
