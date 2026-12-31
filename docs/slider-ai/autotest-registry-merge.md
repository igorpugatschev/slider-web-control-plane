# Независимые добавления в реестр автотестов

Параллельные task-ветки добавляют правила в конец `config/test_layers.yaml`.
Обычный Git merge считает соседние добавления конфликтом, хотя selectors разные.
При доставке автотестов это разрешается проверяемым скриптом, без ручного удаления
маркеров и без изменения продуктовых веток.

После разрешённого `git merge --no-ff --no-commit <task-branch>` в копии
`slider-autotests`, если Git сообщил конфликт lifecycle-реестра, из control-plane:

```sh
.venv/bin/python scripts/resolve-autotest-registry-conflict.py --repo /absolute/slider-autotests
.venv/bin/python scripts/resolve-autotest-registry-conflict.py --repo /absolute/slider-autotests --apply
```

Первая команда — dry-run. Вторая разрешает и добавляет в Git index только
`config/test_layers.yaml`. Скрипт читает base/ours/theirs из index Git, сохраняет
старые правила и объединяет новые по `selector`. Одинаковые новые правила
не дублируются. Комментарии и оформление стороны ours сохраняются.

Автоматически допустимы только добавления. Разные значения одного selector,
правка/удаление/перестановка старого правила, изменение версии, невалидный YAML
или уже завершённое ручное разрешение дают STOP без записи. В этом случае нужен
адресный review; `union`, `ours` или `theirs` для всего файла запрещены.

Затем пересоздать все три файла карты командой репозитория автотестов:

```sh
node /absolute/slider-autotests/scripts/codemap-generate.mjs --root /absolute/slider-autotests
node /absolute/slider-autotests/scripts/codemap-generate.mjs --root /absolute/slider-autotests --check
```

Добавить три файла карты в index, проверить отсутствие остальных unmerged-файлов
через `git diff --name-only --diff-filter=U`, выполнить штатные gates и завершить
merge/commit/push с remote readback. Generated-файлы не объединять по строкам.
Скрипт не запускает deploy, тестирование продукта, commit или push и не заменяет
приёмку/разрешение доставки. Он не меняет schema и потребителей реестра.

Контрактные проверки управляющего скрипта:

```sh
.venv/bin/python -m pytest scripts/tests/test_resolve_autotest_registry_conflict.py -q
```
