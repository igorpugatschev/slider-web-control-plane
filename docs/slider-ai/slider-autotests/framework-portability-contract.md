# Контракт переносимости slider-autotests

## Назначение

`slider-autotests` является самостоятельным командным фреймворком. Его
установка и запуск не должны зависеть от Codex, Claude, другого AI-агента,
MCP, локальной структуры каталогов автора или скрытого состояния
его компьютера.

Пользователь с доступом к репозиторию и разрешённым тестовым окружениям должен
уметь вручную развернуть clean clone на другом ПК по одной документированной
последовательности действий.

## Поддерживаемый контур

Минимальный переносимый контур:

- Windows 11 с PowerShell;
- актуальная macOS с POSIX shell;
- Ubuntu LTS или совместимый Linux с POSIX shell;
- Python версии, явно указанной в `pyproject.toml`;
- API collect/smoke без браузера;
- UI collect/smoke с браузером Playwright;
- опциональные Allure, k6 и DB-проверки не блокируют базовый bootstrap, если
  выбранный профиль их не требует.

## Обязательные свойства

### Самостоятельность

- Все runtime-зависимости объявлены в `slider-autotests`.
- В tracked-файлах нет абсолютных путей к `slider-web-control-plane`, домашнему каталогу автора
  или соседним checkout.
- Обычные collect/smoke/regression команды не вызывают AI или MCP.
- Agent-facing инструменты могут помогать анализу, но не входят в обязательный
  путь установки и запуска.

### Структура README

README обязан разделять три самостоятельных этапа. Все действия выполняет
пользователь вручную в терминале; специальный launcher не является
обязательным, если приведены полные команды для поддерживаемой ОС.

#### 1. Подготовка окружения

README содержит:

1. Команду клонирования репозитория и перехода в его корень.
2. Поддерживаемую версию Python и команду её проверки.
3. Создание `.env` из `.env.example`.
4. Описание, где пользователь получает разрешённые значения `.env`, без
   включения секретов в репозиторий.
5. Перечень минимальных переменных для выбранного профиля запуска.

#### 2. Установка зависимостей

README содержит отдельные команды для Windows и POSIX:

1. Создание локального виртуального окружения `.venv`.
2. Активацию окружения либо прямой вызов его Python executable.
3. Установку project dependencies из reviewable dependency snapshot.
4. Установку необходимых Playwright browsers и системных компонентов.
5. Установку опциональных компонентов Allure, k6 и DB drivers только для
   профилей, которым они действительно нужны.

Подготовка ПК, создание `.venv` и установка зависимостей являются задачей
пользователя. Framework обязан предоставить достаточные команды и диагностику
ошибок, но не обязан скрывать эти шаги за автоматическим bootstrap.

### Конфигурация и секреты

- `.env.example` содержит только placeholders и безопасные defaults.
- Секреты вводятся пользователем локально или CI secret store и не выводятся в
  terminal/report.
- Для каждого профиля перечислены обязательные переменные, источник тестовых
  данных, разрешённые мутации и cleanup.
- Отсутствующая обязательная конфигурация завершается понятным preflight
  blocker до product mutation.

### Зависимости

- `pyproject.toml` остаётся декларацией проекта.
- Для воспроизводимой установки существует reviewable lock/constraints
  snapshot с контролируемым способом обновления.
- Clean install не зависит от уже установленных глобальных Python packages.
- Версии Python, Playwright browsers и внешних CLI совместимы между local и CI.

### 3. Запуск тестов

Запуск из терминала через `python -m pytest` является каноническим ручным
интерфейсом. README обязан содержать готовые команды для:

1. Всех тестовых сценариев.
2. Одного test-файла.
3. Одной test-функции по полному pytest node ID.
4. Одного слоя пирамиды.
5. Одного тестируемого функционала.
6. Пересечения слоя и функционала.
7. Выбора окружения без неявного перенаправления из чужого `.env`.

Минимальный формат команд после реализации классификации:

```bash
# Все сценарии
.venv/bin/python -m pytest tests/

# Один файл
.venv/bin/python -m pytest tests/ui/test_editor_shapes.py

# Одна функция
.venv/bin/python -m pytest tests/ui/test_editor_shapes.py::test_shape_creation

# Слой пирамиды
.venv/bin/python -m pytest --pyramid-layer ui

# Функционал
.venv/bin/python -m pytest --component editor-shapes
.venv/bin/python -m pytest --component editor-text

# Слой и функционал одновременно
.venv/bin/python -m pytest --pyramid-layer ui --component editor-shapes
```

README приводит эквивалент с `.venv\\Scripts\\python.exe` для Windows.

## Классификация запуска

Каждый pytest node получает независимые классификации по трём осям:

1. **Слой пирамиды** — ровно одно значение отдельного registry:
   `unit|component|api|ui|e2e`.
2. **Функциональный компонент** — для каждого product node ровно один
   `primary_component` из существующих `config/functional_components.yaml` и
   `config/functional_nodes.yaml`, например `editor-shapes`, `editor-text`,
   `editor-tables`, `editor-media`, `editor-export` или `ai`. Framework nodes
   имеют отдельный `node_kind` и не получают вымышленный product component.
3. **Lifecycle** — существующий ровно один marker
   `prod_regression|stage_delta|known_issues|quarantine`.

Lifecycle marker не является слоем пирамиды. Существующий marker `ui` также не
заменяет явный `primary_layer: ui|e2e`.

Существующий registry функциональных компонентов является единственным
источником истины: создавать параллельные `feature_*` markers запрещено.
Inventory gate требует:

- `unclassified_pyramid_layer: 0`;
- `multiple_primary_layers: 0`;
- `unclassified_product_component: 0`;
- воспроизводимые counts по каждому слою и домену;
- успешный collect для каждой документированной команды selection.

## Acceptance gate

Переносимость получает `VERIFIED`, только если для точного framework SHA есть
clean-clone evidence минимум на Windows, macOS и Linux:

1. Использованы только tracked-файлы репозитория и локально созданный `.env`.
2. AI/Codex/MCP отсутствуют или выключены.
3. Подготовка окружения и установка выполнены только по README.
4. Collect-only и все документированные selection-команды разрешаются.
5. Запуски all/file/function дают ожидаемый pytest selection.
6. Запуски каждого pyramid layer дают непустой применимый subset.
7. `--component editor-shapes` и `--component editor-text` дают непустые
   применимые subsets; другие опубликованные components также проверены.
8. API smoke завершился terminal result.
9. UI smoke установил или нашёл браузер и завершился terminal result.
10. В логах нет секретов и host-specific абсолютных путей.
11. Повторная установка на том же SHA даёт тот же dependency snapshot.

CI одной ОС не заменяет матрицу переносимости. Локальный запуск автора и
успешный agent-driven probe также не являются достаточным evidence.

## Machine-readable результат

```yaml
framework_portability:
  framework_sha:
  status: VERIFIED|BLOCKED|NOT_EVALUATED
  ai_required: false
  codexcli_required: false
  platforms:
    windows:
      environment_preparation:
      dependency_installation:
      collect:
      api_smoke:
      ui_smoke:
    macos:
      environment_preparation:
      dependency_installation:
      collect:
      api_smoke:
      ui_smoke:
    linux:
      environment_preparation:
      dependency_installation:
      collect:
      api_smoke:
      ui_smoke:
  dependency_snapshot:
  selection:
    pyramid_layer_registry:
    functional_component_registry:
    unclassified_pyramid_layer:
    multiple_primary_layers:
    unclassified_product_component:
    all_tests:
    single_file:
    single_function:
    layer_subsets:
    component_subsets:
    combined_subset:
  secrets_scan:
  host_path_scan:
  blockers: []
```

`BLOCKED` не разрешает объявлять framework готовым к передаче команде, даже
если отдельные тесты успешно запускаются на компьютере автора.
