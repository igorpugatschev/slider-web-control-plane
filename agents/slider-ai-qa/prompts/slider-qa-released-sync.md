---
kind: prompt
id: slider-qa-released-sync
name: 'Короткий запуск Slider QA: released-sync'
description: 'Короткий запуск Slider QA: released-sync'
owner_skill: slider-qa-loop
flow_id: released-sync
---

# Короткий запуск Slider QA: released-sync

```text
/goal Используй $slider-qa-loop.

mode: released-sync
scope: все задачи колонки Bitrix24 «Выпущено» после последней синхронизации
production_deployment_evidence: AUTO

Сначала один раз выполни `QA_RUN_PREPARATION` по central `$slider-qa-loop`;
только затем получай immutable column snapshot.

Через авторизованный браузер зафиксируй полный column_snapshot «Выпущено».
SliderDiagram исключи как OUT_OF_SCOPE. Выполняй snapshot последовательно,
каждую задачу в fresh context.

Самостоятельно докажи current prod SHA и границу последней успешной
синхронизации либо верни RELEASE IDENTITY BLOCKED.
Product QA на slider-ai.ru не выполняй. Подтверди статус «Выпущено», previous
acceptance evidence и соответствие принятого stage SHA текущему prod SHA.

До release conversion ledger выполни обязательный diagram gate: найди accepted
flow в canonical `slider-qa-docs/docs/models/state-machines/catalog.md`,
построй exact source behavior map разрешённого release scope, зафиксируй
`source_behavior_map_sha256`, сопоставь source baseline с release SHA и проверь
freshness всех применимых transition branches.

```yaml
diagram_impact:
  status: CURRENT | CANDIDATE_UPDATED | ACCEPTED_UPDATED | NEEDS_REFRESH | SKIP
  matched_flow_ids: []
  affected_transition_ids: []
  candidate_artifact: null
  acceptance_evidence: null
```

Release conversion dispositions выведи из transition branches и доведи
`unclassified_transitions=0`. Одна находка не останавливает остальные
применимые переходы. `ACCEPTED_UPDATED` допустим только при доказанном release
conversion и связанном явном human product decision; иначе используй
`CURRENT|NEEDS_REFRESH|SKIP`, ничего не публикуй.
Diagram syntax/self-test не является product evidence.

Только при доказанном release conversion синхронизируй slider-qa-docs и
подготовь lifecycle conversion stage_delta → prod_regression либо known_issues.
При отсутствии acceptance/release evidence ничего не публикуй.

Верни SYNCED, SYNCED_WITH_GAPS или BLOCKED.
Commit/push выполняй по repository ownership и approval gates.
```
