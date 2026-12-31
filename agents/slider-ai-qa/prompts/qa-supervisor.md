---
kind: prompt
id: qa-supervisor
name: 'QA Supervisor: compatibility entrypoint'
description: 'QA Supervisor: compatibility entrypoint'
owner_skill: slider-qa-loop
flow_id: testing
---

# QA Supervisor: compatibility entrypoint

Этот prompt сохранён для совместимости старых команд. Любой запуск передаёт
управление Controller; bounded-роли разрешены по сложности и независимости
write-set, а `mode: coordinated-pilot` обязателен для сложного pilot/batch
scope.

Любой запуск через этот файл обязан немедленно перейти к единственному
каноническому entrypoint:

```text
agents/slider-ai-qa/prompts/slider-qa-branch-deploy-testing.md
```

Controller обеспечивает выполнение каждой задачи целиком:

```text
READINESS → TEST DESIGN → PRODUCT RUNTIME → VERDICT + DELTA
```

Для колонки Controller фиксирует состав очереди и ведёт карточки по одной,
с отдельными state и verdict. Независимые тесты текущей карточки могут работать
конкурентно при изоляции данных.

Если вход содержит `mode: coordinated-pilot`, перейти к:

```text
agents/slider-ai-qa/prompts/coordinated-qa-pilot.md
```

Вне карточек несколько сеансов могут выполнять независимые reviewed packages
конкурентно. Передача работы по карточке всегда последовательна.

Независимый `roles/verifier.md` используется для high-risk mutation,
runtime-bound package и финального delivery review. Он не назначает product
verdict.
