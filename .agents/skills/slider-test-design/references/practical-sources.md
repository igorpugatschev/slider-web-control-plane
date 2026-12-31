# Практические источники

Источники используются как справочник техник, но не как product oracle Slider
AI.

| Источник | Что брать в работу |
| --- | --- |
| Lee Copeland, *A Practitioner's Guide to Software Test Design* | Выбор техники по типу дефекта; equivalence, boundaries, decision tables, pairwise, state transitions, use cases |
| Cem Kaner et al., [BBST Test Design](https://bbst.courses/test-design/) | Анализ test ideas, oracle problem, coverage и разнообразие техник |
| Kaner, Padmanabhan, Hoffman, *The Domain Testing Workbook* | Пошаговая доменная модель, границы и hidden dimensions |
| NIST, [SP 800-142](https://csrc.nist.gov/pubs/sp/800/142/final) | Combinatorial/t-way testing, constraints и измеримое interaction coverage |
| Mark Utting, Bruno Legeard, *Practical Model-Based Testing* | Модель состояний, переходы, генерация и coverage criteria |
| [GraphWalker documentation](https://graphwalker.github.io/) | Исполняемые graph models и path coverage |
| [Hypothesis documentation](https://hypothesis.readthedocs.io/) | Property-based и stateful testing, генерация и shrinking |
| Paul Ammann, Jeff Offutt, *Introduction to Software Testing* | Формальные coverage criteria для graphs, logic и input space |
| [Metamorphic Testing repository](https://github.com/chen-web/Metamorphic-Testing) | Metamorphic relations при отсутствии простого expected result |
| Brian Okken, *Python Testing with pytest*, 2nd ed. | Fixture lifecycle/scope, независимая parametrization, диагностичные test IDs; точный API проверять по текущей pytest docs |
| Manikandan Sambamurthy, *Test Automation Engineering Handbook* | Automation strategy, цели, candidate value, maintainability, environment и CI feedback; tool-specific детали проверять по current docs |
| Svyatoslav Kulikov, *Software Testing: Base Course*, 3rd ed. | Requirements analysis, expected results, traceability, test artifacts, risk/regression и automation benefits/risks |

Полнотекстовые локальные копии перечисленных пользователем книг при наличии
доступны через каталог `qa-literature-catalog` и `.local-knowledge/qa-literature`.
Используй копии только для
`methodology_gap` или exact provenance; обычный выбор выполняй по компактным
карточкам `qa-methodology-knowledge`.

## Правило применения

Для каждой выбранной техники запиши:

```text
почему эта техника соответствует риску;
какую модель она создаёт;
какой критерий покрытия измеряется;
что техника не покрывает;
какая дополнительная техника или явное исключение закрывает остаток.
```

Не превращай список книг в обязательное чтение перед каждой задачей. Загружай
только reference, соответствующий наблюдаемому риску.
