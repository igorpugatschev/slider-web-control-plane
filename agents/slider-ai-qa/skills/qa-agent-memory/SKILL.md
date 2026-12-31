---
name: qa-agent-memory
description: "QA process memory Slider AI: читать и сохранять только task-neutral reusable process lessons без product oracle и task provenance. Используй этот навык, когда сохраняешь или читаешь task-neutral process lessons и не хочешь смешивать их с product oracle. Вызывается только явно: `$qa-agent-memory`."
---

# QA Process Memory

`qa-agent-memory` — историческое имя skill. По смыслу это QA process memory:
короткие task-neutral записи о правилах, gates, process failures и решениях.

## Overview

Lightweight memory layer for Slider AI QA process. It complements Graphify:

- Graphify: source-bound graph, symbols, relations и exact source pointers.
- QA process memory: task-neutral process knowledge, gates, decisions и
  reusable operational observations.

The local store lives in
`docs/slider-ai/slider-autotests/qa/memory/entries.jsonl` and is queried through
`scripts/slider_ai_qa_memory.py`. It uses no Docker and no external database.

## Когда использовать

- Начало QA-сессии или `full-release-sdet`.
- Codex-сеанс повторяет уже решённый процесс.
- Нужно вспомнить process failure, flaky-triage rule, project decision или SOP.
- Graphify недоступен, но нужен process context.
- После APPROVE/REJECT нужно сохранить reusable learning.
- После Skill Review Loop сохранить sanitized reusable learning, если accepted
  change меняет устойчивое правило поведения агента.

## Рабочий процесс

1. Перед задачей найти релевантную память:

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python \
  scripts/slider_ai_qa_memory.py context "{task_or_keywords}"
```

2. Использовать найденное как hints, а не как единственный источник истины.
3. Для кода всё ещё использовать graphify-first и точечный read.
4. После важной задачи подготовить task-neutral proposal в
   `.reports/skill-review/` и провести Skill Review. Прямой free-form `add` и
   программный `write_entries()` в permanent memory намеренно заблокированы.

После human review запись переносится как обычное проверяемое изменение Git с
тестом, а временный proposal удаляется через `artifact_cleanup`.

Кандидат обязан пройти `knowledge_review` из
`agents/slider-ai-qa/references/knowledge-promotion-contract.md`: permanent
memory принимает только `process_rule` с human approval и regression evidence.
`methodology_gap`, `environment_local` и `product_specific` направляются своим
владельцам и не дублируются в QA process memory.

Если `/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python` отсутствует, использовать
`VENV BLOCKED`; системный Python и pip запрещены.

### Детекторы сбоев

Подтверждённый сбой процесса после Skill Review можно оформить в той же memory
entry полями `detector` и `coverage`:

- `detector` описывает наблюдаемый сигнал, `coverage` — положительный и
  отрицательный входы с закреплёнными хешами;
- перед использованием записи выполните `slider_ai_qa_memory.py detect`, после
  исправления — `recheck`;
- `FIXED_CANDIDATE` не закрывает запись: нужен human review и reviewed Git change;
- детектор проверяет процессный сигнал, а не product oracle.

## Memory Types

| Type | Meaning |
|------|---------|
| `atom` | атомарный факт |
| `scenario` | повторяемый сценарий QA-процесса, не product test scenario |
| `workflow` | процесс или gate |
| `decision` | решение и обоснование |
| `known_issue` | проблема самого QA-процесса или tooling, не product defect |
| `persona` | устойчивое правило пользователя или проекта |

## Safety

- Не сохранять JWT, cookies, passwords, raw Authorization, персональные email.
- Не сохранять raw browser traces, screenshots с данными, полные логи.
- Не сохранять task ID даже как source: task provenance живёт в run manifest,
  `.reports` и structured provenance командной QA-документации.
- Не сохранять product expected result, runtime/manual verdict, test data,
  product defect или описание поведения функции.
- `add` и public `write_entries()` работают fail-closed и не пишут permanent
  store; отдельного программного writer-а для permanent memory нет.
- `load_entries()`, `search` и `context` проверяют каждую существующую entry и
  fail-closed останавливают чтение всего store при task ID, product behavior,
  runtime/manual verdict или task test data. Загрязнённую запись нужно удалить
  или очистить отдельным reviewed Git change; молча пропускать её запрещено.
- Redaction helper используется только внутри reviewed tooling/tests и не
  заменяет human review или read-time policy validation.
- Memory entry не заменяет проверку командой или source-of-truth документом.

## Verification Checklist

- [ ] Перед задачей выполнен memory context/search или указан `SKIP` с причиной.
- [ ] `context`/`search` завершился без ошибки загрязнения permanent store.
- [ ] Для code impact использован Graphify/точечное чтение, а не только memory.
- [ ] Новая memory entry прошла Skill Review и добавлена проверяемым Git change.
- [ ] Запись task-neutral, process-only и содержит источник process contract.
