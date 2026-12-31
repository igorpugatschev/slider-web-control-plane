# Модели тест-дизайна

| Сигнал | Основная модель | Минимальный критерий |
| --- | --- | --- |
| Диапазоны и лимиты | Equivalence + boundary value | below/on/above |
| Несколько условий | Decision table | каждая значимая rule |
| Много параметров | Pairwise/t-way | каждая требуемая tuple |
| Lifecycle/retry/recovery | State transition/model based | каждый значимый transition |
| Устойчивый инвариант | Property/metamorphic | relation + counterexample |
| Пользовательская цепочка | Scenario/use-case | outcome + side effects |
| Подтверждённый дефект | Defect-based regression | counterexample + соседи |

Объединяй случаи только при общем setup, если это не скрывает разные причины
отказа. Для негативного case изменяй одну причинную переменную, когда цель —
локализовать нарушение конкретного правила.
