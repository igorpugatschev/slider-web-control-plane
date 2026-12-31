---
name: slider-test-design
description: "Проектирование и ревью Slider AI API, UI или E2E тестов: выбор техники тест-дизайна, сокращение комбинаций, определение oracle, доказательство достаточности покрытия и conversion подтверждённого дефекта в regression model. Используй этот навык, когда проектируешь или ревьюишь API/UI/E2E тесты, выбираешь техники, определяешь oracle и доказываешь достаточность покрытия."
---

# Slider AI Test Design

## Назначение

Превращай требования, source behavior map и риски в проверяемую модель до
выбора pytest node, Playwright locator или ручных шагов.

**Главный принцип:** до автоматизации отдели действие от способа воспроизведения и согласуй минимальное покрытие требований, рисков и различий ролей.
Для `SCENARIO_APPROVAL` используй [гейт согласования сценариев](../slider-qa-loop/references/phases.md#гейт-согласования-сценариев-scenario_approval).

## Граница ответственности

- Используй раздел «Контракт QA: вход, работа навыка и выход» в `docs/slider-ai/slider-autotests/slider-context-storage.md` от корня control-plane: прочитай требования, gaps и permissions из общей БД; сохрани модель, oracle, решения о покрытии и основания с ACK, а не только в чате. Используй `context-engineering` и `qa-impact-analysis`, чтобы получить
  актуальные требования, классы поведения, переходы, риски и runtime oracle.
- Не считай source, unit test, макет, HTTP 200 или существующий автотест
  нормативным oracle без подтверждённого продуктового контракта.
- Передавай готовую модель в `slider-api-testing` или `slider-ui-testing`.
- `slider-autotests` означает framework; его физический root разрешается
  централизованно через `scripts/resolve-slider-autotests-path.sh`. Этот skill
  не запускает и не изменяет framework.
- Unit-тесты в продуктовых репозиториях используй только как read-only
  implementation evidence и источник testability leads. Не изменяй и не
  копируй их. Собственное unit-покрытие проектируй для `slider-autotests`.
- Тесты разработчиков используй как вход и основу для test design: извлекай из
  них проверяемые границы, состояния, негативные случаи и testability leads,
  затем подтверждай их требованиями, независимым oracle и runtime-проверкой.
  Они сами по себе не являются QA-покрытием, нормативным expected result,
  acceptance evidence или основанием для product verdict — независимо от того,
  проходят они или падают.
- Для анализа покрытия готовых тестов используй `qa-test-coverage-analyzer`.
- Не выноси product verdict: этот skill проектирует проверки, но не заменяет
  runtime evidence и human acceptance.

## Глубина проверки в согласованном объёме

Внутри существующих test basis, модели и `hypothesis_ledger` применяй четыре
вопроса. Не создавай дополнительный этап, обязательный документ или gate.

1. **Какие первичные данные проверяем?** Используй исходное вложение,
   воспроизводимый документ, фактический запрос/ответ, логи и код точного SHA,
   когда они нужны для данного риска. Пересказ не заменяет доступный оригинал.
   Собирай только нужные источники. Код и логи объясняют результат; ожидание задают требования или принятый контракт.
   До генерации сверь с оригиналом текст, форматирование и переносы строк. Воспроизведи способ ввода из ТЗ. Дополнительные сценарии проверяй отдельно от исходного обращения.
2. **Какой метод различит причины?** Назови технику и её цель: границы для
   диапазона, переходы состояний для Undo/Redo, сохранение → независимое чтение
   → открытие для persistence. Выбирай минимальный различающий эксперимент
   на самом дешёвом достаточном слое, а не все техники и комбинации сразу.
3. **Что подтвердит и что опровергнет гипотезу?** До эксперимента укажи
   наблюдаемый expected с источником, независимый способ проверки и сигналы
   успеха/отказа. Самооценка агента, код проверяемой функции и зелёный тест,
   повторяющий её вычисления, не являются независимым доказательством.
4. **Как исключить наиболее вероятную альтернативу?** При неожиданном actual
   проверь относящиеся к симптому предпосылки: валидность фикстуры, формат/ID,
   семантику единиц, миграцию, сохранение без операции либо штатное UI-действие.
   Выбери нужный контроль, не выполняй весь список автоматически. Ошибку теста,
   данных или окружения отделяй от продуктового дефекта; неизвестную причину
   не объявляй доказанной.

Это уточняет качество той же задачи: не расширяй scope до общего аудита,
не переписывай промпт ради нового согласования и не останавливай разрешённую
очередь. Неизменные источники, модель и валидное evidence переиспользуй;
повторяй только затронутую проверку после изменения предпосылок. Реальный
oracle gap обрабатывается по действующим правилам, а не догадкой.

Принцип «глубже в том же объёме» адаптирован из
[be-ambitious](https://github.com/DannyMac180/skills/blob/main/be-ambitious/SKILL.md).
Его самостоятельный этап переписывания промпта и ожидания команды не применяется.

## Архитектура продукта: Редактор — монолит (директива владельца 2026-11-05)

До проектирования пройди [выбор по риску](../slider-qa-loop/references/editor-debug.md): ожидаемые изменения, инварианты соседей и независимая проверка.
Редактор — монолит, а не набор независимых сервисов: `slider-web-editor`
(фронтенд) и `flask-slider-webeditor` (бэкенд) неразрывно связаны — при билде
артефакты редактора копируются в дерево flask, flask отдаёт страницу редактора
шаблоном `templates/react-editor/index.html` и раздаёт бандл
`/static/react-editor-static/assets/` (маршрут в `myproject.py`), а деплой
собирается единым candidate из frontend+backend SHA
(`scripts/editor-build-webhook.sh`). Как единица анализа это **один репозиторий**:
`slider-web-editor` и `flask-slider-webeditor` рассматриваются только вместе; граф, узлы и рёбра строятся по обеим половинам, а модель по одной из них —
`INCOMPLETE_SOURCE_MODEL`. Рендеринг слайдов, правки на канве, undo/redo,
экспорт существуют и наблюдаемы только через рендеринг UI; REST — внутренний
транспорт монолита, а не публичный контракт продукта.

Следствие для шага 8 (полная evidence-цепочка —
[references/test-pyramid-layer-contract.md](references/test-pyramid-layer-contract.md)):

- основной вид — E2E на Playwright по пользовательским путям; UI-кейс — одна
  поверхность. REST не является самостоятельным слоем доказательства;
- отдельный API-кейс — только для backend-контракта с доказанной
  независимостью от рендеринга (авторизация, валидация, persistence); иначе
  API-вызовы остаются supporting/read-back внутри UI-сценария;
- «воспроизвёл через REST» не доказывает пользовательский сценарий, если его
  результат проявляется в рендеринге;
- независимые E2E-сценарии запускаются параллельно (xdist) при доказанной
  изоляции данных и аккаунтов; `runtime_workers` — по числу сценариев.

## Проверка сохранения Редактора (autosave-контракт, директива владельца 2026-11-09)

Сохранение презентации не мгновенно: автосейв запускается в течение ~6 секунд
после изменения либо по штатным триггерам — экспорт и выход на Дашборд кнопкой
«Назад». Отсутствие немедленного события записи (`mode:set`) не доказывает
потерю данных: дождись события сохранения или примени триггер и только потом
выполняй reload/read-back. Контент сгенерированного слайда проверяй по
элементам слайда (canvas/aria snapshot items), а не по `body.innerText`
целиком: текст промпта остаётся в поле ввода и даёт ложное совпадение.

## Рабочий процесс

1. **Зафиксируй test basis.** Атомизируй наблюдаемое поведение, риски и
   ограничения. Неизвестное — `UNKNOWN`; без ожидаемого результата — `BLOCKED`, не допущение.
   До основной волны раскрой широкие AC и NFR по [контракту конечного покрытия](references/finite-coverage.md); короткий probe уточняет модель, но не заменяет её.
   До denominator раздели source inventory на `ACTIONABLE_REQUIREMENT`,
   `HEADER`, `COMMENT_CLARIFICATION`, `MEDIA_SCENARIO` и `REFERENCE_ONLY`.
   Заголовки не являются функциональными требованиями. Каждая actionable
   строка получает oracle decision; каждый комментарий и media item — явную
   связь со сценарием либо доказанное исключение.
   Сначала построй трассировку от каждого нормативного требования к model row,
   case либо явному gap. Wiki/specification/acceptance criteria задают
   функциональный oracle; Figma/design system задают существенное визуальное
   соответствие без pixel-perfect требования; comments/media уточняют, а
   source/runtime только подтверждают реализацию.
2. **Выбери методику Graphify-first.** Сформируй risk fingerprint и примени
   on-demand retrieval из `references/methodology-knowledge-contract.md`.
   Не найденную методику фиксируй как `methodology_gap`; direct fallback без
   разрешённой причины запрещён. Перед source discovery обязателен
   `node scripts/graphify-workspace.mjs --ensure <repo>` с receipt и freshness в
   `context_gate_v1`; используй Graphify и typed scoped fallback.
3. **Подключи PowerPoint reference по применимости.** Если задача затрагивает
   Editor, templates, PPT/PPTX, canvas elements, import/export или сравнение с
   PowerPoint, примени отдельный Graphify-first контракт
   `references/powerpoint-reference-contract.md`: один объединённый запрос по
   artifact `powerpoint-reference-knowledge` и максимум один gap query.
   Различай роли источников, не используй analog implementation как PowerPoint
   oracle и фиксируй parity только как `UNKNOWN|CANDIDATE`. Methodology
   retrieval остаётся отдельным и не смешивается с reference selection.
4. **Построй модель.** Используй selected knowledge, technique и coverage
   criteria, полученные по graphify-first. Проверь точные cards/IDs после
   graph pointers; при неполном графе сначала зафиксируй typed scoped fallback.
   Для
   Front-end/UI/E2E/visual задач обязательно примени операционный контракт
   `references/frontend-interaction-and-rendering.md`.
   Если доступен Figma/design baseline, дополнительно обязательно примени
   `references/figma-visual-oracle-contract.md`: зафиксируй frame/version,
   построй матрицу `viewport × state × data`, раздели visual, behavior и
   accessibility oracle и классифицируй расхождения до bug verdict. Веди
   `figma_evidence_v1`, раздельные visual/behavior/accessibility counters и не
   засчитывай semantic test как visual automation. STOP-GATE: при Figma-макете visual coverage обязательна до verdict; детали — `references/figma-visual-oracle-contract.md`.
   При callable Figma plugin получай design context через него: перед
   `get_design_context` загрузи `figma:figma-design-to-code`, а перед
   `use_figma` — `figma:figma-use`. Project reader `slider_figma_get_node`
   сохраняет нормализованный read-only evidence; browser/REST — явный fallback.
5. **Определи oracle.** Для каждой строки модели укажи наблюдаемый expected
   result, источник истины и evidence. Разделяй достижимость действия, видимый
   результат, persistence и независимый read-back. Toast или screenshot не
   заменяют persistence/server/state oracle.
6. **Получи минимальные кейсы.** Каждый кейс покрывает новую строку, границу,
   rule, transition, interaction или property; объединяй только общий setup.
   Оцени `automation_fit` (ценность, seam, oracle, данные, диагностичность,
   стоимость), чтобы выбрать слой и форму постоянного pytest node; нет seam —
   `TESTABILITY_GAP`, блокирующий приёмку, не `manual-only`.
7. **Проверь достаточность.** Посчитай непокрытые строки модели, категории и
   критичные риски. Исключения разрешены только с причиной и residual risk.
8. **Размести проверки по слоям.** Для Редактора дефолт — UI/E2E на Playwright headless:
    продукт монолитный, многие поведения видны только через рендеринг; отдельный
    API-кейс — только без рендеринг-зависимости, иначе API — read-back в UI-сценарии.
   Сначала прочитай `references/test-pyramid-layer-contract.md`. Разделяй
   бизнес-сценарий и дочерние тест-кейсы: сценарий может связывать несколько
   слоёв, но каждый кейс имеет ровно один `primary_layer`. `manual` — способ
   исполнения, `visual` — quality dimension; не записывай их как слой.
   Для unit-кандидата докажи: небольшой законченный фрагмент поведения,
   выполнение без сети/браузера/реального процесса, независимость от порядка,
   наблюдаемый результат и наличие сложной либо бизнес-критичной логики.
   Тривиальную проводку, private methods и точную последовательность внутренних
   вызовов не покрывай ради процента coverage.
9. **Напиши и выполни automation probe.** Для каждого
   `automation_candidate: true` в том же Design Flow создай настоящий pytest
   node и выполни `$slider-runtime-characterization`. Выбирай probe по
   `primary_layer`; UI/E2E использует Playwright в headless-режиме и пассивный CDP. Наблюдение
   возвращай в case как actual evidence и классифицируй как regression
   candidate, bug reproducer, characterization only или testability gap.
10. **Проанализируй observation.** Повторно используй selected knowledge IDs,
    technique и coverage criteria текущего design; не выполняй второй
    methodology retrieval без доказанного gap. Раздели методологический вывод
    о достаточности проверки и product acceptance comparison с явным
    provenance каждого expected result.

## Выбор техники

| Сигнал | Основная техника | Reference |
| --- | --- | --- |
| Диапазоны, лимиты, пустые/особые значения | equivalence partitioning + boundary value analysis | `references/domain-and-boundaries.md` |
| Известен изменённый код: ветви, условия, границы, циклы, сохранение | structural white-box design — обязательный шаг каждой задачи, не опция по риску | `agents/slider-ai-qa/references/white-box-testing-practice.md` |
| Бизнес-правила из нескольких условий | decision table | `references/decisions-and-combinations.md` |
| Много параметров, полный Cartesian product дорог | pairwise/t-way combinatorial | `references/decisions-and-combinations.md` |
| Lifecycle, offline/retry/conflict/recovery | state-transition/model-based testing | `references/state-and-scenarios.md` |
| Сложный ввод с устойчивыми инвариантами | property-based + metamorphic testing; для AI-генерации обязательны [проверка связанных фактов и отрицательный контроль перестановки](references/properties-and-oracles.md#связанные-факты-в-ai-генерации) | `references/properties-and-oracles.md` |
| Подтверждённый дефект | defect taxonomy + focused regression | `references/slider-examples.md` |
| Несколько источников требований или спорный oracle | requirements-based testing + traceability | `K-KULIKOV-REQUIREMENT-TRACEABILITY` |
| Выбор слоя и формы постоянного автотеста | automation candidate analysis | `K-SAMBAMURTHY-AUTOMATION-*` |
| Дорогие/разделяемые pytest resources | fixture lifecycle design | `K-OKKEN-FIXTURE-LIFECYCLE` |
| Figma/design baseline без pixel-perfect | semantic design conformance | `K-TANG-SEMANTIC-DESIGN-CONFORMANCE` |
| Чистая или извлечённая бизнес-логика | behavior/output/state-based unit testing | methodology cards `K-KHORIKOV-*` |
| Внешнее наблюдаемое взаимодействие | boundary interaction test только на системной границе | methodology cards `K-KHORIKOV-*` |

Комбинируй техники только для разных источников риска. Decision table не
заменяет границы, pairwise не гарантирует сложные business rules, а state model
не определяет oracle автоматически.

## Обязательный результат

```yaml
test_design:
  basis:
    requirements: []
    risks: []
    unknowns: []
  methodology_selection:
    context_channel: graphify|direct-fallback
    artifact: qa-methodology-knowledge
    query_count:
    fallback_reason:
    risk_fingerprint:
    methodology_queries: []
    candidate_knowledge_ids: []
    selected_knowledge_ids: []
    rejected_knowledge_ids: []
    methodology_gaps: []
    registry_fingerprint:
  powerpoint_reference_selection:
    context_channel: graphify|direct-fallback
    artifact: powerpoint-reference-knowledge
    query_count:
    registry_fingerprint:
    selected_reference_ids: []
    rejected_reference_ids: []
    selected_source_roles: []
    comparison_rows:
      - reference_id:
        parity_status: UNKNOWN|CANDIDATE
        oracle_channels: []
    reference_gaps: []
    fallback_reason:
  models:
    - id:
      technique:
      dimensions_or_rules: []
      coverage_criterion:
  pyramid_allocation:
    scenarios:
      - id:
        business_goal:
        risks: []
        required_layers: []
        case_ids_by_layer:
          unit: []
          component: []
          api: []
          ui: []
          e2e: []
  expectations: []  # контракт: agent-evidence-contract.md; схема qa-expectations.schema.json
  cases:
    - id:
      scenario_id:
      covers: []
      primary_layer: unit|component|api|ui|e2e
      execution: automated|manual
      quality_dimensions: []
      layer_reason:
      oracle_scope:
      out_of_layer_assertions: []
      interaction:
        initial_state:
        target_semantics:
        reachability_oracle:
        resulting_state:
      oracle:
        user_visible:
        persistence:
        independent_readback:
        supporting:
        not_applicable_reasons: {}
      environment:
        browser:
        viewport:
        input_mode:
        risk_slice:
      async:
        immediate_state:
        convergence_condition:
        durable_or_recovery_state:
      test_data:
        class: persistent_fixture|disposable_copy|generated|external
        fixture_id:
        owner:
        mutation_policy: read_only|copy_before_change|mutable
        cleanup:
          mode: preserve|delete_copy|rollback|not_available
          reason:
        parallel_safety:
          isolated:
          namespace:
          collision_risk:
      automation_candidate:
      automation_fit:
        repeated_value:
        stable_public_seam:
        machine_observable_oracle:
        controlled_data_and_cleanup:
        diagnostic_evidence:
        maintenance_cost:
        decision: AUTOMATE|MANUAL|CHARACTERIZATION_ONLY|TESTABILITY_GAP
      unit_design:
        behavior_unit:
        isolation_boundary:
        dependency_policy:
        observable_result:
        quality_attributes: []
        rejected_implementation_details: []
      executable_scenario:
        probe_kind: unit|component|api|ui|e2e
        pytest_node:
        runner:
        observation_channels: []
        actual_behavior:
        execution_status:
        classification:
      result_analysis:
        methodology_criteria_applied: []
        coverage_criteria_satisfied: []
        coverage_criteria_unsatisfied: []
        product_acceptance_status: MATCH|MISMATCH|UNKNOWN|BLOCKED
        acceptance_provenance:
        design_decision:
      test_design_basis:
        methodology_refs:
          - id:
            applied_to:
        practice_refs:
          - source:
            applied_to:
        selection_reason:
  existing_coverage:
    - model_row:
      test_node:
      action_and_state_match:
      proven_oracle_links: []
  missing_coverage: []
  defect_regressions:
    - id:
      minimal_counterexample:
      missed_model_row:
      neighbor_cases: []
      permanent_target:
      approval_and_lifecycle:
  exclusions:
    - combination:
      reason:
      residual_risk:
  coverage:
    model_rows_total:
    model_rows_covered:
    critical_risks_uncovered:
    unclassified_test_basis_classes:
    uncovered_test_design_categories:
    unreachable_critical_actions:
    unproven_oracle_links:
    unclassified_async_states:
    uncovered_critical_geometry_risks:
  handoff:
    automation_target:
    testability_gaps: []
```

Каждый selected ID должен быть связан минимум с одним risk/model row/case.
Каждый rejected ID содержит причину; число выбранных карточек само по себе не
является coverage. Product oracle хранится отдельно от methodology selection.
Для P0/P1 обязательны `test_design_basis` и expectations; pre-check: `node scripts/qa-expectations.mjs precheck <file> --task-state <state>`. При активном пилоте GRACE 7 до runtime проверь дубли, смежность и основания повторов по промтам 15–16 из `grace7-pilot-prompts.md`. Persistent fixture не изменяется на месте: read-only либо disposable copy.
При параллельном aggregate укажи isolation namespace или явный collision risk.

`PASS-ready` требует:

- `critical_risks_uncovered: 0`;
- `unclassified_test_basis_classes: 0`;
- `uncovered_test_design_categories: 0`;
- `unreachable_critical_actions: 0`;
- `unproven_oracle_links: 0`;
- `unclassified_async_states: 0`;
- `uncovered_critical_geometry_risks: 0`;
- у каждого исключения есть причина и residual risk;
- каждый case связан со scenario, имеет один `primary_layer`, а
  `out_of_layer_assertions: []`;
- для каждого scenario заполнены необходимые слои и `case_ids_by_layer`;
- все неизвестные либо разрешены evidence, либо честно блокируют конкретный
  verdict.

Если подтверждённых дефектов нет, `defect_regressions: []` допустим.

## Категории полноты Slider AI

Для каждого применимого класса классифицируй: positive, boundary, negative,
state transition, persistence/reload, visual/layout и recovery. Категория может
быть `NOT_APPLICABLE` только с проверяемой причиной.

Для Canvas/Editor отдельно моделируй тип объекта, замкнутость, layout-позицию,
режим, роль и состояние. Общий UI-компонент не доказывает общий доменный
контракт для фигур, линий, стрелок и кривых. Доступность — отдельный oracle,
чеклист в [accessibility-oracle.md](references/accessibility-oracle.md), непроверенное — gap.

## Частые ошибки

- Составить список примеров без формальной модели и назвать его достаточным.
- Перебрать все комбинации вместо выбора interaction strength по риску.
- Спрятать неизвестный контракт внутри «разумного допущения».
- Проверить сообщение UI, но не сохранённое состояние после reload/другого
  клиента.
- Перенести объект из граничной позиции и считать visual finding закрытым.
- Создать один огромный E2E-тест вместо распределения oracle по слоям.
- Скопировать шаг из первого сценария вместо выноса в общий слой: второе
  повторение блока — сигнал к выносу, а не к копии. Правила — словарь
  `docs/dev_guide/test_framework_patterns.md` в `slider-autotests`, измерение —
  область `tests` гейта качества кода.
- Описать одно поведение двумя суитами (например `Baseline`- и
  `Characterization`-классами с одинаковыми пробами): прослойки расходятся при
  первой правке, а одна проба начинает описывать старое поведение. Поведение
  фиксирует одна проба в одном файле; найденные отличия переносятся в allowlist
  с комментарием.

## Источники

Практические первоисточники и правила их применения собраны в
`references/practical-sources.md`. Они дают техники, но не являются oracle
поведения Slider AI.

## Обязательные правила проверок (владелец: QA/SDET)

- На каждый функционал — позитивные и негативные проверки; отсутствие негатива
  фиксируется как gap с причиной. Доменные проверки: классы эквивалентности,
  границы, пустые, сверхбольшие/сверхмалые, `0`, `±1`, min/max, денормализованные
  и под-пороговые значения, недопустимые комбинации и отказы.
- Все проверки и подтверждённые дефекты превращаются в постоянные автотесты;
  нет стабильного seam — `TESTABILITY_GAP`, блокирующий приёмку. Manual execution
  — промежуточный способ получения runtime evidence, не финальный статус;
  исключение требует явного решения пользователя с владельцем и trigger.
- Для полей ввода обязательны негативные проверки валидации, верификации и
  санитизации, включая инъекции (XSS, SQL, шаблонные), на реальной пользовательской
  границе; прямой API или запись в хранилище проверку не заменяют.
- Интеграционные сценарии сокращай попарно (pairwise), фиксируя выбранные пары
  и исключённые комбинации в test design basis; логируй ключевые шаги и oracle.
- Независимые сценарии запускай параллельно при изолированных данных; последовательность
  — только для доказанно конфликтующих.

## Скорость и переносимость сценариев

- Каждый автотест воспроизводим вручную по `agents/slider-ai-qa/references/test-case-contract.md`: импорт — из Microsoft PowerPoint, экспорт — из данных, созданных в Редакторе; не через генераторы PPTX, JSON/XML или API/БД. Чтение — диагностика. Фиксируй происхождение и ручную подготовку; round-trip и unit/component не заменяют пользовательский путь, прежний synthetic PASS требует ручной перепроверки.
- Асинхронность обязательна (директива владельца 2026-10-30): независимые
  запросы, сценарии и подготовку данных выполняй конкурентно, а независимые
  тесты — параллельно (xdist) при доказанной изоляции; sync/последовательность
  — исключение с явной причиной. Для группы укажи зависимости и изоляцию;
  зависимые шаги, смена deploy и конфликтующие изменения последовательны.
- Используй ограниченную конкурентность по доступной памяти, CPU и лимитам
  стенда; для браузеров выделяй отдельные context и данные. Увеличение числа
  workers допустимо после проверки изоляции и короткого прогона. Общие токены,
  квоты и mutable fixtures сначала изолируй; `async` сам по себе изоляции не даёт.
- Ожидай конкретное событие или состояние с ограниченным timeout вместо
  фиксированных sleep. Пока одна проверка ждёт, выполняй независимую работу;
  собирай результаты по готовности, сохраняя отдельный результат каждого кейса.
  По длительностям выявляй медленные проверки; повторяй только затронутые кейсы,
  если полный прогон не требуется риском или действующим gate.
- Проектируй один переносимый сценарий для Docker и olddev. Base URL, доступы,
  адреса зависимостей, пути evidence и допустимую конкурентность передавай через
  профиль окружения и fixtures; не зашивай localhost, hostname, абсолютные пути,
  ID существующих объектов или секреты в логику теста.
- Для воспроизводимости задавай требования к test data, подготовку, независимый read-back и cleanup. Используй стабильные selectors и API-контракты; данные
  создавай или разрешай через fixtures с уникальным namespace прогона/worker, соблюдая происхождение данных.
  Не полагайся на порядок тестов или наличие случайной презентации в списке.
- Различия функционала Docker и olddev описывай явными capabilities профиля,
  подтверждёнными runtime evidence. При отсутствии необходимой возможности
  фиксируй непроверенный сценарий и точный trigger переноса на подходящий стенд
  по действующей классификации; не объявляй PASS и не делай безусловный skip.
  Oracle определяется требованиями: не ослабляй assertions под окружение.
- В receipt фиксируй профиль, source/deployed SHA, версию сценария и fixtures,
  capabilities, workers, длительности и gaps. Локальный результат не переносится
  на olddev автоматически; approvals сборки и этапов остаются отдельными.

## Связанные репозитории в модели поведения

- Для задач с библиотеками GitLab `libs` используй справочник
  `docs/slider-ai/libs-qa-reference.md` относительно корня control-plane:
  выбор слоя, проверка фактической зависимости candidate и независимость oracle.
- Перед выбором техник собери узлы и рёбра проверяемого функционала по всем
  связанным репозиториям (frontend → backend → конвертер); backend-контракт
  (endpoint, поля, валидация, коды ответов) входит в test basis, если
  поведение его использует.
- Не ограничивайся веткой задачи: решение другой задачи или базовый контракт
  могут находиться в другом репозитории и на другом SHA.

## Классификация замечаний

Ожидание определяется текущим согласованным требованием и независимым
пользовательским инвариантом. Source описывает реализацию и риск, а не норму.
PRODUCT_BUG требует воспроизводимого нарушения на подтверждённом candidate:
неверный бизнес-результат, геометрия UI, потеря сохранения, права, async effects
допускают finding при HTTP 200. Предусмотренный 4xx не является багом сам по себе.
IMPLEMENTATION_SPECIFIC — только принятое ограничение с decision/source evidence;
неизвестное ожидание — ORACLE_GAP/BLOCKED. Старые находки не переписываются
автоматически: сохранить previous evidence и выполнить адресный retest.

## Короткий цикл и white-box техники

White-box обязателен в каждой задаче и применяется по максимуму (директива
владельца 2026-10-30); по риску — только глубина, сама техника не опциональна.
Ветви, условия, границы, циклы, состояния и сохранение выводи из графа
Graphify затронутых узлов всех связанных репозиториев и точного diff по
правилам и таблице «элемент кода → проверка» из `agents/slider-ai-qa/references/white-box-testing-practice.md`;
каждой значимой ветви — проверка или обоснованный пропуск; runtime — e2e MCP,
persistence — read-back из БД, ошибки стендов — Elastic QA.

## Типичные ошибки (gotchas)

- Исходники и наблюдаемое поведение дают characterization, а не норму. Без
  принятого контракта или независимого пользовательского инварианта ставь
  ORACLE_GAP/BLOCKED, а не «так работает — значит правильно».
- Молчаливое изменение ожиданий старых тестов останавливает приёмку. Дрейф
  допустим только при явной декларации в ТЗ, wiki или комментариях к задаче.
- Статус-код не является oracle: 4xx может быть предусмотрен, а 200 — скрывать
  неверное сохранение, геометрию или права.
- Не раздувай декартовы комбинации: пять техник применяются по смыслу, а не
  для количества прогонов.
- Настройки окружения, доступы и данные держи отдельно от логики и oracle,
  иначе сценарий не переносится между Docker и olddev.
- Успешный неизменённый сценарий повторно не прогоняй; расширяй прогон только
  при изменении общего helper или доказанном риске для соседних сценариев.

При выборе сценариев: сначала проверка правки, затем смежный регресс по принятому qa-docs; reuse/extend/new и неизменность oracle обязательны.
Контракт и gate --regular: `agents/slider-ai-qa/references/regular-task-contract.md` от корня control-plane.
