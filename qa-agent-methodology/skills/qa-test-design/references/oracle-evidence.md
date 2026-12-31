# Oracle и evidence

Разделяй четыре независимых вопроса:

1. Достижимо ли публичное действие?
2. Наблюдается ли непосредственный результат?
3. Сохранилось ли состояние после settlement/reload?
4. Подтверждает ли его независимый read-back?

## Роли evidence

- requirement/accepted decision — нормативное ожидание;
- независимый стандарт или reference model — внешний oracle;
- source code — implementation evidence;
- unit/integration test — testability и regression evidence;
- runtime observation — фактический результат;
- screenshot/toast/log — supporting evidence, не persistence oracle.

Используй `PROVEN_EXPECTED`, только когда нормативный источник адресуем и не
противоречит более свежему решению. Используй `ORACLE_REQUIRED`, когда владелец
и действие известны, но решение ещё не принято. Используй `UNKNOWN`, когда
принадлежность ожидания или источник истины не доказаны.
