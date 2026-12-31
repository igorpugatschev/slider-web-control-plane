# Контракт исполняемого runtime-сценария

## Связь с design candidate

Каждый pytest node содержит task-neutral имя и связывается в manifest с:

- `case_id`;
- model rows и risks;
- `candidate_revision` и `candidate_hash`;
- test data и lifecycle;
- источником expected result;
- environment и полным deployed SHA.

Изменение пользовательского пути, test data или oracle требует новой revision
Design candidate и повторного запуска затронутого node.

## Минимальная структура сценария

```python
def test_runtime_characterization_<behavior>(authed_page):
    # Arrange: воспроизводимые данные и исходное состояние.
    # Act: только достижимое действие пользователя через Playwright.
    # Assert: user-visible result и асинхронная сходимость.
    # Read-back: save + reload/reopen для durable state.
    # Evidence: очищенные Console/Network/CDP наблюдения.
    # Cleanup: восстановление или удаление данных с отдельной проверкой.
```

Конкретные fixtures выбирать только из текущего `slider-autotests`; не
придумывать отсутствующие fixtures и не встраивать credentials в probe.

## Evidence channels

```yaml
oracle_evidence:
  user_visible: required
  persistence: required-for-durable-state
  independent_readback: required-for-durable-state
  console: supporting
  network: supporting
  dom_or_accessibility: supporting
  cdp: supporting
  source: explanatory
```

Network evidence фиксирует безопасные method/path/status/timing и применимые
структурные признаки payload/response. Headers, bodies и WebSocket frames
сохраняются только после redaction.

## Запрещённые доказательства

- HTTP 200 без пользовательского результата;
- screenshot без state/oracle link;
- CDP listener без выполненного пользовательского действия;
- DOM mutation или handler invocation;
- source/unit/current implementation как нормативный expected result;
- успешный probe как product `PASS`;
- падение probe/framework как product bug.

## Переход результата

`REGRESSION_CANDIDATE` передаётся на техническую адаптацию в
`slider-autotests`, но не копируется автоматически. `BUG_REPRODUCER` остаётся
исполняемым воспроизводителем до подтверждения и исправления, после чего тот же
user path становится regression candidate. `CHARACTERIZATION_ONLY` сохраняет
actual behavior, но блокирует expected assertions до решения oracle.
