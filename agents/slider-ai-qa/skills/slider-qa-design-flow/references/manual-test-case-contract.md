# Контракт candidate и ручных тест-кейсов

## Файлы

```text
.reports/design/<task-id>/
├── design-manifest.yaml
└── manual-test-cases.md
```

Оба файла являются ignored candidate. Они не публикуются и не коммитятся до
выполнения design approval, product acceptance и ownership/freshness gate.

## `design-manifest.yaml`

```yaml
design_manifest:
  task_id:
  task_url:
  candidate_revision:
  candidate_hash:
  status:
  requirements: []
  source_behavior_map: []
  models: []
  pyramid_allocation:
    scenarios: []
    cases_by_layer:
      unit: []
      component: []
      api: []
      ui: []
      e2e: []
    mixed_layer_cases: []
  coverage:
    critical_risks_uncovered:
    unclassified_test_basis_classes:
    uncovered_test_design_categories:
  unknowns: []
  testability_gaps: []
  runtime_characterization:
    mode: AUTO
    required:
    probes_by_layer:
      unit: []
      component: []
      api: []
      ui: []
      e2e: []
    scenario_nodes: []
    unclassified_scenarios:
    result_analysis:
      methodology_criteria_applied: []
      coverage_criteria_satisfied: []
      coverage_criteria_unsatisfied: []
      product_acceptance_criteria: []
      design_decisions: []
      remaining_oracle_gaps: []
  review_feedback: []
  publication_targets: []
  learning_observation:
```

`candidate_revision` — целое число, начинающееся с `1`. Любое содержательное
изменение candidate повышает revision, пересчитывает hash и инвалидирует
прежний approval.

`candidate_hash` — SHA-256 нормализованного `manual-test-cases.md`:

1. использовать UTF-8;
2. нормализовать переводы строк к LF;
3. удалить trailing whitespace каждой строки;
4. обеспечить ровно один завершающий LF;
5. вычислить SHA-256 полученных байтов в lowercase hex.

Approval действителен только для одновременно совпадающих task ID, revision и
hash последней показанной редакции.

## `manual-test-cases.md`

Каждый кейс содержит полный блок:

```yaml
manual_case:
  id:
  scenario_id:
  title:
  primary_layer: unit|component|api|ui|e2e
  execution: manual
  quality_dimensions: []
  layer_reason:
  oracle_scope:
  out_of_layer_assertions: []
  provenance:
  requirement_or_risk:
  technique:
  covers: []
  preconditions: []
  test_data: []
  environment: []
  steps:
    - step:
      action:
      expected_result:
      evidence:
  oracle:
    user_visible:
    persistence:
    independent_readback:
  cleanup: []
  result_criteria:
    pass:
    fail:
    blocked:
  automation_candidate:
  executable_scenario:
    probe_kind: unit|component|api|ui|e2e
    pytest_node:
    runner:
    observation_channels: []
    actual_behavior:
    execution_status:
    classification:
```

### Правила кейса

- `id` функциональный и task-neutral; Bitrix ID указывается только в
  `provenance`.
- `scenario_id` связывает кейсы одного бизнес-пути на разных слоях. Сценарий
  может быть межслойным, но каждый кейс имеет ровно один `primary_layer`.
- `execution: manual` — способ выполнения, не слой. `visual`, accessibility,
  performance, security и data указываются только в `quality_dimensions`.
- `out_of_layer_assertions` всегда пуст. Если assertion требует другой слой,
  создай отдельный case и свяжи его тем же `scenario_id`.
- Один кейс проверяет одну различимую причину отказа. Разные failure reasons
  разделяются.
- `steps` воспроизводимы человеком без знания исходников. Каждый объект шага
  атомарно связывает `step`, `action`, наблюдаемый `expected_result` и
  требуемое `evidence`; раздельный массив expected results запрещён.
- Expected product result берётся только из explicit task requirement,
  accepted product contract/accepted QA truth либо доказанного независимого
  invariant/read-back. Source/current implementation/test/methodology
  объясняют поведение и риски, но не являются нормативным oracle.
- `user_visible` — основной пользовательский oracle. UI, DOM и API — отдельные
  evidence channels по применимости, но не заменяют его.
- Для durable state обязательны save и reload/reopen; `persistence` и
  `independent_readback` описываются отдельно.
- Если oracle не доказан, зависимый case получает `UNKNOWN/BLOCKED`, а не
  предполагаемый expected result.
- Если звено oracle неприменимо, указать проверяемую причину, а не оставлять
  скрытое допущение.
- `test_data` фиксирует ownership и shared/disposable lifecycle.
- `cleanup` безопасно возвращает shared fixture либо удаляет disposable data;
  результат cleanup проверяется независимо.
- Кейс связан минимум с одним requirement, risk или model row через `covers`.
- `pass`, `fail` и `blocked` однозначно различают продуктовый результат,
  несоответствие и невозможность проверки.
- Без разрешённого testing runtime остаётся явным gap предварительного review.
  Для каждого `automation_candidate: true` `executable_scenario` создаётся в
  разрешённом testing. Он связывает кейс с реально запущенным pytest
  node из `$slider-runtime-characterization`; псевдокод и trace не заменяют
  node. Playwright обязателен для UI/E2E, а unit/API/component используют
  подходящий публичный исполняемый seam. Недоступный seam — `TESTABILITY_GAP`,
  а не разрешение копировать product logic.
- Actual result анализируется с применением уже выбранных methodology cards и
  их coverage criteria. Эти критерии оценивают качество модели и достаточность
  проверки, но не создают product acceptance criterion.
- Product acceptance criterion обязан иметь provenance:
  `BITRIX_REQUIREMENT`, `YANDEX_WIKI_REQUIREMENT`, accepted product contract,
  accepted QA truth либо доказанный independent invariant/read-back. Без него
  результат получает `UNKNOWN|ORACLE_REQUIRED`, даже если probe стабилен.
- Допустимые runtime classifications: `REGRESSION_CANDIDATE`,
  `BUG_REPRODUCER`, `CHARACTERIZATION_ONLY`, `TESTABILITY_GAP`,
  `RUNTIME_BLOCKED`, `PROBE_FAILURE`.

## Готовность к `USER_REVIEW`

```yaml
coverage:
  critical_risks_uncovered: 0
  unclassified_test_basis_classes: 0
  uncovered_test_design_categories: 0
  mixed_layer_cases: 0
```

Кроме нулевых счётчиков:

- все готовые кейсы имеют manual action и observable expected result;
- все кейсы распределены по пирамиде, не смешивают layer-specific oracle и
  связаны со scenario через `case_ids_by_layer`;
- unknowns и testability gaps перечислены отдельно;
- existing accepted cases переиспользованы только при совпадении model row,
  action/state и oracle;
- legacy case считается existing accepted только после независимой проверки
  текущим Test Designer: актуальная применимость, requirement provenance,
  воспроизводимые действия, observable oracle, test data и отсутствие
  неразрешённого evidence conflict; результат фиксируется как
  `DESIGNER_CONFIRMED_ACCEPTED`;
- расположение legacy case в `slider-qa-docs` и его прежняя отметка о приёмке
  сами по себе не являются подтверждением; bulk promotion запрещён;
- дубликаты и комбинации без отдельного риска удалены;
- runtime gaps и ожидающие testing nodes явно указаны; после разрешённой
  characterization результаты возвращаются в модель;
- исполненные nodes классифицированы, непроверенные не выдаются за PASS;
- автоматизация и публикация в постоянные репозитории не выполнялись.

## Review delta

После `revise` вернуть:

```yaml
review_delta:
  candidate_revision:
  candidate_hash:
  changed_cases: []
  added_cases: []
  removed_cases: []
  coverage_delta:
  remaining_unknowns: []
  ready_for_approval:
```

Каждое замечание связывается с case ID и model row. Новая revision
инвалидирует любое прежнее `APPROVE DESIGN`.

## Публикация

Публиковать можно только при одновременном наличии:

```text
APPROVE DESIGN <Bitrix ID>
+ совпадающие candidate_revision и candidate_hash
+ product acceptance
+ slider-qa-docs ownership/freshness gate
```

В `slider-qa-docs` переходят только task-neutral manual cases, применимые test
data, traceability и coverage/gap delta. Rejected cases, review discussion,
raw evidence и история revisions не публикуются.

Candidate удаляется только после доказанного переноса, целевых проверок и
проверки обратных ссылок.
