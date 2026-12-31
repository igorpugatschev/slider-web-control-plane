---
name: slider-runtime-characterization
description: "Исследовать поведение Slider AI исполняемыми unit, component, API, UI или E2E probes; для UI использовать Playwright и пассивный CDP; классифицировать regression candidate, bug reproducer, characterization only или testability gap без product verdict. Используй этот навык, когда нужно исследовать поведение unit/component/API/UI/E2E probes и классифицировать результат без product verdict."
---

# Slider AI Runtime Characterization

## Назначение

Превращать модель тест-дизайна в исполняемую спецификацию текущего поведения.
Probe выбирается по слою: unit, component, API, UI или E2E. Для UI/E2E
Playwright выполняет только пользовательские действия, CDP пассивно наблюдает
runtime, а доказанный product contract задаёт expected result.

Этот flow не назначает `PASS|FAIL` продукту и не публикует тест в
`slider-autotests`. Его результат — проверенный executable candidate либо
честный `TESTABILITY_GAP`.

## Вход и границы

Прочитай модель и permissions текущего snapshot, сохрани результаты probes,
классификацию и gaps по разделу «Контракт QA: вход, работа навыка и выход» в
`docs/slider-ai/slider-autotests/slider-context-storage.md` от корня control-plane.
ACK записи не доказывает выполнение пробы и не назначает product verdict.

Принимать ровно одну задачу и актуальный design candidate:

```yaml
task: <Bitrix ID или URL>
candidate_revision:
candidate_hash:
environment: olddev
deployment_evidence: AUTO
```

- До runtime доказать source SHA/content проверяемого candidate и Graphify freshness.
  Для Редактора подтвердить frontend/backend SHA и их соответствие runtime;
  недоказанная identity блокирует зависимые probes. Bundle marker — один из
  возможных источников evidence, его отсутствие само по себе не blocker.
- Переиспользовать успешный `QA_RUN_PREPARATION` только внутри того же run;
  самостоятельно не обновлять и не индексировать product repos.
- Product source остаётся read-only.
- Физический root `slider-autotests` получать только через
  `scripts/resolve-slider-autotests-path.sh`; framework не изменять.
- Не использовать runtime как нормативный oracle текущей реализации.
- Не сохранять cookies, токены, Authorization, персональные данные и raw
  storage. Raw traces остаются только в ignored `.reports/`.

## Обязательные артефакты

Хранить task-scoped candidate в:

```text
.reports/runtime-characterization/<task-id>/
├── characterization-manifest.yaml
├── test_runtime_characterization.py
└── evidence/
```

Формат определён в
`references/runtime-characterization-contract.md`.

Для каждого `automation_candidate: true` обязателен минимум один исполняемый
pytest node. Unit/API/component probe использует доступный публичный seam;
UI/E2E — Playwright. Псевдокод, trace и ручной список шагов не выполняют это
требование.

## Процесс

Для операций на TanStack Query/Suspensive использовать
[справочник React Query](references/react-query-reference.md): определить
механизм и версию, выбрать применимый раздел, затем проверить гипотезу через
пользовательское действие и независимый read-back. Для задач без query-операций
справочник не загружать; __SLIDER_QA__ — вспомогательное read-only evidence.

1. Проверить task ID, `candidate_revision`, `candidate_hash`, model rows,
   требования, test data, cleanup и provenance expected result.
2. Выделить все автоматизируемые кейсы. Связать каждый с отдельным pytest node
   в `test_runtime_characterization.py` и `probe_kind`, совпадающим с
   `primary_layer`.
3. Проверить source freshness, доступность стенда и readiness тестовых данных.
   Не останавливать runtime из-за отсутствующего, несовпавшего или устаревшего
   deployment marker.
4. Для первой wave выбрать 3–5 наиболее рискованных пользовательских переходов
   и получить первый исполняемый runtime-result не позднее 60 минут от начала
   intake, если нет зафиксированного blocker. Не ждать полного design всего
   task scope.
5. Для unit/API/component определить публичный executable seam, вход,
   наблюдаемый output/contract и cleanup. Запрещено копировать product algorithm
   в QA probe или тестировать private implementation detail.
6. Для UI/E2E составить user-action path: initial state → semantic target →
   action → immediate state → convergence → persistence/read-back → cleanup.
7. Реализовать UI/E2E действия через Playwright locators по role/label/text либо
   проверяемой canvas semantics. Запрещены `.first()`, `.nth()`, XPath,
   `force=True`, DOM mutation и прямой вызов application handlers.
8. Использовать web-first assertions и достижимость действия. Timeout не
   заменяет convergence oracle.
9. Пассивно собрать применимые события Console, Page и Network. Raw CDP
   `Runtime.evaluate` или `page.evaluate()` разрешены только для reviewed
   read-only probe; они не выполняют пользовательское действие.
10. Для durable state проверить save и независимый reload/reopen/read-back.
11. Запустить probe только штатным runner из `slider-autotests`:

```bash
node scripts/run-slider-qa-task-tests.mjs \
  --task <task-id> --owner <codex|opencode> --worktree <task-worktree> \
  --evidence <task-evidence.json> -- .venv/bin/python -m scripts.runtime_probe_runner \
  --probe-file <absolute-path-to-test_runtime_characterization.py> \
  --package-file <package> --envelope-file <envelope> --envelope-sha256 <sha256> \
  --framework-base-sha <sha> --run-identity <id> --task-owner-dir <directory> \
  --receipt-file <new-receipt-path> \
  -- --browser chromium -q
```

12. Выполнить безопасный cleanup в `finally` и независимо проверить его
    результат. Не продолжать с загрязнённой shared fixture.
13. Сопоставить expected и actual по каждому oracle channel. Применить
    selected methodology cards и coverage criteria, переданные Design Flow,
    без повторного retrieval. Отдельно оценить product acceptance criteria с
    provenance. Перед классификацией находки выполнить раздел «Проверка кода перед
    классификацией», затем назначить scenario classification.
14. Передать результат обратно в `$slider-qa-design-flow`; не публиковать и не
    переносить candidate автоматически.

## Проверка кода перед классификацией

После появления симптома проверь точный candidate по `graphify-first`: локальный обработчик,
общие обработчики событий и вызывающий код, момент принятия значения (ввод, Enter,
blur или иной commit), затем сохранение и асинхронное завершение, включая debounce.
Отметь неприменимые звенья с причиной; исходного source gate до runtime недостаточно.
В существующем evidence находки укажи: проверка выполнена / не выполнена, ссылки
на SHA и символы цепочки, вывод и оставшиеся неизвестные. При недоступном source
сохрани точный gap, а не отметку о выполнении; новый этап или отчёт не создавай.
Код объясняет реализацию, но не доказывает согласованность поведения с требованиями:
отдельно сопоставь его с независимым oracle. Неизвестная root cause не отменяет
воспроизведённое нарушение требования; предполагаемый механизм не объявляй доказанным.

## Классификация

```text
EXPECTED == ACTUAL
→ REGRESSION_CANDIDATE

EXPECTED != ACTUAL при доказанном expected
→ BUG_REPRODUCER

EXPECTED == UNKNOWN
→ CHARACTERIZATION_ONLY / ORACLE_REQUIRED

Пользовательский путь невозможно исполнить или наблюдать
→ TESTABILITY_GAP

Стенд недоступен, auth или test data не готовы
→ RUNTIME_BLOCKED
```

`BUG_REPRODUCER` доказывается пользовательским несоответствием. Console,
Network, DOM, CDP и source объясняют симптом, но не заменяют user-visible
oracle. Техническое падение probe получает `PROBE_FAILURE`, а не product bug.

## Готовность результата

Terminal result разрешён, когда:

- все автоматизируемые комплексные кейсы имеют запущенный pytest node либо
  явный `TESTABILITY_GAP`;
- `scenario_nodes_identified == scenario_nodes_terminal`;
- `unclassified_scenarios == 0`;
- у каждого expected result есть provenance либо `ORACLE_REQUIRED`;
- durable state имеет независимый read-back;
- cleanup завершён и проверен;
- evidence очищен от секретов;
- product verdict равен `NOT_ISSUED`.

`RUNTIME_BLOCKED` завершает текущий запуск, но не удовлетворяет обязательный
executable handoff и не разрешает Design Flow перейти в `USER_REVIEW`.

## Выход

```yaml
runtime_characterization:
  task_id:
  candidate_revision:
  candidate_hash:
  environment:
  deployed_runtime_sha: optional-diagnostic
  scenario_nodes_identified:
  scenario_nodes_terminal:
  unclassified_scenarios:
  probes_by_layer:
    unit: []
    component: []
    api: []
    ui: []
    e2e: []
  scenarios:
    - case_id:
      probe_kind: unit|component|api|ui|e2e
      pytest_node:
      expected_provenance:
      expected_behavior:
      actual_behavior:
      user_visible_evidence:
      supporting_evidence:
      persistence_readback:
      cleanup_oracle:
      execution_status:
      classification: REGRESSION_CANDIDATE|BUG_REPRODUCER|CHARACTERIZATION_ONLY|TESTABILITY_GAP|RUNTIME_BLOCKED|PROBE_FAILURE
      methodology_criteria_applied: []
      coverage_criteria_satisfied: []
      coverage_criteria_unsatisfied: []
      product_acceptance_status: MATCH|MISMATCH|UNKNOWN|BLOCKED
      acceptance_provenance:
      design_decision:
  product_verdict: NOT_ISSUED
  design_handoff:
    regression_candidates: []
    bug_reproducers: []
    oracle_required: []
    testability_gaps: []
  artifact_cleanup:
```

## Поддерживающий канал: IndexedDB приложения

Хранилище приложения доступно как evidence без UI: база `SliderFonts`, стор
`UserFonts`, ключ — имя семейства шрифта, значение — `ArrayBuffer`. Чтение и
запись выполняются асинхронно из контекста страницы (`indexedDB.open`).

Приём позволяет детерминированно воспроизвести повреждение состояния (например,
урезать буфер шрифта до 548 байт), перезагрузить страницу и доказать
восстановление по размеру значения. Такой probe подтверждает поведение
сохранения/восстановления независимо от DOM и не требует отладочного UI.

Токены и содержимое пользовательских данных в артефакты не сохранять: фиксировать
только имя ключа, размер и результат наблюдения.
