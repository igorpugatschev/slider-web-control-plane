# Примеры для Slider AI

## Canvas quick menu

Модель не должна ограничиваться «обычной фигурой в центре».

| Dimension | Classes |
| --- | --- |
| object contract | closed shape, line, arrow, open curve, closed curve |
| position | center, each edge, each corner, near floating panel |
| state | selected, editing, transformed, reloaded |
| visual risk | overflow, clipping, overlap, wrong anchor, stale position |

Используй классы эквивалентности для object contract и boundary analysis для
layout. Pairwise допустим между вторичными измерениями, но каждый доменный
контракт и каждая рискованная граница должны встретиться хотя бы раз.

Oracle: menu bounding box находится в viewport/canvas policy, не перекрывает
обязательные controls, привязан к выбранному объекту после transform/reload.

## Offline и conflict

Базовая state model:

```text
online/synced → offline/clean → offline/dirty → syncing
syncing → synced | retryable-error | conflict | terminal-error
```

Не предполагай гранулярность конфликта. Сначала выясни: presentation, object или
field; revision/ETag/vector/иной механизм; reject/merge/last-write/manual
resolution. До ответа сохраняй `ORACLE_GAP` и задачу `IN_PROGRESS`, хотя
transport и no-data-loss свойства можно тестировать независимо. Этот gap не
становится итоговым product verdict.

Комбинируй:

- state-transition для lifecycle;
- decision table для retryable/terminal/conflict outcomes;
- property `acknowledged operation has one logical effect`;
- persistence oracle через restart и второй клиент.

## Regression из дефекта

1. Зафиксируй минимальный контрпример.
2. Определи класс, границу, transition или interaction, который был пропущен.
3. Добавь regression case на точный симптом.
4. Расширь модель соседними представителями только по подтверждённому риску.
5. Не объявляй весь класс исправленным по одному примеру без coverage claim.
