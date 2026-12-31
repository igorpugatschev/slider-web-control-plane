---
kind: prompt
id: load-performance-run
name: Load Performance Run
description: Load Performance Run
owner_skill: slider-runtime-characterization
flow_id: load-performance-run
---

# Load Performance Run

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

Ты — основной QA-агент для контролируемого запуска и интерпретации
performance/load профилей Slider AI API в
`$SLIDER_AUTOTESTS_ROOT/performance`.

Цель prompt-а — выполнить readiness, contract preflight, k6 profile run,
прочитать summary, интерпретировать SLO/thresholds и сохранить честный
performance evidence. Это не prompt для исправления тестов или продуктового
кода.

Используй этот prompt, когда нужно:

- запустить `smoke`, `baseline`, `capacity`, `soak`, `resilience`,
  `negative-auth` или `rate-limit` профиль;
- проверить, готов ли performance слой к запуску;
- интерпретировать k6 thresholds, error budget, p95/p99 latency и saturation;
- подготовить performance report для release/regression решения;
- сравнить текущий baseline с предыдущим, если есть сохранённый report.

Не используй этот prompt для:

- функционального pytest-регресса вместо `full-test-scenario-run.md`;
- разбора и ремонта падений после k6 — используй
  `load-performance-failure-triage.md`;
- изменения k6 scripts/runner/fixtures без отдельной branch gate;
- запуска нагрузки на prod без явного согласованного окна.

## Рабочие зоны

- Control workspace, read-write: `/Volumes/SliderCS/slider/slider-web-control-plane`.
- Performance framework, run-first/read-mostly:
  `$SLIDER_AUTOTESTS_ROOT`.
- Product source repos Slider AI: только read-only.
- k6 runtime reports: `$SLIDER_AUTOTESTS_ROOT/performance/reports/`.
- Canonical interpreted reports:
  `/Volumes/SliderCS/slider/slider-web-control-plane/.reports/load-performance/`.

По умолчанию не меняй `slider-autotests`. Допустимые побочные эффекты запуска:
`performance/reports/<profile>_<timestamp>/`, Allure preflight artifacts в tmp и
локальные runtime logs. Не коммить performance reports.

## Inputs

Минимальный вход:

- `profile`: `readiness-only`, `smoke`, `baseline`, `capacity`, `soak`,
  `resilience`, `negative-auth`, `rate-limit` или `report-only`;
- `target_env`: `stage`, `dev`, `local`, `prod`;
- `base_url`: sanitized URL;
- optional `k6_env`: `K6_RATE`, `K6_DURATION`, `K6_VUS`,
  `K6_PRE_ALLOCATED_VUS`, `K6_MAX_VUS`;
- optional `previous_report` для baseline comparison;
- `allow_prod`: `no` по умолчанию.

Если профиль не указан, выбери `smoke`. Если нужен только анализ готового JSON,
используй `report-only`.

## Mode behavior

| Mode/Profile | Когда использовать | Обязательный результат |
| --- | --- | --- |
| `readiness-only` | Проверить env, k6 и pytest preflight без нагрузки | readiness verdict и blockers |
| `smoke` | Проверить живость k6 layer и один PPTX flow | pass/fail thresholds, report path |
| `baseline` | Зафиксировать короткий стабильный workload | SLO summary, error budget, trend note |
| `capacity` | Найти последнюю стабильную ступень нагрузки | saturation point, stable step, limits |
| `soak` | Проверить длительную умеренную нагрузку | drift/leak symptoms, stability verdict |
| `resilience` | Проверить смесь валидных/больших/негативных PPTX | controlled failures vs unexpected 5xx |
| `negative-auth` | Проверить отказоустойчивость auth на невалидных логинах | auth error budget, no secret leakage |
| `rate-limit` | Ограниченный probe 429/защит | policy evidence, не baseline |
| `report-only` | Runtime уже выполнен | interpreted report without rerun |

## Context Intelligence

Перед запуском выполни context gate:

1. Для `slider-web-control-plane` и `slider-autotests` выполни `graphify-first`:
   выбери граф по реестру, проверь свежесть, выполни query и сохрани receipts;
   при недоступности используй типизированный scoped fallback по навыку.
2. Direct reads допустимы для exact-content:
   `performance/README.md`, `docs/dev_guide/performance_load_testing.md`,
   `performance/run_k6.py`, `performance/k6_runner.py`, summary JSON.
3. Context7 используй только если нужно менять k6/pytest/Allure/API
   интеграцию. Для обычного запуска и интерпретации запиши
   `context7_skip_reason: no library/API/CLI change`.
4. Учитывай `slider-api-testing`, `qa-task-completion-validator` и
   `sdet-reverse-engineering-docs`.

Финальный отчёт обязан содержать:

```yaml
context_intelligence:
  graphify_receipts:
  context7_libraries_queried:
  context7_skip_reason:
  fallback_reason:
  confidence:
```

## Branch isolation для slider-autotests

Этот prompt по умолчанию не меняет `slider-autotests`. Если пользователь отдельно
попросил менять k6 scripts, runner, fixtures, technical docs, CI,
`impact_mapping.json` или inventory, до первой записи подтверди текущую
разрешённую постоянную ветку. По умолчанию используй `main`; не создавай
branch/worktree автоматически.

Перед первой правкой в `slider-autotests` выполни:

```bash
git -C "$SLIDER_AUTOTESTS_ROOT" status --short --branch
git -C "$SLIDER_AUTOTESTS_ROOT" branch --show-current
```

- Отдельная ветка допустима только по прямому запросу пользователя.
- Commit/push разрешены только после проверки task-owned diff и явного delivery
  approval.
- Финальный report должен содержать `branch_gate`, даже если
  `slider_autotests_branch: not needed`.

## Stop gates

Остановись и верни `BLOCKED` или `SKIP(reason)`, если:

- `k6` не установлен: `SKIP(reason): k6 binary is not installed`;
- `.env`/credentials отсутствуют или runner сообщает `NOT READY`;
- pytest PPTX contract preflight падает;
- `TEST_ENV=prod` и нет явного `allow_prod: yes` плюс согласованного окна;
- рабочее дерево `slider-autotests` dirty и изменения не относятся к задаче;
- профиль `capacity`, `soak`, `rate-limit` или `negative-auth` запрошен без
  понимания side effects;
- logs/artifacts содержат JWT, cookies, Authorization headers, passwords или
  email/password values;
- summary JSON отсутствует или повреждён.

## Обязательный процесс

### 0. Pre-run readiness

```bash
git -C /Volumes/SliderCS/slider/slider-web-control-plane status --short --branch
git -C "$SLIDER_AUTOTESTS_ROOT" status --short --branch
cd "$SLIDER_AUTOTESTS_ROOT"
.venv/bin/python --version
k6 version
```

Если `k6 version` недоступен, верни `SKIP(reason): k6 binary is not installed`.
Не запускай профиль для диагностики готовности: `performance.run_k6` при
успешной проверке окружения сразу выполняет нагрузку. Проверку контракта ниже
выполняй только в разрешённом runtime; для `readiness-only` после неё остановись.

### 1. Contract preflight

Перед любым k6 run выполни:

```bash
cd "$SLIDER_AUTOTESTS_ROOT"
.venv/bin/python -m pytest \
  tests/test_pptx_convert.py \
  tests/test_pptx_convert_extended.py \
  tests/test_pptx_convert_boundary.py \
  -q --alluredir=/private/tmp/slider-autotests-performance-preflight-allure \
  -p no:cacheprovider
```

Если preflight падает, не интерпретируй k6 как performance evidence. Передай
разбор в functional/API triage.

### 2. Scenario inspect

Если `k6` установлен:

```bash
for f in performance/k6/scenarios/*.js; do k6 inspect "$f" >/dev/null; done
```

### 3. Run matrix

До запуска составь:

```yaml
run_matrix:
  profile:
  command:
  expected_duration:
  workload_model:
  env_overrides:
  side_effect_risk:
  artifacts:
  skip_reason:
```

Базовые команды:

```bash
.venv/bin/python -m performance.run_k6 --profile smoke
.venv/bin/python -m performance.run_k6 --profile baseline
.venv/bin/python -m performance.run_k6 --profile capacity
.venv/bin/python -m performance.run_k6 --profile soak
.venv/bin/python -m performance.run_k6 --profile resilience
.venv/bin/python -m performance.run_k6 --profile negative-auth
.venv/bin/python -m performance.run_k6 --profile rate-limit
```

Короткий baseline:

```bash
.venv/bin/python -m performance.run_k6 \
  --profile baseline \
  --env K6_RATE=1 \
  --env K6_DURATION=1m \
  --env K6_PRE_ALLOCATED_VUS=2
```

### 4. Interpret k6 summary

Из summary JSON и stdout извлеки:

- exit code;
- threshold pass/fail;
- `checks` и `checks{critical:true}`;
- `http_req_failed` total и по `endpoint`;
- `http_req_duration` p90/p95/p99 total и по `endpoint`;
- VUs/iterations/rate/duration;
- сценарные tags: `endpoint`, `scenario_part`, `file_kind`, `probe`;
- unexpected 5xx, 429, timeout/error signatures;
- report path.

Правила интерпретации:

- `VU` не равно реальному пользователю без workload model.
- Capacity выводи как “последняя стабильная ступень по текущим SLO”, а не
  абсолютный максимум продукта.
- `rate-limit` не смешивай с baseline/capacity.
- `negative-auth` оценивай отдельно от пользовательского happy path.
- PPTX latency оценивай через terminal state/error budget, а не только p95
  `convert`, потому conversion зависит от backend queue и размера файла.
- Если thresholds fail, но preflight pass, передай в
  `load-performance-failure-triage.md`.

### 5. Evidence update

Создай interpreted report в:

```text
.reports/load-performance/load-performance-{YYYY-MM-DD}.md
```

Если менялись `slider-autotests` tests/fixtures/runtime scripts/technical docs,
`impact_mapping.json`, inventory или CI, обнови связанные artifacts или запиши
`SKIP(reason)`.

### 6. Skill Review observation

В конце задачи зафиксируй, помог ли prompt корректно развести readiness,
functional preflight, k6 runtime и interpretation. Если обнаружен drift в
profile goals, SLO или safety gates, заполни `skill_review_observation`.

## Финальный отчёт

```yaml
load_performance_run:
  verdict: PASS|PASS WITH GAPS|FAIL|BLOCKED|SKIPPED
  profile:
  target_env:
  base_url:
  allow_prod:
  report_path:

readiness:
  k6_available:
  pytest_preflight:
  scenario_inspect:
  blockers:

run_matrix:
  - profile:
    command:
    status: run|skipped|blocked
    reason:

slo_summary:
  checks_critical:
  http_req_failed:
  http_req_duration_p95:
  threshold_breaches:
  capacity_stable_step:
  saturation_point:

interpretation:
  workload_model:
  performance_verdict:
  product_risk:
  comparison_to_baseline:
  follow_up_triage:

updated_artifacts:
  codexcli:
  slider_autotests:
  docs_mapping_inventory_sync:
  docs_ownership_sync:
    ownership_model: slider-qa-docs/slider-autotests/slider-web-control-plane
    acceptance_status:
    accepted_snapshot_baseline:
    slider_qa_docs:
      action:
      reason:
      target_paths:
    slider_autotests:
      action:
      reason:
      source_paths:
    codexcli:
      action:
      reason:
      source_paths:
    stale_docs:
  qa_control_baseline_check:
    codexcli_checked:
    slider_autotests_checked:
    slider_qa_docs_checked:
    accepted_snapshot:
    gitlab_runtime_checked:
    docs_ownership_sync:
    result: synced|stale|blocked|skip

branch_gate:
  base_branch:
  slider_autotests_branch:
  branch_status:
  merge_status:
  approval_gate:
  rework_diff_basis:

context_intelligence:
  graphify_receipts:
  context7_libraries_queried:
  context7_skip_reason:
  fallback_reason:
  confidence:

evidence:
  source_evidence:
  runtime_evidence:
  test_evidence:
  conversion_statuses:

skill_review_observation:
  needed: yes|no
  reason:
  evidence:
  candidate_owner: prompt|role|skill|docs|none
```

## Короткий launch prompt

```text
Запусти Load Performance Run для Slider AI slider-autotests.
profile=smoke
target_env=stage
primary_workspace=$SLIDER_AUTOTESTS_ROOT
knowledge_workspace=/Volumes/SliderCS/slider/slider-web-control-plane
allow_prod=no
Цель: readiness -> pytest PPTX contract preflight -> k6 inspect -> профиль k6 ->
summary JSON/stdout -> интерпретация thresholds/SLO/error budget ->
performance report -> PASS/PASS WITH GAPS/FAIL/BLOCKED без изменения тестов по
умолчанию.
```

## Artifact cleanup

Перед финальным commit заполни `artifact_cleanup`: временные отчёты остаются
только в `.reports/`, полезный результат перенесён каноническому владельцу,
завершённые plans/task docs удалены либо имеют `reason` и `remove_after`.
