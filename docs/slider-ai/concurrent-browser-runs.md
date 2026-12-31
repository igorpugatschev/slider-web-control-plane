# Параллельные проверки в Chrome и Яндексе

Реализован ограниченный режим двух независимых pytest-процессов в
`slider-autotests`: `scripts/run_browser_matrix.py`. Инструкция по изоляции,
схема плана, допуск сценариев и учёт фаз находятся в техническом runbook
`slider-autotests/docs/concurrent-browser-runs.md`.

Task-specific запуск сохраняет существующие проверки владения задачей,
worktree, свежести исходников и подтверждённого deployment:

```sh
node scripts/run-slider-qa-task-tests.mjs --task ID --owner codex \
  --worktree PATH --evidence EVIDENCE.json --browser-plan PLAN.json
```

`--browser-plan` — альтернатива команде после `--`; вместе они запрещены.
План задаёт точные UI node ID и два профиля: `chrome`, `yandex`. Каждый профиль
содержит `executable` и `account_prefix`, ссылающийся на локальные переменные
`<PREFIX>_EMAIL`/`<PREFIX>_PASSWORD`. Значения секретов в плане запрещены.
Результаты сохраняются в `.reports/browser-matrix/run-<uuid>` task-worktree.
Хеш evidence привязывает сводку к проверенному контексту запуска.

Для Docker launcher передаёт URL из sandbox receipt, для olddev требуется
уже подтверждённый соответствующий deploy. Разрешения на сборку и merge не
расширяются. Браузеры работают headless; последовательность зависимых шагов
сохраняется. Полный набор пока не допускается автоматически: сценарии должны
иметь проверенный `concurrent_safe`-контракт, независимые аккаунты и данные.
Занятый аккаунт, SKIP/XFAIL, неполная collection, неверный браузер, авария или
ошибка setup/teardown не считаются PASS.

Самопроверка управляющего launcher:

```sh
node --test scripts/tests/test-run-slider-qa-task-tests.mjs
```
