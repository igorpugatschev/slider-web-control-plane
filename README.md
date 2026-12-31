# slider-web-control-plane

> **Публичная портфолио-версия.** Внутренние адреса, учётные данные, имена заказчиков и персональные данные обезличены или удалены. История Git не содержит рабочих коммитов.


Управляющий слой QA/SDET для Slider AI и SliderDiagram: правила работы
агентов, skills, prompts, сбор контекста, инструменты проверки и настройки
локального окружения. Это не продуктовый репозиторий и не фреймворк автотестов.

С инженерной стороны это **инфраструктура ИИ-агентов**: она определяет, как
агент получает контекст, какими графами навигирует по коду и документации, где
хранит состояние задачи, какие evidence и approvals обязан собрать и через какие
gates проходит результат. Продуктовые репозитории остаются read-only, а
принятые знания, исполняемые тесты и временное evidence живут в разных местах.

## С чего начать

1. Прочитайте [AGENTS.md](AGENTS.md): границы записи, разрешения, владение
   изменениями и обязательные проверки.
2. Выберите проект по задаче, а не по текущему каталогу. Контуры Slider AI и
   SliderDiagram независимы; общие правила не расширяют их права на product source.
3. Для продолжения работы проверьте [PROJECT_STATUS.md](PROJECT_STATUS.md),
   текущие Git SHA, dirty-state и checkpoint активной задачи. Статусный документ
   сам по себе не доказывает свежесть исходников или деплоя.
4. Локальные особенности этого ПК смотрите в [ENVIRONMENT.md](ENVIRONMENT.md),
   правила запуска инструментов — в
   [контракте control-plane](docs/control-plane-launch-contract.md).

### Какой репозиторий за что отвечает

```text
slider-web-control-plane  → процесс агентов, контекст, инструменты и конфиги
slider-autotests          → исполняемые тесты Slider AI и технические инструкции
slider-qa-docs            → принятая командная QA-база Slider AI
product repositories     → read-only источник реализации
```

Физический путь к `slider-autotests` определяет только resolver:

```bash
scripts/resolve-slider-autotests-path.sh
```

Не выбирайте checkout по старому имени или случайно открытому каталогу.
Границы и переходный fallback описаны в
[контракте путей](docs/slider-ai/slider-autotests/compatibility-path.md).

## Архитектура агентной инженерии

Агент здесь — не свободный чат, а исполнитель управляемого процесса: у него есть
роль, границы записи, единое состояние задачи, обязательные доказательства и
человеческие approvals. Модель принимает решения, но процесс, oracle и verdict
не зависят от конкретной модели или клиента.

```mermaid
flowchart LR
    P[Prompt<br/>режим и параметры] --> R[Skill router]
    R --> Q[slider-qa-loop<br/>оркестрация фаз]
    Q --> G[Graphify<br/>графовый контекст]
    G --> S[Точные исходники<br/>и Git diff]
    Q --> T[Единое состояние<br/>задачи v5]
    T --> V[State validator]
    V --> C[Completion validator]
    C --> D[Доставка<br/>finalizer, gates, main-lease]
```

### Слои

| Слой | Где живёт | Что задаёт |
| --- | --- | --- |
| Правила и границы | `AGENTS.md`, вложенный `agents/slider-ai-qa/AGENTS.md` | Границы записи, владение, маршрутизацию проектов, gates |
| Роли | `agents/slider-ai-qa/roles/` | Зону ответственности участника: analyst, tester, ui-tester, reviewer, verifier, documentalist |
| Prompts | `agents/slider-ai-qa/prompts/` | Режим запуска и допустимую последовательность шагов |
| Skills | канон `agents/slider-ai-qa/skills/`, discovery-зеркало `.agents/skills/` | Правила принятия решений на конкретном шаге |
| Маршрутизация | `configs/skills-manifest.json`, `configs/codex-skill-router.directions.json` | Какой skill нужен на каком шаге и в каком режиме |
| Состояние задачи | `agents/slider-ai-qa/references/slider-qa-task-state.md`, `.reports/slider-qa-task-state/<task-id>.json` | State machine, counters, approvals и checkpoint |
| Валидация | `scripts/validate-slider-qa-task-state.mjs` | Запрет несогласованного terminal state |
| Evidence | `.reports/`, execution/evidence ledger | Receipts и ссылки на доказательства вместо параллельных таблиц |
| Телеметрия | `scripts/agent-telemetry-*.mjs`, `tools/agent-telemetry-dashboard` | Измерение эффективности процесса и ретроспективу |
| Доставка | `scripts/finalize-control-plane-change.mjs`, `scripts/deliver-control-plane-change.mjs`, main-lease | Финализацию карт, проверки, commit и push |

Канонический skill и его discovery-зеркало обновляются парно; расхождение —
дефект, а не альтернатива. Клиенты читают skills из `.agents/skills/`.

### Один писатель и адресные роли

Карточку ведёт один Controller (`SINGLE_WRITER`): он отвечает за ветку, state,
gates и итоговый verdict. `context-collector` и независимый Reviewer назначаются
адресно для объёмного intake или спорного oracle и работают read-only. Новые
участники подключаются по риску: analyst, tester, ui-tester, ui-test-author,
documentalist, verifier.

Делегирование возможно только штатными субагентами текущего клиента (native
subagents); прямые API-вызовы других моделей запрещены. Параллельные сессии
работают в общем checkout, не перезаписывая чужой diff, а короткий main-lease
сериализует только доставку. Браузеры и pytest workers одного прогона могут
работать параллельно при изоляции данных.

### Состояние, evidence и approvals

- Product verdict (`PASS`/`FAIL`), human acceptance, delivery и publication —
  разные решения; одно не даёт неявного разрешения на другое.
- Каждый эксперимент получает отдельную классификацию: `MATCH`,
  `PRODUCT_BUG`, `TEST_BUG`, `AUTOMATION_DRIFT`, `TEST_DATA_LIMITATION`,
  `INFRASTRUCTURE`, `ORACLE_GAP`, `TESTABILITY_GAP`.
- Permanent automation требует `automation_approval: IMPLEMENT`, merge/push —
  `delivery_approval`, публикация контракта в `slider-qa-docs` —
  `acceptance_approval`.

## GraphRAG: граф как контекст, исходники как доказательство

Контекст для агента добывается не из «памяти модели» и не из векторной БД:
retrieval идёт по **структурным графам** репозиториев и документации, а
найденное обязательно проверяется по точным исходникам. Это GraphRAG-подход в
инженерном смысле: граф знаний сужает область поиска и объясняет связи, но не
подменяет доказательства.

Основной маршрут — [graphify-first](agents/slider-ai-qa/skills/graphify-first/SKILL.md):

```mermaid
flowchart LR
    Q[Вопрос агента] --> E["--ensure repo<br/>check → refresh → recheck"]
    E --> G[(graph.json<br/>узлы и рёбра)]
    G --> R["query_graph / get_node /<br/>get_neighbors / shortest_path"]
    R --> K[Кандидаты на чтение]
    K --> S[Точные исходники,<br/>Git diff, runtime evidence]
```

```bash
node scripts/graphify-workspace.mjs --ensure slider-web-control-plane
node scripts/graphify-workspace.mjs --ensure slider-autotests
```

`--ensure` сверяет SHA и content fingerprint, при stale/missing делает одну
попытку обновления выбранного графа. Затем выполняется реальный Graphify query,
а выводы проверяются по точным исходникам и Git diff. При недоступном или
неполном графе сначала фиксируется typed fallback, затем выполняется scoped
чтение. Граф не является product oracle и не вычисляет exact diff.

### Как устроен графовый контур

- **Отдельный граф на репозиторий.** Графы хранятся централизованно в
  control-plane, а не в read-only product repos; реестр разделяет `source_root`
  исходников и `project_path` графа. Абсолютные пути не переносятся на другой ПК.
- **Freshness как receipt.** `source_fingerprint` (`sha256-git-visible-v1`) —
  хеш путей и содержимого Git-visible файлов, версии Graphify и исключений
  extractor. Он сверяется до/после сборки и при `--check`; HEAD, размер, mtime и
  Git status свежесть не доказывают.
- **Один писатель индекса.** Refresh одного repo защищён `.refresh.lock`,
  реестр — `registry.json.lock`; второй процесс получает `GRAPHIFY LOCKED` и не
  заменяет receipt владельца.
- **Извлечение с видимыми пробелами.** AST-extractor дополняется адаптером
  bindings (import aliases, `possible_calls` с `confidence: INFERRED`).
  Покрытие входов проверяется как `REPRESENTED` / `EXCLUDED` / `NO_NODE`,
  целостность публикует `extraction-health.json`, а `semantic_completeness`
  остаётся `NOT_PROVEN`.
- **Retrieval без моделей.** Штатный поиск по графу детерминированный: RU/EN
  lexical ranker без embeddings, Ollama и внешних inference API. Качество
  измеряется воспроизводимо: Recall@5, MRR@5, доля корректных отказов
  (`scripts/graphify_search_eval.py`).
- **Межрепозиторная федерация.** Source-overlay строится по проверяемому
  контракту `configs/graphify-http-contract.json` с SHA, fingerprints и
  строковыми доказательствами; он не добавляет рёбра в исходные графы и не
  подтверждает runtime-вызов.

Настройка, ограничения и recovery: [Graphify MCP](docs/graphify-mcp.md).

### Графы самого управляющего слоя

Три артефакта описывают этот репозиторий и генерируются скриптами, а не
редактируются вручную:

- `docs/codemap/` — архитектурная карта модулей с source evidence:
  [HTML](docs/codemap/codemap.html), [JSON](docs/codemap/codemap.json),
  [lock](docs/codemap/codemap.lock).
- `docs/agent-flow-codemap/` — семантический граф skills, prompts, policies и
  gates и доказанных переходов flow.
- `docs/agent-flow-codemap/agent-docgraph.*` — граф Markdown-ссылок
  документации с проверкой битых связей.

Карта содержит не более 20 первичных узлов; недоказанная связь получает статус
`unknown`, а не реконструируется по догадке. После любой правки tracked-файла
карты перегенерирует единый finalizer.

### Знания продукта: qa-knowledge

`qa-knowledge` MCP — read-only advisor над `slider-context`, `slider-qa-docs` и
каталогом `slider-autotests`. Он не хранит копию знаний и не заменяет графовые
и точные источники: возвращает ID, статусы, SHA и указатели на канонические
источники, а цепочки связывают карточку задачи с разделом принятого test case и
конкретной функцией теста в Git. Штатный поиск остаётся лексическим; локальное
сравнение E5 не заменило его. Детали:
[qa-knowledge MCP](docs/slider-ai/qa-knowledge-mcp.md).

### Внешний контекст требований

Требования приходят переносимыми каналами, без обязательного браузера или
привязки к одному клиенту:

```bash
./.venv/bin/python scripts/bitrix-task-read.py <URL-или-ID>
./.venv/bin/python scripts/context_fetch.py fetch <URL>
./.venv/bin/python scripts/bitrix-media-fetch.py --task-id <ID>
```

Bitrix REST — канонический инвентарь карточки и чата; Wiki и Figma читаются
через свои REST-каналы. Медиа проверяются отдельно, недоступный источник
фиксируется как gap. Правила доступа и fallback — в
[матрице каналов](agents/slider-ai-qa/references/intake-channel-matrix.md).

## Slider AI: три отдельно запускаемых этапа

Главная цель — проверять пользовательские сценарии на точном candidate и
накапливать воспроизводимое продуктовое покрытие, а не только зелёные
самопроверки инструментов. Основной процесс —
[slider-qa-loop](agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md).

```text
context-review → handoff с веткой разработчика и точным SHA
                       ↓ отдельное разрешение сборки и подтверждение деплоя
testing        → после deploy PASS / FAIL; deploy error → BLOCKED_DEPLOY
                       ↓ merge выполняет пользователь; подтверждает сборку stage
stage-regression → регресс правок и смежных путей → приёмка → QA-доставка
```

Каждый этап требует отдельного запуска. Команда «тестируй», успешный deploy или
предыдущая приёмка не разрешают автоматически следующий этап, повторную сборку,
product push или merge. Сборка olddev запускается только по явной команде на
конкретные frontend/backend SHA. Вариант по умолчанию — `olddev`; `local` — только
в крайнем случае по отдельному распоряжению. Без подтверждённого подходящего
деплоя — `WAITING_DEPLOY`; ack и timeout не являются terminal build evidence.

В обычном маршруте product source остаётся read-only, ветки разработчиков не
изменяются. Для явно назначенной локальной интеграции и Docker-testing действуют
отдельные [локальный](docs/slider-ai/local-stage-regression.md) и
[Docker → stage](docs/slider-ai/sandbox-to-stage.md) runbook-и; локальный PASS
не заменяет стендовый verdict или приёмку.

### Запуск и результат

- [QA-LAUNCH.md](QA-LAUNCH.md) — короткая шпаргалка трёх этапов.
- [Полный prompt задачи](agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md)
  — параметры запуска и доказательный цикл.
- [Guide запуска](QA-LAUNCH.md) — канонические команды из
  `configs/qa-launch-presets.json`; не копируйте их варианты по другим README.
- [Test design](agents/slider-ai-qa/skills/slider-test-design/SKILL.md) — oracle,
  выбор слоя, достаточность покрытия, изоляция и параллельность.
- [Runtime characterization](agents/slider-ai-qa/prompts/slider-qa-runtime-characterization.md)
  — исследование поведения без product verdict.
- [Task-state v5](agents/slider-ai-qa/references/slider-qa-task-state.md) — состояние,
  receipts и checkpoint задачи.
- [Архитектура агентного тестирования](docs/slider-ai/agent-testing-architecture.md).

Дефолт для Редактора — переносимые UI/E2E-сценарии pytest-playwright, headless.
API выделяется в самостоятельный слой для независимых backend-контрактов,
в остальных случаях служит supporting/read-back проверкой. Внутренние снимки
`__SLIDER_QA__`, CDP и БД помогают диагностике, но не заменяют пользовательские
действия и независимый oracle. Независимые проверки выполняются конкурентно
при доказанной изоляции; смена candidate и зависимые шаги — последовательно.

Карточки Битрикс выполняются по очереди. В основном каталоге `slider-autotests`
для каждой используется ветка `codex/qa-<ID>`. Task-specific pytest агент
запускает только через `scripts/run-slider-qa-task-tests.mjs` после context gate
и сверки SHA. До приёмки ветка сохраняется в GitLab; при возврате в неё вливается
свежий `origin/main`. Принятая QA-база публикуется в `slider-qa-docs/main` только
после приёмки и доставки автотестов в `main`. Product verdict, пользовательская
приёмка и Git-доставка — отдельные факты.

## SliderDiagram

Вход — [nested contract](agents/slider-diagram-autotests/README.md) и
[feature-audit-loop](agents/slider-diagram-autotests/prompts/feature-audit-loop.md).
`chartsAutotests` — writable framework-зона; `sliderChartsMsOffice` и
`sliderChartsCore` — read-only-update-only. Локальные пути и авторизация
хранятся в ignored-профиле. Маршрут Slider AI не применяется автоматически.

## Структура

| Путь | Назначение |
| --- | --- |
| `agents/slider-ai-qa/` | Процесс Slider AI: prompts, roles, references и канонические skills |
| `agents/slider-diagram-autotests/` | Отдельный agent layer SliderDiagram |
| `.agents/skills/` | Discovery-зеркала skills для клиентов; обновляются вместе с каноном |
| `configs/` | Машиночитаемые политики, схемы и конфигурации инструментов |
| `scripts/` | Повторяемые команды подготовки, чтения контекста, проверок и доставки |
| `docs/` | Runbook-и и контракты управляющего слоя, не архив QA-задач |
| `tools/` | Закреплённые runtime-инструменты и их зависимости |
| `qa-agent-methodology/` | Универсальная методологическая база без продуктовых данных |
| `.opencode/plugins/` | Проектные плагины OpenCode |
| `.reports/` | Ignored-контекст, receipts, evidence и checkpoints активной работы |
| `reports/` | Резервный адресный Git-канал писателей, не папка постоянных отчётов |

## Клиенты и локальное окружение

Основной клиент и модель выбираются пользователем. Codex и OpenCode используют
общие проектные правила; наличие конфига MCP не доказывает работоспособность
всего QA-цикла. OpenCode запускается только по явному запросу пользователя,
модель и сессию выбирает пользователь. Прямые API-вызовы других моделей запрещены;
делегирование возможно только штатными субагентами текущего клиента.

- [Политика исполнения](docs/agent-execution-policy.md).
- [Entrypoint OpenCode](QA-LAUNCH.md).
- [Параллельные писатели и владение работой](docs/slider-ai/parallel-writers.md).

Python-команды выполняются только через `.venv` соответствующего репозитория.
Если окружение отсутствует, агент останавливает зависимую работу со статусом
`VENV BLOCKED`, а не использует системный Python. Служебные Python-зависимости
перечислены в [requirements-tools.txt](requirements-tools.txt); Node.js нужен
для управляющих скриптов и генераторов. Корневого build-раннера нет.

Настройка PyCharm воспроизводится скриптом; `.idea/` не коммитится:

```bash
node scripts/setup-pycharm-project.mjs         # показать план
node scripts/setup-pycharm-project.mjs --check # проверить drift
node scripts/setup-pycharm-project.mjs --apply # применить при закрытой IDE
```

Подробности и ограничения: [настройка IDE](docs/pycharm-setup.md).
Секреты проектов хранятся в их локальных `.env`; vault агента — отдельное
хранилище. Значения секретов не входят в Git, документацию или evidence.

## Проверки и доставка управляющего слоя

Команды выполняются из корня. Минимальный smoke gate:

```bash
./scripts/check-agent-layer.sh

# Явная cross-repo сверка трёх QA-control репозиториев
./scripts/check-agent-layer.sh --cross-repo

# Актуальность основной карты
node scripts/check-codemap.js

# При изменении универсальной методологии
npm test --prefix qa-agent-methodology
```

Это проверки инструментов и согласованности документации, не product evidence.
Перед staging обязательно выполните единую финализацию:

```bash
node scripts/finalize-control-plane-change.mjs
git diff --check
```

Она обновляет agent-flow codemap, Markdown docgraph и основную codemap, затем
запускает проверки. После финализации tracked-файлы не правят: при новой правке
повторяют финализацию до `git add`. Hook работает только read-only и ничего
не генерирует. Подключение после clone:

```bash
./scripts/install-git-hooks.sh
```

Параллельные сессии работают в общем checkout `main`, не перезаписывая чужой
diff. Короткий main-lease сериализует только доставку, а не всю работу:

```bash
scripts/qa-orchestrator-lock.sh main-claim <client>
# Проверки, commit и push только собственных согласованных изменений
scripts/qa-orchestrator-lock.sh main-release <client>
```

Правила remote, согласования пересекающихся изменений и подтверждения push —
в [AGENTS.md](AGENTS.md). Глобального QA/deploy-lock нет. Проверенный этап
control-plane завершается commit и push в разрешённую remote-ветку.

## Артефакты и документация

Временные отчёты, контекст, probes и evidence активных задач живут в ignored
`.reports/`, без секретов. Checkpoint обновляется на месте. После приёмки,
доставки автотестов и принятой документации task-specific материалы удаляются
после проверки принадлежности и обратных ссылок; Git уже хранит историю.

- [Жизненный цикл артефактов](docs/codexcli-artifact-lifecycle-policy.md).
- [Владение QA-документацией](docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md).
- [Отчётный evidence contract](docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md).

В README не хранятся результаты старых QA-прогонов и статус конкретного деплоя.
Актуальная работа восстанавливается по checkpoint и receipts, принятые знания —
по `slider-qa-docs`, исполняемое покрытие — по `slider-autotests`.
