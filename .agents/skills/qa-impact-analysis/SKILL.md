---
name: qa-impact-analysis
description: "QA impact analysis Slider AI: анализ diff/MR/PR, risk domains, affected endpoints/tests и priority-sorted test recommendations. Используй этот навык, когда анализируешь diff/MR/PR и нужны risk domains, affected endpoints/tests и приоритеты проверок."
---

# QA Impact Analysis

## Overview

Анализ влияния PR на тестовое покрытие Slider AI использует `graphify-first`:
source-bound граф и реальные query receipts, затем точные исходники и тесты.
Exact scope задаёт Git/GitLab evidence. Режимы:
1. **Agent-driven** — агент с Graphify MCP для анализа зависимостей.
2. **CI-driven** — Python-скрипт для анализа MR.
3. **Product Risk Map** — read-only harness и `impact_mapping.json`.

При анализе diff редактора в карточке Slider AI с включённым пилотом после
Graphify вызови `qa-knowledge` → `rag_affected` с проверенными `base`, `head`
и своим `session_id`, если для этой пары ещё нет актуальной выдачи. Сверь
`versions` и `gaps`. Кандидаты не сокращают обязательный регресс. При
`RAG: OFF` анализируй diff без RAG; при сбое запиши ограничение и продолжи
по исходникам.

## Когда использовать

- Каждый новый Merge Request в Slider AI
- Перед запуском регресса — чтобы выбрать subset тестов
- При QA/MR risk review — чтобы видеть потенциальные риски для тестирования
- После изменения backend routes/schemes — передать impact в `full-release-sdet`
  для обновления docs/test cases/autotests

## Рабочий процесс

## Release scope, deployed source и attribution

Для регулярной QA-задачи и release readiness не смешивай exact release scope,
deployed source и историю изменений:

```text
release scope: prod_sha..stage_sha_after_index
deployed source: local stage @ indexed_source_sha
attribution: GitLab MR/commits/tasks
```

- `prod_sha..stage_sha_after_index` показывает полную разницу стабильного
  product contract и текущего release candidate независимо от количества MR.
- Локальный `stage @ indexed_source_sha` показывает source tree текущего
  olddev candidate после подтверждённого deploy и Graphify freshness check.
- MR, commits и Bitrix tasks объясняют intent, attribution и группировку, но не
  ограничивают primary release scope.
- Для release range и change inventory обязательны Git/GitLab evidence:
  repository path, branch, SHA, source команды или GitLab commit/deploy record,
  changed files и
  время получения evidence. `merge-base` или history объясняют drift, но не
  заменяют tree diff.
- Graphify не вычисляет exact diff. Используй его для intelligence
  текущего `deployed-stage-under-test`, blast radius и зависимостей, но exact
  ranges и changed files получай через Git/GitLab evidence.

Если SHA, deployment mapping или Git/GitLab evidence отсутствуют, не
подменяй их семантическим поиском: зафиксируй `BLOCKED BY ENV` или missing
evidence до выбора targeted subset.

### Agent-driven (ручной режим)

```
1. Определи mode: `single-section` или полный `pre-release-delta`.
2. Зафиксируй deployment evidence, pre/post-index `stage` SHA, локальную
   синхронизацию и `prod_sha..stage_sha_after_index`.
3. Загрузи context-engineering → AGENTS.md → graphify-first; выполни
   `--ensure <repo>` и сохрани SHA/content/receipts до source query.
4. Выполни Graphify query; по найденным ID используй get_node/get_neighbors
   для зависимостей и влияния, shortest_path для пути между узлами.
5. До test recommendations собери атомарные требования из задачи, комментариев,
   связанных MR/commits и принятых QA docs. Заголовок задачи не считается
   достаточным requirements evidence.
6. Для каждого требования свяжи user behavior с алгоритмом/data flow,
   source modules/symbols, observable runtime oracle и positive/negative/
   boundary/state/persistence/compatibility scenarios. Если связь не доказана,
   не рекомендуй готовый pytest subset как достаточный acceptance scope.
7. Получи changed files через
   `git diff --name-only prod_sha..stage_sha_after_index` и сохрани exact Git
   evidence; MR/tasks приложи отдельным change inventory.
8. Для изменённых модулей установи callers/dependents, влияние и тесты
   по графу и точным исходникам; непроверенные связи обозначь unknown.
9. При недоступном/неполном графе зафиксируй typed scoped fallback до
   discovery. Exact branch-specific diff читай через Git/GitLab независимо.
10. Соотнеси impact с P0-P4 risk-матрицей из `slider-qa-docs`:
   - Auth/user → P0
   - Editor/dashboard → P1
   - PPTX/template → P2
   - Admin/internal → P3
   - Health → NONE
11. Сформируй отчёт по шаблону:

## 🔍 QA Impact Report

### 🔴 Высокий риск (P0-P1)
| Файл | Риск | Эндпоинты | Тесты |
|------|------|-----------|-------|

### 🟡 Средний риск (P2)
...

### 🟢 Низкий риск (P3+)
...

### 🧪 Рекомендации по тестам
- /test_recommendations/auth/login — HIGH → test_auth.py
- /api/v1/editor/presentation — MEDIUM → test_editor.py
- /api/v1/health — LOW → test_health.py

### Commands
Run targeted P0 checks, then include findings in `full-release-sdet` regression evidence.
```

### CI-driven (автоматический режим)

В GitLab CI запускается автоматически при каждом MR:

```bash
bash scripts/pr_impact_analyzer.sh
```

Скрипт:
1. Берёт `git diff origin/$TARGET_BRANCH...HEAD`
2. Маппит changed files через impact_mapping.json (build_impact_mapping.py)
3. Генерирует markdown-отчёт
4. Постит как комментарий в MR через CI_JOB_TOKEN

### Product Risk Map (slider-web-control-plane harness)

Используйте для ежедневного QA/SDET triage по изменениям в продуктовых source
repos Slider AI. Конфигурация хранится в
`docs/slider-ai/slider-autotests/qa-harness.yaml`; продуктовые repo остаются read-only,
а временные отчёты сохраняются в ignored `.reports/qa-harness/`.

Ручной режим для одного или нескольких файлов:

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/qa_risk_map.py \
  --repo slider_web_editor \
  --diff-range manual \
  --changed-file src/auth/session.ts \
  --changed-file src/dashboard/list.ts
```

Git diff режим:

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/qa_risk_map.py \
  --repo slider_web_editor \
  --diff-range origin/stage...HEAD
```

Выход:

- `YYYY-MM-DD-risk-map-<repo>.md`
- `YYYY-MM-DD-risk-map-<repo>.json`

Runner rule: pytest-команды для `$SLIDER_AUTOTESTS_ROOT` должны
использовать только `.venv/bin/python -m pytest ...`. Отсутствие `.venv`
означает `VENV BLOCKED`; системный fallback запрещён.

Honesty rule: для `ui_component` и `product_test` изменений Product Risk Map не
должен выдавать related API tests как прямые pytest-команды. Они остаются
контекстом в `Manual/UI Follow-Up`, пока Graphify и точные исходники не
подтвердят API-impact. Отчёт должен включать адресные Graphify follow-up queries для
проверки связи изменения с API/UI поведением.

Отчёт не является release gate сам по себе. Он задаёт targeted test subset,
coverage gaps и evidence для последующего targeted-feature-qa или release/SDET
цикла.

### Bug Reproducer (slider-web-control-plane harness)

Используйте, когда из bug report нужно получить pytest regression scaffold в
`$SLIDER_AUTOTESTS_ROOT`. Команда по умолчанию dry-run: пишет
preview-отчёт в `.reports/qa-harness/`, но не создаёт тестовый
файл. Запись в `slider-autotests/tests/` только через явный `--write`.

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/qa_bug_repro.py \
  --bug-file /path/to/BUG-123.md \
  --domain editor \
  --ticket BUG-123
```

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/qa_bug_repro.py \
  --bug-file /path/to/BUG-123.md \
  --domain editor \
  --ticket BUG-123 \
  --write
```

Generated scaffold must fail with `pytest.fail(...)` until the minimal API call
and assertions are added. Do not commit the scaffold as finished coverage.

## Инструменты

| Инструмент | Когда использовать |
|-----------|------------------|
| Graphify `get_neighbors` | Callers/dependents, область влияния и связанные тесты |
| Graphify `get_node` / `shortest_path` | Точный узел и путь между узлами |
| `scripts/qa_risk_map.py` | Product Risk Map по read-only source repo |
| `scripts/qa_bug_repro.py` | Bug report → failing pytest reproducer scaffold |
| `scripts/pr_impact_report.py` | CI-режим (без LLM) |
| `scripts/build_impact_mapping.py` | Построить impact_mapping.json |

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «PR маленький — impact analysis не нужен» | Маленькие PR ломают большие вещи (одна строчка в shared utils). |
| «Граф медленный — пропущу анализ влияния» | Выполни scoped Graphify query; exact diff/read проверяют результат. При недоступном графе заранее зафиксируй typed fallback. |
| «Я знаю что тестировать» | Карта влияния находит неочевидные связи, которые ты пропустил. |
| «CI сам всё проверит» | CI проверяет то, что написано. Анализ влияния показывает что пропущено. |

## Red Flags

- PR меняет shared utils/clients — impact на весь проект
- PR меняет auth-логику — P0 по умолчанию
- PR добавляет новые endpoint без тестов — coverage gap
- PR удаляет endpoint — нужно архивировать или обновить тесты через
  `full-release-sdet` docs -> test cases -> autotests flow
- В PR изменены и source и test файлы — тесты могли подстроиться под баг
- Test recommendations выведены из уже существующих pytest node ids, а не из
  независимо построенной карты требований и алгоритмов

## Verification

- [ ] Graphify freshness и query receipts проверены по graphify-first
- [ ] Git tree diff получен как `prod_sha..stage_sha_after_index`
- [ ] MR/commits/tasks записаны как attribution, а не primary scope
- [ ] Доказано `stage_sha_before_index == local_stage_sha ==
      indexed_source_sha == stage_sha_after_index`
- [ ] Deployment identity и olddev runtime evidence зафиксированы
- [ ] Graphify не использован как замена exact Git diff
- [ ] Callers/dependents, влияние и тесты ключевых модулей проверены по графу и исходникам
- [ ] File/git fallback использован только при missing/unavailable/stale/branch-specific причине
- [ ] Риск классифицирован (P0-P4)
- [ ] Рекомендации по тестам включены
- [ ] Отчёт сохранён или опубликован в MR
- [ ] Product Risk Map использовал `qa-harness.yaml`, если анализировался source repo
- [ ] Product Risk Map follow-up queries не выданы за evidence без фактического Graphify-run
- [ ] После `APPROVE` принятые traceability/gaps обновлены в `slider-qa-docs`
