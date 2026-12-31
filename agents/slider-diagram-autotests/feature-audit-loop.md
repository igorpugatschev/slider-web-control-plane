# Feature audit loop автотестов SliderDiagram

## Назначение

Feature audit loop связывает функциональность SliderDiagram, user stories,
автотесты, дефекты и ретесты. Он управляет допустимыми изменениями
`chartsAutotests`, но не разрешает правки product source.

## Режимы запуска

### Ручной

Пользователь явно задаёт feature/scope и просит полный либо частичный audit.

### Событийный

Loop ограниченно запускается при качественном сигнале:

- failed test;
- подтверждённая flaky-классификация;
- drift между accepted contract и текущим тестом;
- WebView2/Office bridge mismatch;
- UX или logical mismatch;
- неизвестный expected result, требующий product decision.

## Артефакты запуска

Каждый run получает ignored каталог:

```text
.reports/slider-diagram/<run-id>/
├── tracker.json
└── terminal-report.md
```

Tracker path всегда передаётся явно. Процесс не создаёт tracked tracker,
task report или пустой reports-каталог.

## Цикл

1. Зафиксировать mode, scope и применимые зоны.
2. Выполнить `pre-task`; malformed profile и недоступная required zone
   блокируют run.
3. Собрать requirement/source/test evidence без чтения секретов.
4. Классифицировать feature, scenario, failure либо coverage gap.
5. Записать initial state и next action в ignored tracker.
6. Внести изменения только в `chartsAutotests` либо `codexCli` в пределах
   разрешённого scope.
7. Не менять `sliderChartsMsOffice` и `sliderChartsCore`.
8. Запустить релевантные проверки.
9. Завершить каждую затронутую запись terminal status.
10. Сформировать короткий terminal report и выполнить cleanup.

## Terminal statuses

- `passed` — проверяемое поведение и evidence подтверждены.
- `blocked` — указан root blocker и следующий безопасный шаг.
- `documented-defect` — зафиксированы expected, actual, evidence и affected
  source; product source не изменяется.

Одна находка не останавливает независимые применимые сценарии. Непроверенное
наблюдение не повышается до дефекта без воспроизводимого evidence.

## Stop conditions

Loop останавливается, если:

- project scope неоднозначен;
- required zone не mapped или недоступна;
- profile malformed;
- staged/status содержит forbidden secret path;
- требуется product source mutation;
- ожидаемый результат не доказан и нужен product decision;
- для продолжения нужно расширить утверждённые write boundaries.
