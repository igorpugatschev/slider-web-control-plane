---
name: slider-qa-design-flow
description: "Использовать, когда пользователь передаёт одну задачу Slider AI для проектирования, runtime characterization, ручного review, исправления или приёмки layer-specific test cases и исполняемых automation probes. Используй этот навык, когда пользователь передаёт одну задачу Slider AI для проектирования, runtime characterization, ручного review или приёмки test cases и probes."
---

# Slider AI QA Design Flow

## Назначение

Controller обеспечивает подготовку и review test design для одной явно
указанной задачи. Он использует `$context-engineering`, `$slider-test-design` и
может передать independently reviewed characterization package отдельному
Runtime через `$slider-runtime-characterization`. При разрешённом testing
результаты возвращаются в модель; предварительный review явно отмечает gaps.
Product verdict не назначается.

Для `draft|revise` `runtime_characterization: AUTO` действует только внутри
отдельно разрешённого testing на подтверждённом candidate. Без разрешённого testing
сохрани предварительный design и runtime gaps; не запускай runtime или probe.

## Запреты

Входные requirements/model/permissions прочитай из общего slider-context, а
готовый design/review и gaps сохрани с evidence/ACK по разделу «Контракт QA:
вход, работа навыка и выход» в `docs/slider-ai/slider-autotests/slider-context-storage.md`
от корня control-plane. Переход к USER_REVIEW не означает product acceptance.

- product runtime разрешён только как bounded characterization после
  provisional design, подтверждённого deploy и отдельного разрешения testing;
  до него обязателен source freshness gate;
- product source и `slider-autotests` остаются read-only;
- физический framework root определяется только через
  `scripts/resolve-slider-autotests-path.sh`, но Test Designer не запускает и
  не изменяет framework;
- `$slider-qa-loop` не вызывается;
- постоянные автотесты не изменяются; task-scoped probes создаются только в
  ignored `.reports/` и запускаются штатным runner `slider-autotests`;
- публикация без design approval и product acceptance запрещена;
- author и reviewer test design должны быть разными ролями для high-risk или
  runtime-bound candidate;
- `$slider-runtime-characterization` выполняет Controller либо отдельный Runtime
  после независимого review package; product runtime остаётся
  последовательным.

## Candidate

Храни только ignored-артефакты:

```text
.reports/design/<task-id>/
├── design-manifest.yaml
└── manual-test-cases.md
```

Подробный формат и lifecycle определены в
`references/manual-test-case-contract.md`. Raw browser evidence, credentials,
cookies и task/session logs не сохраняй.

## Source context

До source analysis для `draft` или `revise` выполни `graphify-first` только
для затронутых repositories и доказанных зависимостей: `--ensure <repo>`,
реальный Graphify query и exact read либо заранее записанный typed scoped
fallback. Сохрани SHA, content freshness и tool receipts в `context_gate_v1`.
Не переключай frozen candidate на stage; обслуживание индексов требует отдельной инфраструктурной команды. Неизменное evidence можно
переиспользовать; `publish` без повторного анализа не запускает refresh.
`QA_RUN_PREPARATION` выполняется только в отдельно разрешённом testing.

## Actions

### `draft`

Вход содержит ровно одну задачу Bitrix24.

1. При наличии Yandex Wiki link проверь REST readiness и читай страницу через
   `scripts/yandex_wiki_read.py --mode resolve` либо общий
   `scripts/context_fetch.py fetch`. Нужны OAuth с `wiki:read` и ID организации
   в локальном `.env`; ошибки `AUTH`, `ACCESS`, `CONNECTIVITY` или
   `INCOMPLETE_CONTEXT` остаются у зависимого источника без автоматического
   браузерного fallback.
2. Сформируй `change_analysis_basis`:
   - fresh Bitrix description, comments и применимые attachments;
   - link inventory через canonical Bitrix intake; Yandex Wiki и Figma
     разрешаются через проектные REST-каналы;
   - provenance каждого normative/design утверждения:
     `BITRIX_REQUIREMENT`, `YANDEX_WIKI_REQUIREMENT` или `FIGMA_DESIGN`;
   - exact change inventory из Git/GitLab MR/commit/diff при доказанном
     attribution; task ID сам по себе не attribution;
   - существующие сценарии из `slider-qa-docs` как `UNVERIFIED_LEAD`; accepted
     coverage образуют только строки с актуальной независимой аттестацией
     текущего Test Designer.
3. Не считай analysis complete, пока каждый применимый `YANDEX_WIKI`/`FIGMA`
   source не получил `RESOLVED` либо явный `BLOCKED`. Для Wiki сохраняй URL,
   channel, hash и статус чтения из REST bundle.
   Для `FIGMA_DESIGN` при callable Figma plugin сначала загрузи
   `figma:figma-design-to-code` перед `get_design_context`; для уникального
   Plugin API read/write — `figma:figma-use` перед `use_figma`.
   `slider_figma_get_node` используй для нормализованного read-only bundle и
   точечных свойств, а REST/browser — только как зафиксированный fallback.
4. Определи affected components.
5. По `../graphify-first/SKILL.md` проверь freshness и выполни целевой query
   каждого связанного репозитория, затем точные node/neighbors и исходники.
   При сбое сохрани typed fallback до scoped чтения.
6. Построй exact `source_behavior_map`: UI entry → handler/store → request →
   persistence → hydration/render → error/recovery. Graphify не заменяет exact Git diff;
   отсутствие ребра графа не доказывает отсутствие зависимости.
7. Сформируй `risk_fingerprint` и примени methodology retrieval из
   `$slider-test-design` и его `references/methodology-knowledge-contract.md`:
   выполни один объединённый запрос Graphify-first; второй запрос допустим при явном
   `methodology_gap`.
8. Не запускай обслуживание индексов сверх маршрута `graphify-first`.
   Обслуживание индексов не является QA gate.
9. Через `$slider-test-design` и его
   `references/test-pyramid-layer-contract.md` свяжи requirement/risk →
   scenario → layer-specific case → observable oracle. Один scenario может
   требовать несколько слоёв, но каждый case имеет ровно один
   `primary_layer`; `manual` фиксируй как execution, не как слой.
   Для каждого функционала обязательны позитивные и негативные проверки, а
   доменный набор включает классы эквивалентности, граничные значения,
   сверхбольшие и сверхмалые значения; комбинации сокращай попарным
   тестированием (pairwise), а не декартовым произведением. Отсутствие
   негативной проверки фиксируй как gap с причиной. Для полей ввода обязательны
    негативные проверки валидации, верификации вводимых данных и санитизации,
    включая инъекции (XSS, SQL, шаблонные) на реальной пользовательской границе.
    Все проверки, включая подтверждённый дефект и визуальную часть, получают
    постоянный исполняемый pytest node; manual execution — промежуточный способ
    получения runtime evidence, а не финальный статус.
10. Для каждого переиспользуемого legacy case выполни независимую аттестацию:
    проверь актуальную применимость, provenance требования, воспроизводимость
    действий, наблюдаемый oracle, test data и отсутствие неразрешённого
    конфликта с source/runtime evidence. Только после этого присвой
    `DESIGNER_CONFIRMED_ACCEPTED`; имя файла, прежний approval или наличие в
    `slider-qa-docs` сами по себе доверия не создают.
11. Для каждого кейса классифицируй `automation_candidate`: он фиксирует форму и
    слой постоянного pytest node, а не право отказа от автоматизации.
    Исполняемый pytest node создавай только в разрешённом testing; план или
    trace не являются выполненным node.
12. Создай provisional revision `1`, manifest и cases; вычисли
    `candidate_hash`.
13. Только внутри разрешённого testing выполни `$slider-runtime-characterization` для всех
    automation candidates. Выбери layer-appropriate probe: `unit`, `api`,
    `component`, `ui` или `e2e`. UI/E2E выполняй через Playwright и пассивный
    CDP. Если публичного исполняемого seam нет, зафиксируй `TESTABILITY_GAP`,
    блокирующий приёмку; не копируй product algorithm в probe и не закрывай кейс
    как manual-only без явного решения пользователя с владельцем и trigger.
14. После разрешённого выполнения свяжи каждый pytest node, actual observation и terminal classification с
    case/model row. Проанализируй результат по selected methodology cards,
    technique и coverage criteria, уже полученным на шаге 7; второй retrieval
    не выполняй, кроме доказанного `methodology_gap`. Отдельно сопоставь actual
    с product acceptance criteria и их provenance. Наблюдение уточняет design,
    но не становится product oracle.
    Если observation требует содержательного изменения кейса, увеличь revision,
    пересчитай hash и повторно выполни только затронутые nodes.
15. Верни предварительный `USER_REVIEW` с явными runtime gaps, когда готовые строки модели имеют
   воспроизводимые действия, наблюдаемые expected results, а каждый
     автоматизируемый кейс — исполненный node, доказанный `TESTABILITY_GAP`
     либо явное ожидание разрешённого testing. Непроверенное не становится PASS.

Если ожидаемое поведение или актуальный source context не доказаны, используй
`REQUIREMENTS_BLOCKED` или `SOURCE_CONTEXT_BLOCKED`. Независимые готовые кейсы
можно сохранить, но unknown нельзя выдавать за expected result.

### `revise`

1. Проверь task ID, текущие `candidate_revision` и `candidate_hash`.
2. Свяжи каждое замечание с case и model row.
3. Измени только затронутые кейсы и зависимости модели.
4. Увеличь revision, пересчитай hash и инвалидируй прежний approval.
5. Верни delta: `changed_cases`, `added_cases`, `removed_cases`, изменение
   coverage и remaining unknowns.

Task-specific feedback остаётся в candidate и не переносится в постоянную
документацию.

### `publish`

1. Принимай design approval только как точное
   `APPROVE DESIGN <Bitrix ID>`.
2. Свяжи approval с последними показанными revision и hash. Stale approval
   отклони как `STALE_DESIGN_APPROVAL`.
3. Без отдельного product acceptance верни
   `APPROVED_PENDING_PUBLICATION`.
4. При обоих human gates подготовь только task-neutral delta для
   `slider-qa-docs`: manual cases, test data, traceability и coverage/gaps.
5. Проверь ownership/freshness, целевые docs и обратные ссылки.
6. Удали candidate только после доказанной публикации. Недоступный целевой
   репозиторий или gate даёт `PUBLICATION_BLOCKED`.

Design approval не является product acceptance и не создаёт product
`PASS|FAIL`.

## Learning

Task-specific correction остаётся в candidate. Reusable observation передай в
`$skill-review-loop` как task-neutral правило с validation scenario. Skills и
prompts автоматически не изменяй.

## Terminal output

```yaml
design_flow:
  task_id:
  action:
  change_analysis_basis:
    bitrix_context:
    linked_sources:
    expected_result_provenance:
    git_change_inventory:
    attribution:
    source_behavior_map:
    existing_accepted_coverage:
    legacy_revalidation:
      leads_total:
      designer_confirmed: []
      rejected_or_outdated: []
      unresolved: []
  candidate_revision:
  candidate_hash:
  status:
  cases_total:
  coverage:
  pyramid_allocation:
    scenarios: []
    cases_by_layer:
      unit: []
      component: []
      api: []
      ui: []
      e2e: []
    mixed_layer_cases: []
  remaining_unknowns: []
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
    watcher_policy: always-on
    watcher_telemetry:
  changed_cases: []
  runtime_characterization:
    mode: AUTO
    required:
    candidate_revision:
    candidate_hash:
    probes_by_layer:
      unit: []
      component: []
      api: []
      ui: []
      e2e: []
    scenario_nodes_identified:
    scenario_nodes_terminal:
    unclassified_scenarios:
    result_analysis:
      methodology_criteria_applied: []
      coverage_criteria_satisfied: []
      coverage_criteria_unsatisfied: []
      product_acceptance_criteria:
        - criterion:
          provenance:
          expected:
          actual:
          status: MATCH|MISMATCH|UNKNOWN|BLOCKED
      design_decisions: []
      remaining_oracle_gaps: []
    regression_candidates: []
    bug_reproducers: []
    oracle_required: []
    testability_gaps: []
  publication:
    design_approval:
    product_acceptance:
    status:
  learning_observation:
  artifact_cleanup:
```

Каждый selected ID связывай с risk/model row/case, каждый rejected ID — с
причиной. Карточки помогают выбрать технику и критерий покрытия, но expected product result
берётся только из explicit task requirement, accepted product
contract/accepted QA truth либо доказанного независимого invariant/read-back.
Source/current implementation/test/methodology не являются нормативным oracle.
Если oracle не доказан, зависимый case получает `UNKNOWN/BLOCKED`.
Текущий Test Designer может создать accepted truth из legacy case только через
поэлементную независимую аттестацию со статусом
`DESIGNER_CONFIRMED_ACCEPTED`; bulk trust запрещён, а явное решение пользователя
имеет приоритет над такой аттестацией.
`FIGMA_DESIGN` не заменяет business requirement из `BITRIX_REQUIREMENT` или
`YANDEX_WIKI_REQUIREMENT`; конфликт требует отдельного oracle resolution.

Допустимые состояния flow:

```text
DRAFT
USER_REVIEW
CHANGES_REQUESTED
APPROVED
APPROVED_PENDING_PUBLICATION
PUBLISHED
REQUIREMENTS_BLOCKED
SOURCE_CONTEXT_BLOCKED
RUNTIME_CHARACTERIZATION_BLOCKED
PUBLICATION_BLOCKED
REJECTED
```
