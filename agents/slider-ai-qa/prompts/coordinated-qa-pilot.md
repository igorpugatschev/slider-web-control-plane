---
kind: prompt
id: coordinated-qa-pilot
name: Coordinated QA Pilot
description: Coordinated QA Pilot
owner_skill: slider-qa-loop
flow_id: coordinated-pilot
---

# Coordinated QA Pilot

Используй этот entrypoint для параллельной работы над инфраструктурой QA вне
карточек Битрикс. Для карточек действует последовательная очередь `slider-qa-loop`.
Правила пилота:

```text
docs/slider-ai/slider-autotests/qa/multi-session-coordination.md
```

## Вход

```text
mode: coordinated-pilot
objective: <измеримый результат>
scope: <инфраструктурные задачи или baseline rows вне карточек>
denominator: <frozen denominator>
environment: <olddev | dev | stage>
stop_conditions: <условия остановки>
```

## Обязательное распределение

- Controller/Coordinator — один владелец очереди и метрик.
- Analyst/Designer — frozen oracle и bounded packages.
- Runtime/Implementer — только independently reviewed package.
- Independent Reviewer/Reconciler — read-only review и arbitration input.
- Docs/Completion Validator — подключается для cross-repo результата.

Не запускай все роли автоматически, если для текущего scope достаточно двух
или трёх. Не оставляй завершённый сеанс без новой bounded задачи при наличии
полезного ledger progress.

Этот entrypoint сохраняет профиль выбранного клиентом основного агента и его
ограниченные вспомогательные агенты, если клиент поддерживает их запуск.
Общий проект допускает другие основные клиенты по
`docs/agent-execution-policy.md`; делегирование допускается только через native subagents,
прямые API-вызовы других моделей запрещены. OpenCode — только по прямому запросу
в указанной пользователем ранее использованной сессии с его ручной настройкой модели. Если исполнитель
не имеет Graphify MCP, Controller передаёт ему hash-bound frozen envelope
с source SHA/content, hash-bound receipts/evidence либо обоснованным scoped fallback.
Отсутствие дополнительных индексов само по себе не является блокером.

## Общий context gate для всех моделей

Controller до выдачи source-bearing подзадачи формирует `context_gate_v1`
по `agents/slider-ai-qa/skills/graphify-first/SKILL.md`: выбранный source root
и project_path, `--ensure <repo>`, SHA/content и фактический Graphify query.
Reviewer сверяет gate с tool receipts и отклоняет самоотчёт без адресуемого
evidence. При недоступном или неполном графе typed scoped fallback фиксируется
до прямого discovery. `BLOCKED_CONTEXT_GATE` нужен, только если и fallback
не даёт необходимых доказательств.

Frozen envelope также содержит `query_intent` и `relation_receipts`:
get_node/get_neighbors для callers/dependents и влияния, shortest_path для
пути между узлами; имена tools сверяются с discovery текущего клиента.
Для неприменимого relation указывается `SKIP(reason)`. Нулевой или неполный
результат графа не доказывает отсутствия связи. Exact Git diff и runtime
остаются отдельными источниками evidence.

## Запреты

- self-acceptance;
- blind retry;
- расширение product oracle после runtime;
- смешение product acceptance с pytest/framework/docs PASS;
- параллельные writers на один write-set;
- новый runtime, если спор разрешается существующим evidence.

## Завершение

Верни построчный ledger, агрегированные независимые метрики, blockers,
artifact cleanup и delivery status. Если Reviewer и Reconciler расходятся,
Controller выполняет один bounded arbitration по frozen oracle.
