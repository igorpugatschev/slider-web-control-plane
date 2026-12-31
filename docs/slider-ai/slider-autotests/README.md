# QA-control слой slider-autotests

Перед любой командой, которой нужен физический checkout, получи root
канонического логического framework через:

```bash
SLIDER_AUTOTESTS_ROOT=$(
  /Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh
)
```

Compatibility policy: [compatibility-path.md](compatibility-path.md).

Эта директория хранит управляющие QA/SDET contracts для связки
`slider-web-control-plane -> slider-autotests -> slider-qa-docs`.

Каноническая модель владения:

```text
slider-qa-docs = актуальная командная QA-база знаний
slider-autotests      = фреймворк автотестов + техническая документация запуска
slider-web-control-plane       = правила и управляющий слой агентов: промпты, роли, навыки и MCP
```

`slider-qa-docs` пополняется только после приёмки задачи и должен отражать
snapshot того же `stage` SHA после перевода role из
`deployed-stage-under-test` в `accepted-stage` без повторной индексации.
Локальная рабочая копия: `/Volumes/SliderCS/slider/slider-qa-docs`.

`slider-autotests` передаётся команде как самостоятельный фреймворк автотестов:
тесты, fixtures, конфигурация запуска, CI и техническая документация.
Prompts, release flow, память QA-наблюдений и правила работы Сократа хранятся
здесь только как управляющий слой агентов. Командные требования, чек-листы,
тест-кейсы, трассируемость и gaps принадлежат `slider-qa-docs`.

## Состав

- `qa/` — только действующие agent/control-plane contracts, Skill Review
  summary и явно сохранённые operational fallback runbook-и.
- `qa-control-baseline.md` — контракт согласованного snapshot связки
  `slider-web-control-plane -> slider-autotests -> slider-qa-docs`; финальные отчёты заполняют
  `qa_control_baseline_check`.
- `framework-portability-contract.md` — обязательный clean-clone gate ручной
  установки и запуска `slider-autotests` на другом ПК без AI/control-plane.
- `configs/slider-ai/accepted-editor-snapshots.json` — машиночитаемый список
  принятых snapshot-ов Редактора.
- `qa-harness.yaml` — manifest QA harness: рабочие пути, read/write границы,
  продуктовые source repos, risk domains и каталог отчётов.
- `mcp-allowlist-policy.md` — allowlist MCP, режимы использования, запреты и
  conversion rule для MCP-находок.
- `gitlab-mcp-runbook.md` — практический runbook для read-first/write-gated
  использования корпоративного GitLab MCP.
- `qa-docs-ownership-policy.md` — правила владения, актуальности, миграции,
  копирования, архивации и удаления QA-документации между `slider-qa-docs`,
  `slider-autotests` и `slider-web-control-plane`.
- `skill-review-loop.md` — controlled review loop для улучшения Codex skills,
  prompts и roles на основе evidence из реальных QA задач.
- `qa/skill-reviews/` — template и текущая витрина Skill Review Loop; временные
  proposals создаются только в ignored `.reports/skill-review/`.
- `qa/skill-reviews/current-summary.md` — summary только открытых/отложенных
  наблюдений и backlog оптимизации agent layer.
- `qa/agent-evidence-contract.md` — единый evidence contract для агентских задач.
- `qa/agent-prompt-regression-checklist.md` — checklist проверки prompts/skills/roles.
- `qa/agent-layer-bootstrap.md` — переносимый bootstrap/runbook agent layer.
- `qa/multi-session-coordination.md` — регулярный coordinated-pilot workflow:
  роли нескольких сеансов, dispatch, independent arbitration и stop conditions.
- `qa/codex-skills-official-guidance.md` — правила official Codex Skills
  discovery, metadata и validation для Slider AI QA skills.
- `../../../../scripts/slider_ai_qa_memory.py` — локальная QA memory утилита.
- `../../../../scripts/check-agent-layer.sh` — общий локальный gate agent layer.

## Правило работы

Перед релизом Codex использует этот слой как control plane:

1. Определить затронутые области через Сократа, release notes и `git diff`.
2. Выполнить `agents/slider-ai-qa/prompts/slider-qa-branch-deploy-testing.md`.
3. После `APPROVE` обновить release readiness в
   `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/functional-release-readiness.md`.
4. Сформировать release summary по `qa/release-summary-template.md`.
5. Вносить в `slider-autotests` только изменения тестового фреймворка: pytest, fixtures,
   runtime scripts, технические README/CI.

В `slider-autotests` не возвращать агентские инструкции, локальные memory stores,
операционные release-чек-листы, командную QA-базу знаний и процессные
описания работы Codex.

Любое изменение QA-документации должно заполнить `docs_ownership_sync`:
`slider-qa-docs` updated/copy-needed/blocked/skipped, `slider-autotests`
kept-technical/cleanup-needed/skipped, `slider-web-control-plane` governance-only/updated.

MCP-находка не считается покрытием, пока не конвертирована в pytest/Playwright
тест, documented manual-only сценарий, blocked-by-testability evidence или
rejected/noise запись по `mcp-allowlist-policy.md`.

## Product Risk Map

Product Risk Map — первый исполняемый контур QA harness. Он анализирует diff в
read-only продуктовом repo Slider AI, связывает изменённые файлы с доменами,
endpoint'ами и тестами из `$SLIDER_AUTOTESTS_ROOT/impact_mapping.json`,
а затем сохраняет временные Markdown/JSON отчёты в ignored
`/Volumes/SliderCS/slider/slider-web-control-plane/.reports/qa-harness/`.

Ручной режим без обращения к git diff:

```bash
./.venv/bin/python scripts/qa_risk_map.py \
  --repo slider_web_editor \
  --diff-range manual \
  --changed-file src/auth/session.ts
```

Режим по branch diff:

```bash
./.venv/bin/python scripts/qa_risk_map.py \
  --repo slider_web_editor \
  --diff-range origin/stage...HEAD
```

Отчёт содержит:

- изменённые файлы;
- домен и risk level;
- source kind (`api_candidate`, `ui_component`, `product_test`, `unknown`);
- связанные endpoint'ы из `impact_mapping.json`;
- прямые pytest-команды только для API-ish изменений;
- `Manual/UI Follow-Up` для UI-компонентов и продуктовых тестов;
- Graphify follow-up queries для agent-driven валидации impact;
- coverage gaps, если прямой связи с тестами нет;
- evidence, что продуктовые исходники рассматривались как read-only.

Для UI/component и product-test файлов связанные API-тесты показываются только
как контекст (`related_slider_autotests`). Они не превращаются в прямую pytest-команду,
пока Сократ или ручной анализ не подтвердят API-impact. Это защищает отчёт от
ложного ощущения покрытия для чисто UI-изменений.

Правило runner'а для pytest-команд: отчёт должен генерировать команды вида
`.venv/bin/python -m pytest ...` для окружения
`$SLIDER_AUTOTESTS_ROOT/.venv`. Если репозиторное окружение
отсутствует, выполнение останавливается со статусом `VENV BLOCKED`.
Системные `python`, `python3`, `pip` и `pip3` как fallback запрещены.

Если нужен новый repo key, добавьте его только в `qa-harness.yaml`. Не меняйте
`slider-autotests` ради agent-facing маршрутизации.

## Проверки управляющего слоя

Перед завершением изменений только в prompts, roles, skills или control-plane
`slider-web-control-plane` запускайте короткий smoke:

```bash
./scripts/check-agent-layer.sh
```

Он проверяет:

- `node scripts/check-codex-skills.js`;
- `node scripts/check-agent-prompt-regression.js`;
- `git diff --check` в `slider-web-control-plane`;
- 17 точечных pytest smoke-checks.

После согласованных изменений в нескольких QA-control репозиториях запускайте:

```bash
./scripts/check-agent-layer.sh --cross-repo
```

Cross-repo режим дополнительно включает:

- `scripts/check-slider-autotests.sh` для `$SLIDER_AUTOTESTS_ROOT`.

Ни smoke, ни cross-repo consistency gate не являются тестированием Slider AI.
Product verdict требует отдельных task-relevant API/UI pytest-прогонов из
`slider-autotests` против `https://staging.example.internal`.

`scripts/check-slider-autotests.sh` проверяет:

- согласованность framework-facing inventory/mapping;
- `git diff --check` в `slider-autotests`;
- актуальность `impact_mapping.json` через
  `.venv/bin/python scripts/build_impact_mapping.py --check`;
- актуальность repository-local inventory/doc-блоков через
  `.venv/bin/python scripts/test_inventory.py --check-docs`;
- targeted tests `framework_tests/test_build_impact_mapping.py` и
  `framework_tests/test_test_inventory.py`;
- полный `.venv/bin/python -m pytest framework_tests/ tests/ --collect-only -q`.

После любых изменений в `slider-autotests/tests`, fixtures, runtime scripts,
technical docs, CI или generated mapping агент обязан обновить
  `impact_mapping.json`, `docs/analysis/test_inventory.md/json` и затронутые
  командные docs для `slider-qa-docs`
либо явно записать `SKIP(reason)` в отчёте задачи.

## Bug Reproducer

Bug Reproducer превращает Markdown-описание дефекта в pytest regression scaffold
для `$SLIDER_AUTOTESTS_ROOT`. По умолчанию команда работает в
dry-run режиме: создаёт Markdown/JSON preview в `.reports/qa-harness/`, но не пишет тест в
`slider-autotests`.

Формат bug-файла:

```markdown
# BUG-123: Rename presentation returns 500

Endpoint: POST /api/v1/presentation/rename
Expected: HTTP 200 and changed title
Actual: HTTP 500
```

Preview:

```bash
./.venv/bin/python scripts/qa_bug_repro.py \
  --bug-file /path/to/BUG-123.md \
  --domain editor \
  --ticket BUG-123
```

Запись pytest scaffold в `slider-autotests/tests/` требует явного флага:

```bash
./.venv/bin/python scripts/qa_bug_repro.py \
  --bug-file /path/to/BUG-123.md \
  --domain editor \
  --ticket BUG-123 \
  --write
```

Сгенерированный тест намеренно содержит `pytest.fail(...)`. Это не зелёная
заглушка, а failing scaffold: перед commit его нужно заменить минимальным API
вызовом и assertions, затем запустить указанную в отчёте команду. Используется
только `./.venv/bin/python`; при отсутствии окружения действует `VENV BLOCKED`.

## Flaky Triage

Flaky Triage оборачивает историю pytest JUnit-output и классифицирует падения:
`product_bug`, `test_bug`, `env`, `data`, `flaky_infra`. Он не имеет права
называть проблему product bug без evidence из сообщения ошибки.

```bash
./.venv/bin/python scripts/qa_flaky_triage.py \
  --history-dir "$SLIDER_AUTOTESTS_ROOT/.history-junit"
```

Отчёт сохраняется в `.reports/qa-harness/` как `*-flaky-triage.md/json`. Если
классификация указывает на `test_bug`, следующий шаг — предложить узкий patch в
`slider-autotests`, а не менять продуктовые source repo.

## Coverage Watchdog

Coverage Watchdog сверяет `impact_mapping.json`, существование тестовых файлов,
OpenAPI/Postman-style docs и текущую карту risk domains:

```bash
./.venv/bin/python scripts/qa_coverage_watchdog.py \
  --docs /path/to/openapi.yaml /path/to/postman.json
```

Он ищет:

- P0/P1 domains без тестов или без endpoint mapping;
- endpoint'ы, которые ссылаются только на несуществующие тестовые файлы;
- тесты без endpoint mapping;
- endpoint'ы из документации, которых нет в `impact_mapping.json`.

По умолчанию команда только пишет отчёт в `.reports/qa-harness/`. Чтобы добавить
actionable section во временный
`.reports/qa-harness/AUTOMATION_BACKLOG.candidates.md`, нужен явный флаг:

```bash
./.venv/bin/python scripts/qa_coverage_watchdog.py --update-backlog
```

После acceptance полезные candidates вручную переносятся в
`slider-qa-docs/docs/gaps/automation-backlog.md`; `slider-web-control-plane` не становится
владельцем продуктового backlog.
