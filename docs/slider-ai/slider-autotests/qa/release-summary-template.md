# Pre-release targeted-feature QA summary

## Контекст релиза

| Поле | Значение |
|------|----------|
| Релиз / ветка | |
| Окружение | `https://staging.example.internal` |
| Дата проверки | |
| Telegram deploy | success / missing / blocked |
| Product SHA map | `<project>: prod_sha -> stage_sha_after_index` |
| Release scopes | `<project>: prod_sha..stage_sha_after_index` |
| Основание проверки | полный tree diff / Сократ impact / MR-task attribution / P0-P1 gate |
| Проверяющий | slider-web-control-plane |

## Impacted sections

| № | Раздел | Почему выбран | Release status |
|---|--------|---------------|----------------|
| | | | |

## Runtime gates

| Команда | Результат | Комментарий |
|---------|-----------|-------------|
| | | |

## Accepted known gaps

| Раздел | Gap | Причина принятия | Owner / next step |
|--------|-----|------------------|-------------------|
| | | | |

## Blockers

| Раздел | Блокер | Evidence | Требуемое действие |
|--------|--------|----------|--------------------|
| | | | |

## Итоговое решение

- `APPROVE` — все impacted sections имеют `PASS` или принятый `PASS WITH GAPS`.
- `APPROVE WITH RISKS` — есть accepted known gaps, но нет `FAIL`.
- `REJECT` — есть `FAIL`, непринятый `PRODUCT DECISION` или blocker без owner.

Итог:

```text
TODO
```
