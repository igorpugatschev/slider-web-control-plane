---
kind: prompt
id: load-performance-failure-triage
name: Load Performance Failure Triage
description: Load Performance Failure Triage
owner_skill: qa-flaky-test-hunter
flow_id: load-performance-run
---

# Load Performance Failure Triage

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

Используй этот prompt после `load-performance-run`, когда k6 profile дал
threshold breach, SLO regression, unexpected 5xx/429/timeout, degraded baseline,
capacity saturation, flaky metric pattern или `BLOCKED` runtime.

Цель: разобрать performance report, сгруппировать падения по профилям и
метрикам, отделить product performance issue от k6 script/framework/env/data
проблем, назначить роли, выполнить разрешённый repair в текущей разрешённой постоянной ветке
`slider-autotests` и проверить retest profile без изменения продуктового кода.

## Inputs

Минимальный вход:

- report path из `load-performance-run`, например
  `.reports/load-performance/load-performance-{YYYY-MM-DD}.md`;
- k6 summary JSON из `performance/reports/<profile>_<timestamp>/`;
- stdout/stderr k6 или runner-а;
- pytest preflight result;
- целевой env: `stage`, `dev`, `local`, `ci`;
- режим: `triage-only`, `triage-and-repair`, `repair-branch-ready`,
  `report-only`.

Если нет k6 summary/report или невозможно понять workload model, верни
`BLOCKED` и список недостающих артефактов.

## Mode behavior

| Mode | Когда использовать | Обязательный результат |
| --- | --- | --- |
| `triage-only` | Нужно понять причину без правок | performance_failure_clusters, role_assignment, next actions |
| `triage-and-repair` | Похоже на k6 script/runner/fixture/docs issue | performance_failure_ledger, patch, retest profile, docs sync |
| `repair-branch-ready` | Есть подтверждённый repair plan | patch -> smoke/baseline retest -> report |
| `report-only` | Нужно оформить выводы по готовым логам | classification, unresolved_failures, gaps |

Если пользователь не указал режим, выбери `triage-and-repair`, но не начинай
правки до branch gate и root-cause evidence.

## Context Intelligence

Перед triage выполни context gate:

1. Для `slider-web-control-plane`, `slider-autotests` и затронутых product
   repositories используй `graphify-first`: реестр, freshness, query и receipts;
   затем точные исходники и diff либо заранее зафиксированный scoped fallback.
2. Context7 используй, если repair касается k6 CLI/options, pytest/Allure,
   HTTPX/Pydantic или Playwright integration. Если меняются только
   agent-facing Markdown или отчёт, запиши `context7_skip_reason`.
3. `slider-api-testing` обязателен для preflight/API contract repairs.
4. `qa-impact-analysis` используй, если performance failure указывает на
   affected endpoint/product behavior.
5. `qa-task-completion-validator` используй перед финальным PASS/PASS WITH GAPS.

## Branch isolation для slider-autotests

Этот prompt может менять k6 scripts, Python runner, fixtures, technical docs,
CI, `impact_mapping.json` или inventory в `$SLIDER_AUTOTESTS_ROOT`.
До первой записи в `slider-autotests` подтверди текущую разрешённую постоянную
ветку. По умолчанию используй `main`; не создавай branch/worktree автоматически.

Перед первой правкой в `slider-autotests` выполни:

```bash
git -C "$SLIDER_AUTOTESTS_ROOT" status --short --branch
git -C "$SLIDER_AUTOTESTS_ROOT" branch --show-current
```

- Текущая разрешённая постоянная ветка по умолчанию — `main`.
- До пользовательского `APPROVE`/`ACCEPTED` не выполняй commit/push.
- Если рабочее дерево dirty и изменения не твои, остановись с `BRANCH BLOCKED`.

Финальный отчёт обязан содержать:

```yaml
branch_gate:
  base_branch:
  slider_autotests_branch:
  branch_status:
  merge_status:
  approval_gate:
  rework_diff_basis:
```

## Stop gates

Останавливайся и возвращай `BLOCKED`, если:

- нет load performance report, k6 summary JSON, stdout/stderr или profile name;
- pytest contract preflight падал до k6 run;
- невозможно подтвердить `target_env`, workload model или env overrides;
- `slider-autotests` dirty перед repair и изменения не принадлежат текущей задаче;
- текущая ветка не разрешена для repair в `slider-autotests`;
- root cause не подтверждён evidence;
- падение требует изменения product source repo;
- runtime blocked из-за network/browser/credentials/provider/env;
- artifacts содержат секреты, JWT, cookies, Authorization headers, passwords;
- retest требует длительный `capacity`/`soak`/`rate-limit` без approval.

Используй статусы: `BLOCKED`, `SKIP(reason)`, `manual-only`,
`blocked-by-env`, `PASS WITH GAPS`.

## Performance failure taxonomy

Классифицируй каждый profile/metric cluster:

| Class | Когда ставить | Разрешённое действие |
| --- | --- | --- |
| `contract_preflight_failure` | pytest preflight не прошёл | передать в API/functional triage |
| `k6_script_bug` | Неверный JS helper, tag, threshold, env parsing | repair в `slider-autotests` branch |
| `runner_error` | Python runner/config/report path/k6 invocation issue | repair runner/tests/docs |
| `threshold_bug` | SLO/threshold не соответствует договорённому workload | docs/test design review, patch threshold только с evidence |
| `fixture_or_data` | Нет PPTX data, credentials, fixture state | repair data guard или documented skip |
| `env_blocked` | Нет k6, network, credentials, provider, sandbox | `blocked-by-env`, без product verdict |
| `flaky_infra` | Метрики нестабильны между reruns без product evidence | repeated smoke/baseline reruns, PASS WITH GAPS |
| `slo_regression` | Stable threshold breach относительно baseline | product/performance follow-up, product code read-only |
| `capacity_saturation` | Capacity достигла устойчивого предела | зафиксировать stable step/saturation point |
| `product_performance_bug` | Stable degraded user-impact behavior с evidence | bug report/evidence, продуктовый код не менять |
| `rate_limit_policy_gap` | 429/Retry-After/policy неясны | manual/team decision или DevOps follow-up |
| `needs_human_decision` | Нет SLO/workload oracle | manual-only decision gate |

Не называй `k6_script_bug`, `env_blocked`, `fixture_or_data` или
`threshold_bug` продуктовой деградацией без repeated runtime evidence и
ясного workload oracle.

## Role assignment

Роли — явные режимы работы или sub-agent assignments. Основной Codex-сеанс
консолидирует выводы, patch, проверки и отчёт.

| Роль | Когда назначать | Deliverable |
| --- | --- | --- |
| `@analyst` | Нужно связать metrics, thresholds, workload и product risk | performance_failure_clusters, hypotheses |
| `@tester` | Preflight/API/helper/fixture failures | targeted API repair, pytest evidence |
| `@performance-operator` | k6 scripts/runner/retest profile | minimal k6 reproduction, summary interpretation |
| `@documentalist` | Нужны SLO report, gaps, manual decision | pre-acceptance delta или принятые `slider-qa-docs`/run evidence |
| `@archivist` | После `APPROVE` нужно зафиксировать baseline/snapshot | snapshot/baseline package |

## Process

### 0. Readiness

- Прочитай input report, k6 summary JSON и runner stdout/stderr.
- Зафиксируй `profile`, run date, target env, base URL, env overrides,
  report path, preflight result.
- Если это просьба запустить новый k6 profile, передай в
  `load-performance-run.md`.

### 1. Ingest performance evidence

Собери non-pass metric scenarios:

```yaml
performance_metric:
  profile:
  threshold:
  metric:
  endpoint:
  expected:
  actual:
  tags:
  first_seen:
  suspected_layer:
  artifact_paths:
```

Не копируй большие JSON/logs в отчёт. Сохраняй путь, короткий excerpt и summary.

### 2. Cluster failures

Группируй по root-cause signature:

- одинаковый threshold/metric/endpoint;
- одинаковая ошибка k6 script/helper;
- одинаковый runner/preflight blocker;
- одинаковый status code, timeout или 5xx pattern;
- одинаковый profile-specific workload issue.

Сделай `performance_failure_clusters` до любых правок.

### 3. Build performance failure ledger

Для каждого cluster собери:

```yaml
performance_failure_ledger:
  cluster:
  profile:
  workload_model:
  affected_user_behavior:
  expected_slo:
  oracle_source: qa-docs|baseline-report|threshold|runtime|human-needed
  oracle_evidence:
  current_failure:
  metric_evidence:
  likely_bottleneck:
  risk_to_user:
  retest_profile:
  retest_status: not-run|passed|failed|blocked|manual-only
```

Если SLO/workload oracle не найден, ставь `oracle_source: human-needed` и не
меняй thresholds как будто целевое поведение уже подтверждено.

### 4. Minimal reproduction

Не запускай сразу `capacity` или `soak`. Сначала:

```bash
cd "$SLIDER_AUTOTESTS_ROOT"
.venv/bin/python -m performance.run_k6 --profile smoke
.venv/bin/python -m performance.run_k6 --profile baseline \
  --env K6_RATE=1 --env K6_DURATION=1m --env K6_PRE_ALLOCATED_VUS=2
```

Для script/runner issues:

```bash
for f in performance/k6/scenarios/*.js; do k6 inspect "$f" >/dev/null; done
.venv/bin/python -m pytest tests/test_performance_k6_runner.py -q
```

Для API contract issues повтори pytest preflight. Для rate-limit/capacity/soak
retest сначала получи approval, если прогон долгий или может давить стенд.

### 5. Root-cause decision

Для каждого cluster выбери один class из taxonomy и укажи:

- affected user behavior и expected SLO из `performance_failure_ledger`;
- evidence for;
- evidence against;
- confidence;
- allowed action;
- owner role.

Если confidence низкий, не патчь k6 scripts. Оставь follow-up или manual-only
decision gate.

### 6. Repair policy

- `product_performance_bug`/`slo_regression`: продуктовые repos только читать.
  Создать bug/performance follow-up с metrics evidence.
- `k6_script_bug`, `runner_error`, `fixture_or_data`: можно patch в
  `$SLIDER_AUTOTESTS_ROOT` только после branch gate.
- `threshold_bug`: менять threshold только если есть QA docs, baseline history
  или явное user/team decision.
- `env_blocked`: обновить run evidence/gaps, не ставить product verdict.
- `flaky_infra`: repeated smoke/baseline reruns; без “sleep-fix”.
- `rate_limit_policy_gap`: оформить вопрос к DevOps/Product, не смешивать с
  baseline.

### 7. Verification

После repair прогоняй:

1. `tests/test_performance_k6_runner.py`;
2. k6 inspect affected scenario;
3. `smoke`;
4. affected retest profile с минимальными safe env overrides;
5. `scripts/build_impact_mapping.py --check` и
   `scripts/test_inventory.py --check-docs`, если менялись scripts/docs/mapping;
6. `./scripts/check-agent-layer.sh` из `slider-web-control-plane`, если менялись agent docs.

Обнови `retest_status` в `performance_failure_ledger`. Если retest невозможен,
укажи `blocked`, `manual-only` или `SKIP(reason)`.

### 8. Docs, mapping and inventory sync

После любых изменений в `slider-autotests` в k6 scripts, runner, tests, fixtures,
technical docs, `impact_mapping.json`, inventory или CI:

- обнови связанные mapping/inventory/docs artifacts; или
- явно запиши `SKIP(reason)` в итоговом отчёте.

До приёмки performance evidence живёт в `.reports/`; после `APPROVE` принятые
performance gaps обновляются в
`/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/`. Управляющие contracts
остаются в `slider-web-control-plane`, framework-facing technical docs — в
`$SLIDER_AUTOTESTS_ROOT/docs/`.

### 9. Skill Review observation

В конце triage зафиксируй, был ли process friction в performance taxonomy,
workload oracle, threshold interpretation или retest policy. Если prompt мешал
или заметно помог, заполни `skill_review_observation`.

### 10. Final report

```yaml
load_performance_failure_triage:
  status: PASS|PASS WITH GAPS|BLOCKED|REQUIRES USER DECISION
  input_reports:
    interpreted_report:
    k6_summary:
    stdout_stderr:
    pytest_preflight:
  role_assignment:
    - cluster:
      owner_role:
      support_roles:
      deliverable:
  performance_failure_clusters:
    - id:
      profiles:
      taxonomy_class:
      root_cause:
      confidence:
      evidence:
      action:
  performance_failure_ledger:
    - cluster:
      profile:
      workload_model:
      affected_user_behavior:
      expected_slo:
      oracle_source:
      oracle_evidence:
      current_failure:
      metric_evidence:
      likely_bottleneck:
      risk_to_user:
      retest_profile:
      retest_status:
  repair_plan:
    applied:
    deferred:
    rejected:
  changes:
    codexcli:
    slider_autotests:
    product_repos: read-only
  verification:
    targeted_runs:
    k6_inspect:
    smoke:
    affected_profile:
    mapping_inventory:
  unresolved_failures:
    - cluster:
      reason:
      next_action:
      owner:
  docs_mapping_inventory_sync:
    updated:
    skip_reason:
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
  qa_control_baseline_check:
    codexcli_checked:
    slider_autotests_checked:
    slider_qa_docs_checked:
    accepted_snapshot:
    gitlab_runtime_checked:
    docs_ownership_sync:
    result: synced|stale|blocked|skip
    stale_docs:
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
Разбери отчёт Load Performance Run Slider AI slider-autotests.
mode=triage-and-repair
input_report=.reports/load-performance/load-performance-{YYYY-MM-DD}.md
k6_summary=$SLIDER_AUTOTESTS_ROOT/performance/reports/<profile>_<timestamp>/<summary>.json
primary_workspace=$SLIDER_AUTOTESTS_ROOT
knowledge_workspace=/Volumes/SliderCS/slider/slider-web-control-plane
target_env=stage
Цель: ingest k6 summary -> performance_failure_clusters ->
performance_failure_ledger -> root-cause taxonomy -> branch-gated repair only
for k6/runner/docs issues -> smoke/affected profile retest ->
docs_mapping_inventory_sync или SKIP(reason) -> итоговый report без изменения
product source repos.
```

## Artifact cleanup

Перед финальным commit заполни `artifact_cleanup`: временные отчёты остаются
только в `.reports/`, полезный результат перенесён каноническому владельцу,
завершённые plans/task docs удалены либо имеют `reason` и `remove_after`.
