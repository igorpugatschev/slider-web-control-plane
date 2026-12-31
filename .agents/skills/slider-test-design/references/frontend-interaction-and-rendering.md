# Front-end interaction и rendering

Используй для UI/E2E/visual поведения после общей модели test design. Цель —
доказать пользовательское действие и результат, не подменяя их DOM/API
сигналом.

## Условная карта взаимодействия с fixture

Перед авторингом permanent UI/E2E-теста построй одноразовую
`fixture interaction map`, если fixture импортированная или составная либо
заранее неизвестны иерархия объектов, тип toolbar или geometry. Выполни один
probe без product assertions с бюджетом не более 10 минут и зафиксируй:

- иерархию объектов и фактически выбираемый объект;
- toolbar/control surface для выбранного объекта;
- стабильные пользовательские цели;
- действия, меняющие layout;
- допустимый geometry oracle и его coordinate spaces.

Это не новый QA-этап или acceptance gate и не требование для простого CRUD.
Если публичный seam нельзя найти в пределах бюджета, зафиксируй
`TESTABILITY_GAP` и прекрати цикл догадок. Целевой process-сигнал — не более
одного `TEST_BUG` до первого зелёного permanent node.

## Interaction contract

Каждый UI-case фиксирует:

| Поле | Что доказать |
| --- | --- |
| `initial_state` | состояние страницы, объекта, selection и focus до действия |
| `target_semantics` | точные role/name/state или source-derived semantic contract |
| `reachability_oracle` | target видим, не перекрыт и получает реальный input |
| `resulting_state` | наблюдаемое состояние после действия |

До mutation докажи selection/actionability. Не используй `.first()`, `.nth()`,
force-click, DOM mutation или evaluate-click для обхода неоднозначности.
Недоступное критичное действие — `TESTABILITY_GAP/BLOCKED`, не product verdict.

## Oracle chain

Для каждого применимого звена укажи собственный expected result:

1. `user_visible` — render, текст, style, geometry, selection или feedback;
2. `persistence` — server/durable state после save;
3. `independent_readback` — reload/reopen, второй клиент, API или DB;
4. `supporting` — request, console, CDP, source branch.

Supporting evidence не заменяет первые три звена. Неприменимое звено получает
проверяемую `not_applicable_reason`, а не пустое значение.

## Geometry, overlap и rendering

Сначала назови coordinate spaces: viewport, board/canvas, transformed object и
popover. Для каждого риска зафиксируй:

- bounding box до и после action/reload;
- clipping/overflow policy контейнера;
- overlap с обязательными controls и фактический pointer hit target;
- anchor, transform, scroll, zoom и DPR, если они меняют результат;
- устойчивое visual свойство: computed style, измеримую геометрию или
  локальный pixel predicate с подтверждённым цветовым контрактом.

Screenshot без измеримого predicate и источника expected result не является
oracle. Позитивная центральная позиция не закрывает edge/corner risks.

## Accessibility semantics

Для применимого control/state проверь:

- accessible role и name;
- `selected/pressed/expanded/disabled/level` state;
- keyboard reachability и ожидаемое действие;
- focus placement и restore после popover/modal;
- error/status announcement, если результат асинхронный.

ARIA/state используется как пользовательски наблюдаемый contract, а не только
как удобный locator.

## Environment risk slice

Не строй полный Cartesian product. Выбери минимальный набор по риску:

```text
browser engine × viewport × input mode × zoom/DPR
```

Основной production browser/viewport обязателен. Дополнительный engine,
compact viewport, keyboard/touch или zoom добавляй только когда CSS/layout,
input semantics либо история дефектов создают отдельный риск. Остальное
исключай с residual risk.

## Async, error и recovery

Опиши `immediate_state`, условие convergence без hard sleep и
`durable_or_recovery_state`. Для рискованных transitions добавь:

- stale UI до/после server acknowledgement;
- duplicate/double-click/retry;
- out-of-order response или reload во время pending;
- error feedback, сохранность предыдущего состояния и успешный повтор.

Тест ждёт конкретный observable state, а не прошедшее время.

## Test data lifecycle

До реализации укажи fixture, account capability, ownership и начальные
различия данных. Выбери `shared` со snapshot/restore либо `disposable` с
bounded cleanup. Cleanup подтверждается независимым read-back; общий fixture
не оставляется изменённым после failure.

## Existing coverage

Существующий test покрывает model row только если совпадают:

```text
initial state + user action + resulting state + применимые oracle links
```

Название node, общий helper, HTTP endpoint или зелёный run сами по себе coverage
не создают. Несовпавшие строки остаются в `missing_coverage`.

Для выбранной поверхности можно компактно свернуть эту модель в состояния
happy / nil / empty / error / pending / recovery — только применимые по домену,
с причиной исключения остальных. У каждой строки остаются действие, независимый
oracle и evidence; отметка DONE или ссылка на файл не доказывает выполнения.
Keyword/URL match теста — кандидат traceability, не статус covered. Доля отличий
сжатых байтов PNG — не visual mismatch; без декодированных пикселей и принятого
predicate её нельзя использовать для visual verdict. Статический DOM snapshot
также не доказывает полную accessibility conformance.

## Defect-to-regression

Для подтверждённого дефекта сохрани минимальный контрпример, пропущенную строку
модели, соседние risk-derived cases, task-neutral permanent target и
approval/lifecycle. Один regression доказывает точный симптом; расширение
домена требует отдельного coverage claim.

## Pressure cases

### FE-PRESSURE-27696

Quick menu: проверить regular shape, line, arrow, open/closed curve и
risk-derived center/edge/corner positions. Переход `stroke width 8 → 0`
доказывает видимое исчезновение stroke, save и reload/read-back. Popover не
выходит за board и не перекрывает обязательные controls. Для line/arrow
gradient immediate render не заменяет persistence.

### FE-PRESSURE-24182

До группового style action выделить ровно два текстовых блока и подтвердить
observable selection state. Проверить Shift/keyboard semantics и focus.
Исходные значения блоков различаются; grouped mutation сохраняется после
reload, не перезаписывает независимые поля и завершается exact cleanup.
