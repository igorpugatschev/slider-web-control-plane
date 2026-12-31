# Skill Reviews

Эта директория хранит только постоянные управляющие файлы Skill Review Loop.

`current-summary.md` — постоянно обновляемая витрина текущих наблюдений,
optimization backlog и статусов. Пользователь может смотреть этот файл в любой
момент и просить правки/доработки по agent layer на его основе.

Review запускается после 3-5 реальных QA/SDET задач или после повторяемого
agent behavior failure. Временный proposal создаётся в ignored
`.reports/skill-review/`, а не в этой директории.

Именование временного proposal:

```text
YYYY-MM-DD-<short-topic>.md
```

После решения proposal удаляется. Принятое изменение хранится в active rule и
tests, открытое/отложенное наблюдение — в `current-summary.md`, история — в git.
Dated review records не являются постоянными артефактами репозитория.
