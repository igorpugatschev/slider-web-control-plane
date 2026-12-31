# Контракт слоёв пирамиды Slider AI

## Разделение понятий

- `test_scenario` — бизнес-путь или риск, который может требовать доказательств
  на нескольких слоях.
- `test_case` — одна исполняемая проверка с ровно одним `primary_layer`, одной
  различимой причиной отказа и oracle этого слоя.
- `execution` — способ исполнения `automated|manual`, а не слой пирамиды.
- `quality_dimensions` — дополнительные измерения `visual`, `accessibility`,
  `performance`, `security`, `data`; они не заменяют `primary_layer`.

Не создавай один «универсальный» кейс с assertions разных слоёв. Связывай
дочерние кейсы через общий `scenario_id` и traceability.

## Слои

| `primary_layer` | Что доказывает | Допустимый oracle | Не доказывает |
| --- | --- | --- | --- |
| `unit` | Детерминированное правило, преобразование или state transition небольшого законченного фрагмента поведения | return value, exception, observable in-memory state | wiring, HTTP, браузер, persistence |
| `component` | Компонент, store, hook или связка UI-модулей в контролируемой среде | render/state/event contract компонента | deployed backend и полный пользовательский путь |
| `api` | HTTP/message contract, authorization, business response и применимый persistence effect | status/schema/body, side effect, independent read-back | достижимость и представление через UI |
| `ui` | Действие пользователя и результат в одной UI-поверхности | reachability, visible state, focus/keyboard, применимый network evidence | полный межсистемный бизнес-путь без downstream read-back |
| `e2e` | Критичный путь через реальные UI, service boundary, persistence/hydration и применимые внешние системы | user-visible result плюс независимые межслойные checkpoints | исчерпывающее покрытие правил и комбинаций нижних слоёв |

`visual` указывай в `quality_dimensions`, а визуальный oracle связывай с
`component`, `ui` или `e2e` в зависимости от фактического execution boundary.

## Правило распределения

1. Выведи `test_scenario` из требования или риска.
2. Разложи его на необходимые доказательства и назначь каждому самый быстрый
   достаточный слой.
3. Создай отдельный case на каждый слой, если меняются setup, oracle или
   классификация отказа.
4. Не дублируй одинаковую бизнес-комбинацию на всех слоях: нижний слой
   покрывает правила и границы, верхний — только критичную интеграцию.
5. Если проверка требует сеть, браузер, реальный процесс или durable storage,
   она не является unit.
6. Если case проверяет только HTTP contract, не называй его E2E.
7. Если case утверждает внутреннее состояние через UI, раздели UI observation
   и независимый API/persistence read-back либо зафиксируй oracle gap.

## Дефолт распределения для Редактора (монолит)

Редактор — монолит, а не набор независимых сервисов. `slider-web-editor`
(фронтенд) и `flask-slider-webeditor` (бэкенд) неразрывно связаны: при билде
артефакты редактора копируются в дерево flask (`slider-web-editor/build.sh`
пишет результат в `VITE_OUT_DIR`; flask отдаёт страницу редактора шаблоном
`templates/react-editor/index.html` и раздаёт бандл
`/static/react-editor-static/assets/`, а также `frontend/editor-static/assets`
через маршрут в `myproject.py`); деплой собирается единым candidate из
frontend+backend SHA (`scripts/editor-build-webhook.sh` control-plane).

Единица анализа — **один репозиторий**: `slider-web-editor` и
`flask-slider-webeditor` рассматриваются только вместе, граф и исходники
читаются по обеим половинам, рёбра билда и раздачи бандла — внутренние рёбра
монолита. Модель по одной половине пары — `INCOMPLETE_SOURCE_MODEL`, а не
завершённый анализ.

Многие процессы — рендеринг слайдов, правки на канве, undo/redo, экспорт —
существуют и наблюдаемы только через рендеринг UI; REST здесь внутренний
транспорт монолита, а не публичный контракт продукта.

Следствие для дизайна тестов (директива владельца 2026-11-05):

- дефолт размещения для Редактора — UI/E2E на Playwright в headless-режиме, а
  не «максимум логики на API»;
- отдельный API-кейс допустим только для backend-контракта с доказанной
  независимостью от рендеринга (авторизация, валидация, persistence); иначе
  API-вызовы остаются supporting/read-back внутри UI-сценария;
- «воспроизвёл через REST» не доказывает пользовательский сценарий, если его
  результат проявляется в рендеринге.

Для продукта Редактор
правило п.2 уточняется:

- основной слой для поведений, наблюдаемых пользователем, — `e2e` на Playwright
  по пользовательским путям (`ui` — одна поверхность), а не `api`; REST как
  самостоятельный слой доказательства для монолита практически неприемлем;
- отдельный `api`-case назначай только контракту, доказуемо независимому от
  рендеринга (авторизация, валидация, persistence);
- API-вызовы остальных сценариев остаются supporting/read-back внутри
  `ui`/`e2e`-кейса, а не самостоятельным доказательством пользовательского
  пути.

## Обязательная traceability

```yaml
test_scenario:
  id:
  business_goal:
  risks: []
  required_layers: []
  case_ids_by_layer:
    unit: []
    component: []
    api: []
    ui: []
    e2e: []

test_case:
  id:
  scenario_id:
  primary_layer: unit|component|api|ui|e2e
  execution: automated|manual
  quality_dimensions: []
  layer_reason:
  oracle_scope:
  out_of_layer_assertions: []
```

`out_of_layer_assertions` должен быть пустым. Непустой список означает, что
case нужно разделить или перенести на другой слой.
