# Владение навыками и уменьшение активного слоя

Канон: `agents/slider-ai-qa/skills/`; клиентское зеркало: `.agents/skills/`.
Два дерева — один набор навыков. Все решения принадлежат QA process owner;
изменения проверяются manifest/mirror gates, prompt regression и docgraph.
Потребитель общего ядра — `slider-qa-task-full-cycle`; специальные навыки
загружаются только когда их результат нужен текущему scope.

## Равенство клиентов

Общий проектный набор — все 27 канонических навыков и их discovery-зеркала,
включая два security-навыка с сохранённой политикой явного вызова. Codex и
OpenCode используют один набор, а не отдельные клиентские редакции.
Личные `ub-mode` и `personal-model-delegation` остаются вне репозитория;
недостающий вход Codex ссылается на установленный оригинал OpenCode.
Существующие личные адаптеры могут различаться policy/report путями клиента.
Проектные запреты и разрешения имеют приоритет над личными навыками.

Из корня control-plane:

```sh
./.venv/bin/python scripts/sync-agent-client-environment.py --check
./.venv/bin/python scripts/sync-agent-client-environment.py --apply
```

Без `--apply` проверка ничего не записывает. Применение сохраняет посторонние
TOML-поля и модель, не меняет OpenCode или remote credentials. Команды MCP
берутся из существующих project declarations OpenCode; относительные пути
привязываются к тому же checkout. Используются та же `.venv`, закреплённый
Playwright runtime и общий slider-context. После изменения подключений нужна
перезагрузка MCP в клиенте или новая сессия; `runtime_verified: false` означает,
что сравнение конфигов не подтверждает live tools текущего чата.

Сверка не запускает MCP, модели, product runtime,
установку зависимостей, consumer канала или системную автоматизацию.

| Навык | Решение | Потребитель / условие |
|---|---|---|
| slider-qa-loop | KEEP | Coordinator трёх этапов |
| context-engineering | KEEP | Context contract и tool receipts |
| graphify-first | KEEP | Все source-задачи, также вне Slider |
| slider-test-design | KEEP | Risk/scenario/oracle модель |
| slider-qa-design-flow | ON_DEMAND | Только отдельное проектирование кейсов |
| slider-api-testing | ON_DEMAND | Реальные API assertions/fixtures |
| slider-ui-testing | ON_DEMAND | Реальные UI tests |
| browser-runtime-evidence | ON_DEMAND | Браузер и diagnostics reference |
| slider-runtime-characterization | ON_DEMAND | Bounded исследование, без verdict |
| qa-task-completion-validator | KEEP | Completion/verdict/delivery |
| sdet-reverse-engineering-docs | ON_DEMAND | Docs bootstrap, не повторный цикл каждой задачи |
| qa-impact-analysis | ON_DEMAND | Доказанный diff/dependency риск |
| qa-test-coverage-analyzer | ON_DEMAND | Отдельный аудит покрытия |
| qa-bug-hunt | ON_DEMAND | Exploratory discovery по явному scope |
| qa-frontend-scan | ON_DEMAND | Явный scope: заголовки, console audit, ссылки |
| qa-flaky-test-hunter | ON_DEMAND | Доказанная нестабильность |
| qa-adversarial-audit | ON_DEMAND | Явный adversarial scope |
| editor-assets-sdet | ON_DEMAND | Build/source maps редактора |
| figma-design-to-code | ON_DEMAND | Есть релевантный макет |
| document-artifacts | ON_DEMAND | Запрошен docx/xlsx/pptx/pdf |
| qa-agent-memory | ON_DEMAND | Релевантный reusable process lesson |
| skill-review-loop | KEEP | Изменения процесса и ретроспектива |
| karpathy-guidelines | KEEP | Правки исполняемого слоя |
| chrome-devtools-mcp-runner | ARCHIVE | Замена: browser-runtime-evidence + browser-diagnostics |
| qa-devtools-console-js | ARCHIVE | Замена: browser-diagnostics + devtools-js-snippets |

## Архив и восстановление

Архив: `docs/archive/qa-skills/`, status `archived`; владелец — QA process owner.
Он вне skill discovery roots и `slider-ai-agent-layer` context artifact.
Docgraph исключает `docs/archive/`; архив не подключается runtime-промптом.
Доступен только для явного восстановления/сравнения. Активные consumers
переведены на замену до удаления входов. Глобальные плагины не затрагиваются.

Для rollback восстановить canonical skill из Git и manifest/consumer wiring
того же коммита, затем штатный `sync-codex-skill-discovery --write`, gates и
finalizer. Не восстанавливать один SKILL.md без маршрутов и зеркала.
Удаление архива — P10 после пилотов; сейчас запрещено выдавать архивирование
за доказанное отсутствие полезности во всех будущих задачах.
