---
kind: prompt
id: slider-qa-verified-audit
name: 'Короткий запуск Slider QA: verified-audit'
description: 'Короткий запуск Slider QA: verified-audit'
owner_skill: slider-qa-loop
flow_id: verified-audit
---

# Короткий запуск Slider QA: verified-audit

```text
/goal Используй $slider-qa-loop.

mode: verified-audit
scope: все задачи колонки Bitrix24 «Проверено» текущего спринта
dev_deployment_evidence: AUTO

Сначала один раз выполни `QA_RUN_PREPARATION` по central `$slider-qa-loop`;
только затем получай immutable column snapshot.

Через авторизованный браузер зафиксируй полный column_snapshot «Проверено»
текущего спринта. SliderDiagram исключи как OUT_OF_SCOPE. Выполняй snapshot
последовательно, каждую задачу в fresh context.

Самостоятельно проверь доступность нужного dev runtime surface. Для Редактора
до runtime подтверди frontend/backend SHA и соответствие развёрнутому candidate;
недоказанная identity блокирует зависимые проверки. Bundle marker — лишь один
из возможных источников evidence, его отсутствие само по себе не blocker.
Сопоставь ранее принятые требования с test cases, traceability и task-neutral
автотестами. Выполни существующий применимый regression на dev.example.internal.

До regression ledger выполни обязательный diagram gate: найди accepted flow в
canonical `slider-qa-docs/docs/models/state-machines/catalog.md`, построй exact
source behavior map, сравни все применимые transition branches и проверь
freshness принятой диаграммы. Зафиксируй `source_behavior_map_sha256`.

```yaml
diagram_impact:
  status: CURRENT | CANDIDATE_UPDATED | ACCEPTED_UPDATED | NEEDS_REFRESH | SKIP
  matched_flow_ids: []
  affected_transition_ids: []
  candidate_artifact: null
  acceptance_evidence: null
```

Расхождение классифицируй `NEEDS_REFRESH` и верни в testing-flow; возможную
delta сохраняй только как candidate в ignored `.reports/`.
Accepted diagram обновляется только после явного human product decision.
Regression scenarios выводи из принятых transition branches и доведи
`unclassified_transitions=0`. Одна находка не останавливает остальные
применимые переходы. Diagram syntax/self-test не является product evidence.

На dev не проектируй новые feature-сценарии. Непокрытое требование пометь
COVERAGE_GAP и верни в testing-flow. Существующую автоматизацию исправляй только
после MUTATION_APPROVAL.

Верни матрицу покрытия и итог READY, DONE_WITH_CONCERNS или BLOCKED.
Внешние записи, merge и push — только после соответствующего approval.
```
