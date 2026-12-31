---
kind: prompt
id: slider-qa-stage-coverage-audit
name: 'Короткий запуск Slider QA: stage-coverage-audit'
description: 'Короткий запуск Slider QA: stage-coverage-audit'
owner_skill: slider-qa-loop
flow_id: stage-coverage-audit
---

# Короткий запуск Slider QA: stage-coverage-audit

```text
/goal Используй $slider-qa-loop.

mode: stage-coverage-audit
scope: все задачи колонки Bitrix24 «Готово к проверке»
deployment_evidence: AUTO

Сначала один раз выполни `QA_RUN_PREPARATION` по central `$slider-qa-loop`;
только затем получай immutable column snapshot.

Через авторизованный браузер зафиксируй полный column_snapshot «Готово к
проверке», включая карточки вне viewport. SliderDiagram исключи как
OUT_OF_SCOPE. Выполняй snapshot последовательно, каждую задачу в fresh context.

До scenario ledger выполни обязательный diagram gate: найди flow в canonical
`slider-qa-docs/docs/models/state-machines/catalog.md`, построй exact source
behavior map, сравни все применимые transition branches и зафиксируй
`source_behavior_map_sha256`.

```yaml
diagram_impact:
  status: CURRENT | CANDIDATE_UPDATED | ACCEPTED_UPDATED | NEEDS_REFRESH | SKIP
  matched_flow_ids: []
  affected_transition_ids: []
  candidate_artifact: null
  acceptance_evidence: null
```

В audit mode расхождение сохраняй только как candidate PUML delta в ignored
`.reports/`; accepted diagram не обновляй до явного human product decision.
Выведи сценарии из transition branches и доведи
`unclassified_transitions=0`. Одна находка не останавливает остальные
применимые переходы. Diagram syntax/self-test не является product evidence.

Для каждой задачи выполни task-level runtime gate и канонический audit из
$slider-qa-loop: deliverable_type → source/MR/unit → requirements/scenarios →
QA evidence → применимый API/UI runtime → triage →
task-neutral automation decision.
Новые гипотезы передай в разрешённый testing: `$qa-bug-hunt` вызывается
Controller только внутри testing для выбранных достижимых гипотез.
Глобальное remote stage/runtime mismatch не заменяет task-level ancestry.

Bug candidate получает только `PROPOSED_FOR_REPRODUCTION`; ignored probe
хранится в `.reports` управляющего процесса slider-web-control-plane и запускается только через
`scripts.runtime_probe_runner` через `scripts/run-slider-qa-task-tests.mjs`. Runtime scenario
обязателен и при probe PASS. Test/runtime mismatch классифицируй
TESTABILITY_GAP/AUTOMATION_DRIFT. Permanent test создавай только после
`automation_approval: IMPLEMENT` действующей задачи, без второго approval.

До probe выполни capability/test-data/accessibility preflight. Одна recovery
на root cause, затем один blocker+manual package для зависимых scenarios.
Finding не останавливает candidate waves: весь ledger должен стать terminal,
`unclassified_scenarios=0`. Blocked ledger не даёт approval; без findings
верни «В определённом test scope дефекты не обнаружены», executed scenarios и
residual risks.

Верни AUDIT_PASS, PASS_WITH_COVERAGE_GAPS, PRODUCT_BUG_FOUND или
BLOCKED_BY_ENV. Для подтверждённого бага подготовь UI/Postman bug report и
manual package. Разделяй PRODUCT_BUG, AUTOMATION_DRIFT, COVERAGE_GAP,
ENVIRONMENT_LIMITATION и INTERMITTENT_OBSERVATION.

slider-autotests требует MUTATION_APPROVAL, merge — MERGE_APPROVAL. Product source и
Bitrix не изменяй. Спрашивай только product decision, blocker или approval.
```
