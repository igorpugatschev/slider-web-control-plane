# Архитектура агентного тестирования Slider AI

## Назначение

Эта справка объясняет, как агенты в текущем проекте организуют тестирование
Slider AI: от получения требований до продуктового вердикта, автоматизации,
приёмки и публикации знаний.

Документ описывает действующий управляющий контур. Он не заменяет исполняемые
prompts, skills и state-контракты, ссылки на которые приведены в конце.

## Коротко: как устроена система

Агентное тестирование разделено между тремя QA-репозиториями и read-only
продуктовыми репозиториями:

| Контур | Ответственность | Что считается постоянным результатом |
| --- | --- | --- |
| `slider-web-control-plane` | Управление агентами: правила, роли, prompts, skills, state и gates | Воспроизводимый QA-процесс |
| `slider-autotests` | Исполняемые API/UI/security/performance-тесты, fixtures и техническая документация запуска | Task-neutral автопокрытие |
| `slider-qa-docs` | Принятая командная QA-база: test basis, test cases, traceability и gaps | Принятое знание о продукте |
| product repositories | Реализация Slider AI | Read-only source evidence для анализа |
| `.reports/` | Временные task state, probes, traces и receipts | Локальное evidence до переноса результата |

```mermaid
flowchart LR
    CP[slider-web-control-plane<br/>правила и оркестрация]
    PR[Product repositories<br/>read-only source]
    RT[Stage / olddev<br/>runtime under test]
    AT[slider-autotests<br/>исполняемое покрытие]
    QR[.reports/<br/>временное evidence]
    QD[slider-qa-docs<br/>принятое знание]

    CP -->|управляет QA-циклом| RT
    PR -->|объясняет реализацию| CP
    RT -->|observations и read-back| QR
    CP -->|создаёт task-neutral tests| AT
    AT -->|run evidence| QR
    QR -->|после review и acceptance| QD
    AT -->|после merge в main| QD
```

Главный принцип:

```text
требование → white-box → предварительный test design → исследование UI →
уточнение сценариев → автотесты → verdict
```

Реализация, тест или успешный HTTP-ответ сами по себе не задают ожидаемое
поведение. Product oracle берётся из явного требования, принятого контракта или
независимого проверяемого инварианта.

## Функциональная архитектура

### Участники и разделение ответственности

Минимальный состав QA-задачи — один Controller (`SINGLE_WRITER`). Он ведёт
контекст, тестирование и итоговый отчёт. Дополнительные участники назначаются
адресно по [каноническому QA-loop](../../agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md):

- `context-collector` — для объёмного intake; без него контекст и delta-review
  собирает Controller;
- `independent Reviewer` — при спорном oracle или для независимой проверки
  рискованного результата; специальные обязательные checkpoints сохраняются
  по контракту соответствующего scope (например, Figma перед delivery).

При назначении collector и Reviewer являются отдельными участниками и работают
read-only. До verdict требуются `COMPLETE` receipts только назначенных ролей;
отсутствие необязательного участника не блокирует задачу.

| Участник | Что делает | Чего не делает |
| --- | --- | --- |
| `context-collector` | Read-only собирает Bitrix/Wiki/Figma-контекст и передаёт hash-bound handoff | Не запускает product runtime, не пишет тесты, не назначает verdict |
| `Controller` | Ведёт задачу целиком, отвечает за её ветку, state и gates | Не подменяет human acceptance |
| `independent Reviewer` | Проверяет полноту basis, evidence, классификацию и готовность verdict | Не становится вторым writer и не повторяет весь runtime без причины |

Дополнительные роли подключаются по риску:

- `analyst` — требования, source behavior и impact;
- `tester` — API/component/runtime-проверки;
- `ui-tester` — пользовательский UI-сценарий и browser evidence;
- `ui-test-author` — постоянная UI-автоматизация;
- `documentalist` — test cases, test data, traceability и manual gaps;
- `verifier` — опциональная read-only проверка рискованных изменений перед
  merge; product verdict он не назначает.

### Основные режимы

| Режим | Назначение | Результат |
| --- | --- | --- |
| `context-review` | Проверить полноту и непротиворечивость требований до runtime | `READY_FOR_TESTING_AFTER_DEPLOY`, `NEEDS_CLARIFICATION` или `CONTEXT_BLOCKED` |
| `testing` | Полный QA новой задачи на подтверждённом deploy | Product verdict и automation/docs delta |
| `design` | Подготовить и согласовать test design без самостоятельного product runtime | Версионированный candidate |
| `runtime-characterization` | Исследовать фактическое поведение исполняемыми probes | Characterization evidence, но не product verdict |
| `stage-coverage-audit` | Найти пробелы покрытия ранее проверенной задачи | Coverage gaps, не автоматически product bugs |
| `verified-audit` | Проверить принятый контракт на dev | Regression verdict по существующему contract |
| `released-sync` | Синхронизировать доказанный release | Docs/lifecycle sync без QA на production |

`context-review` намеренно отделён от `testing`: готовый контекст не доказывает,
что код развёрнут или что продукт работает.

### Сквозной функциональный поток

```mermaid
flowchart TD
    A[Immutable intake<br/>Bitrix / Wiki / Figma / MR] --> B[Атомизация требований<br/>и проверка oracle]
    B --> C{Контекст достаточен?}
    C -- нет --> C1[NEEDS_CLARIFICATION<br/>или CONTEXT_BLOCKED]
    C -- да --> D[Deploy gate<br/>source SHA = deployed SHA]
    D --> E[QA_RUN_PREPARATION<br/>ветка задачи, Graphify freshness]
    E --> F[Source behavior map<br/>и раннее runtime-наблюдение]
    F --> G[Hypothesis ledger<br/>и risk-based test design]
    G --> H[Контролируемые эксперименты<br/>API / UI / E2E / manual]
    H --> I[Классификация каждого результата]
    I --> J[Task-neutral automation<br/>targeted runs]
    J --> K[Один current aggregate run]
    K --> L[Independent review<br/>и completion gate]
    L --> M[PASS / FAIL]
    M --> N{Human approvals?}
    N -- нет --> N1[Handoff без delivery]
    N -- да --> O[Commit / merge / push<br/>docs sync / cleanup]
```

### Что именно проверяют агенты

Тестовая модель строится от риска, а не от списка уже существующих тестов.
Сценарий размещается на самом дешёвом слое, который наблюдает полный риск:

| Слой | Основной объект проверки |
| --- | --- |
| Unit/component | Изолированная логика и публичный контракт компонента |
| API/integration | Transport, schema, authority, persistence и взаимодействие сервисов |
| UI | Достижимость через реальные пользовательские действия и видимый state |
| E2E | Сквозной бизнес-результат с независимым read-back |
| Manual visual | То, для чего пока нет надёжного machine oracle; причина gap обязательна |

Для persistence действует обязательная вертикаль:

```text
user action → request → saved state → reload/reopen → independent read-back
```

DOM, CDP, Network, API, БД, `__SLIDER_QA__` и внутренние query states являются
поддерживающим evidence. Они объясняют путь, но не заменяют пользовательское
действие и наблюдаемый результат.

### Классификация результата

Каждый эксперимент получает отдельную классификацию:

- `MATCH` — наблюдаемое поведение соответствует доказанному oracle;
- `PRODUCT_BUG` — подтверждённое расхождение продукта;
- `TEST_BUG` — ошибка в тесте;
- `AUTOMATION_DRIFT` — тест больше не отражает актуальный контракт;
- `TEST_DATA_LIMITATION` — недостаточны или недоступны данные;
- `INFRASTRUCTURE` — мешает окружение, deploy или инструментальный канал;
- `ORACLE_GAP` — ожидаемый результат не доказан;
- `TESTABILITY_GAP` — обязательный результат нельзя наблюдать разрешённым
  способом.

Один дефект не завершает задачу: независимые обязательные сценарии продолжают
выполняться. Перед handoff список `remaining_mandatory_scenarios` должен быть
пуст либо содержать точный внешний blocker.

### Verdict, acceptance и delivery — разные решения

```mermaid
flowchart LR
    V[Product verdict<br/>PASS / FAIL] --> A[Human acceptance]
    A --> G[Git delivery approval]
    G --> P[Publication approval]
```

- `PASS` означает, что все обязательные проверки текущего scope завершены,
  новых дефектов нет;
- `FAIL` означает подтверждённый новый дефект, ухудшение или неустранённый
  дефект текущего scope;
Недоступный product oracle или обязательный инструментальный seam сохраняется
как внутренний gap и оставляет задачу `IN_PROGRESS`; итоговым product verdict
он не становится. Task-level technical blocker допустим только для ошибки
deploy или подтверждённого merge conflict с `stage`.

Human acceptance не переписывает фактический verdict. Аналогично product
`PASS` не даёт неявного разрешения на commit, merge, push или публикацию
принятого product contract.

## Техническая архитектура

### Управляющий слой

```mermaid
flowchart TD
    P[Prompt<br/>режим и входные параметры] --> S[Skill router]
    S --> Q[slider-qa-loop<br/>оркестрация фаз]
    Q --> C[context-engineering<br/>контекст и freshness]
    Q --> D[slider-test-design<br/>risk → technique → oracle]
    Q --> X{Исполняемый слой}
    X --> API[slider-api-testing]
    X --> UI[slider-ui-testing]
    Q --> T[Единый task state]
    T --> V[State validator]
    V --> CV[Completion validator]
    CV --> DEL[Delivery и docs sync]
```

Основные технические элементы:

- prompts определяют режим запуска и допустимую последовательность;
- skills содержат специализированные правила принятия решений;
- `configs/skills-manifest.json` и skill router связывают задачу с skills;
- `slider-qa-task-state.md` задаёт единую state machine и approvals;
- `validate-slider-qa-task-state.mjs` запрещает несогласованный terminal state;
- agent-flow codemap проверяет связи policies, prompts, skills и gates;
- `check-agent-layer.sh` проверяет целостность управляющего слоя, но не является
  product evidence.

### Единое состояние задачи

На задачу создаётся один ignored-файл:

```text
.reports/slider-qa-task-state/<task-id>.json
```

Он является источником counters, evidence references, phase transitions,
verdict, acceptance и delivery status:

```text
PREPARING → INTAKING → INTAKE_READY → ORACLE_READY →
FIRST_RUNTIME_EVIDENCE → WAVE_COMPLETE → AGGREGATE_READY →
VERDICT_READY → DELIVERY_READY
```

Параллельные таблицы с другими counters запрещены: иначе разные агенты могут
сформировать разные версии одной и той же QA-реальности.

### Контекст и source intelligence

До source discovery применяется `context_gate_v1`:

1. фиксируются repository и текущий SHA;
2. выполняется Graphify `--ensure <repo>` для source root нужного candidate;
3. проверяются source SHA/content fingerprint и project_path графа;
4. выполняется реальный Graphify query;
5. по найденным ID выбирается get_node/get_neighbors либо shortest_path;
6. exact Git diff, точные исходники и runtime evidence проверяются отдельно.

Маршрут — `graphify-first`. При недоступном или неполном графе typed scoped
fallback фиксируется до discovery. Граф показывает
реализацию и связи, но не является product oracle и не вычисляет exact diff.

### Изоляция исполнения

Для каждой независимо доставляемой задачи `slider-autotests` используются:

- одна ветка `codex/qa-<task-id>` в основном каталоге;
- один Controller-writer;
- выполнение карточек по очереди со сверкой runtime SHA;
- запуск только через `scripts/run-slider-qa-task-tests.mjs`;
- точные source/deployed SHA и evidence receipt.

Внутри одной карточки независимые тесты выполняются конкурентно на подтверждённой
сборке при изоляции данных. Смена candidate и зависимые шаги последовательны.

### Evidence-модель

| Evidence | Что доказывает | Чего не доказывает |
| --- | --- | --- |
| Requirement/accepted contract | Ожидаемое поведение | Фактическую реализацию |
| Graphify/source | Структуру, зависимости и текущую реализацию | Правильность поведения |
| Git/GitLab SHA и diff | Точный состав изменения и attribution | Runtime-результат |
| API/UI/runtime probe | Фактическое наблюдение на конкретном deploy | Полноту всего scope |
| Pytest/Allure aggregate | Результаты выбранного исполняемого покрытия | Human acceptance |
| Reviewer receipt | Независимую проверку evidence и gates | Решение владельца продукта |

Raw traces, видео, screenshots с приватными данными и временные probes живут
только в `.reports/`. В Git переходят очищенное task-neutral покрытие,
управляющие правила и принятое знание.

### Gates безопасности и качества

- Product repositories используются read-only.
- Секреты не попадают в prompts, logs, reports и Git.
- Permanent automation требует `automation_approval: IMPLEMENT`.
- Merge/push требует отдельного `delivery_approval`.
- Current contract в `slider-qa-docs` требует `acceptance_approval`.
- Подтверждённый blocker или product bug получает manual verification package;
  UI-дефект — также минимальное repro-видео, если канал доступен.
- Для известного дефекта permanent test использует typed
  `xfail(strict=True)`, а не безусловный skip.
- Перед завершением выполняются completion validation, ownership sync и
  artifact cleanup.

## Где искать детали

| Вопрос | Канонический источник |
| --- | --- |
| Полный QA-цикл | `agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md` |
| Основной prompt | `agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md` |
| State и approvals | `agents/slider-ai-qa/references/slider-qa-task-state.md` |
| Context/Graphify gate | `agents/slider-ai-qa/skills/context-engineering/SKILL.md` |
| Test design | `agents/slider-ai-qa/skills/slider-test-design/SKILL.md` |
| Финальный QA gate | `agents/slider-ai-qa/skills/qa-task-completion-validator/SKILL.md` |
| Владение документацией | `docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md` |
| Интерактивная карта agent flow | `docs/agent-flow-codemap/agent-flow-codemap.html` |
| Короткие запуски | `QA-LAUNCH.md` |

## Практическая модель чтения статуса

Чтобы понять текущее состояние QA-задачи, проверяйте четыре независимые оси:

| Ось | Пример значения |
| --- | --- |
| Product | `PASS`, `FAIL`, `BLOCKED` |
| Acceptance | `PENDING`, `ACCEPTED` |
| Automation | `none`, `proposed`, `approved`, commit/branch |
| Delivery | `AWAITING_DELIVERY_APPROVAL`, `READY`, `COMPLETE` |

Такой формат не позволяет выдать успешный прогон тестов за принятие продукта,
а принятый продукт — за уже доставленную автоматизацию и документацию.
