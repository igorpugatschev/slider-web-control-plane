# Правила ведения документации

## Золотое правило
Документация в `docs/` — живой артефакт. Всегда отражает реальное состояние.

## Модель владения

```text
slider-qa-docs = актуальная командная QA-база знаний
slider-autotests      = фреймворк автотестов + техническая документация запуска
slider-web-control-plane       = правила и управляющий слой агентов: промпты, роли, навыки и MCP
```

`slider-qa-docs` обновляется только после `APPROVE`/`ACCEPTED` и отражает
последнее QA-принятое состояние `stage`. Текущий snapshot до
verdict имеет role `deployed-stage-under-test` и не является основанием
публикации. После acceptance тот же SHA получает role `accepted-stage` без
повторной индексации.
Подробные правила: `docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md`.
Любое изменение QA-документации требует `docs_ownership_sync` или
`SKIP(reason)`.

## Цветовое кодирование (PUML-диаграммы)

| Stereotype | Цвет | Значение |
|-----------|------|---------|
| `<<P0>>` | `#A9D18E` (зелёный) | Критический: auth, dashboard, health |
| `<<P1>>` | `#FFD966` (жёлтый) | Высокий: CRUD, sharing, export, PPTX, security |
| `<<P2>>` | `#F4B183` (оранжевый) | Средний: extended, boundary, notifications |
| `<<P3>>` | `#E6B8B7` (розовый) | Низкий: templates, analytics, payments |
| `<<NONE>>` | `#D9D9D9` (серый) | Нет покрытия |

## Синхронизация QA-документации

1. `slider-qa-docs` — primary target для принятой командной QA-базы знаний.
2. `docs/test-basis/` — требования и принятые продуктовые контракты.
3. `docs/test-cases/` и `docs/checklists/` — сценарии и рабочие проверки.
4. `docs/traceability/` и `docs/gaps/` — покрытие, manual gaps и backlog.
5. `slider-web-control-plane` — только prompts, skills, runbook-и и governance.
6. diagrams_coverage_analysis.md — после QA-документации.
7. `slider-autotests/docs/` — только technical run/framework docs.

## Валидация PUML
- Нет дубликатов псевдонимов (`as X` ≠ `package "X"`)
- component, НЕ rectangle
- `skinparam` сразу после `@startuml`
- Все `note` привязаны к существующим элементам

## Префиксы коммитов
- `docs:` — общая документация
- `docs(puml):` — PUML-диаграммы
- `docs(coverage):` — отчёты покрытия
- `docs(qa):` — QA-чеклисты
- `docs(bug):` — баг-репорты
