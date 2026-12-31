# Slider AI QA — агентский слой

Единый модельно-нейтральный agent/operator layer для QA и SDET работы по
Slider AI. Слой не привязан к конкретной модели или клиенту: любую модель,
инициализированную в `slider-web-control-plane`, обслуживают одни и те же
skills, prompts, roles и references. Специфичные настройки клиентов живут в
отдельных точечных каталогах (`.codex/`, `.claude/`) и не содержат процессного
контента.

Слой вынесен из `$SLIDER_AUTOTESTS_ROOT`, чтобы сам проект автотестов
оставался проектом тестового фреймворка. `SLIDER_AUTOTESTS_ROOT` всегда
получай через
`scripts/resolve-slider-autotests-path.sh`.

## Структура

- `skills/` — канонические Slider AI QA/SDET skills (единственный владелец;
  discovery-зеркало для Codex — генерируемый `.agents/skills/`, не владелец);
- `prompts/` — внутренние профили выполнения; активны только
  `slider-qa-task-full-cycle.md`, `slider-qa-branch-deploy-testing.md` и
  `qa-report-generation.md`, остальные справочные по явному вызову;
- `roles/` — справочная библиотека ролей (аналитик, тестировщик,
  документалист, UI, архивариус); не загружаются автоматически;
- `references/` — правила документации, security/runtime
  справочники, матрица intake-каналов;
- `knowledge/` — методологический и reference knowledge (не product oracle);
- `config/` — примеры конфигураций (например, `codex-mcp.example.toml`).

## Канонический entrypoint

Для новой задачи используйте единый сгенерированный guide:
`../../QA-LAUNCH.md`. Он содержит три отдельных пользовательских запуска
`context-review → testing → stage-regression` и отдельный запуск отчётности.
Каждый завершается остановкой; предыдущая команда не разрешает следующий этап автоматически.
Деплой конкретного candidate требует отдельной команды пользователя,
merge в stage выполняет пользователь. Приёмка и доставка имеют
собственные разрешения. Источник guide — `../../configs/qa-launch-presets.json`;
локальные копии примеров здесь не поддерживаются.

Для назначенных пользователем задач доступен дополнительный
[маршрут Docker → stage](../../docs/slider-ai/sandbox-to-stage.md):
`qa-mac` выполняет подготовку, локальное тестирование и автотесты;
на той же ветке тестов проводит stage-regression после
пользовательского merge и подтверждённой сборки. Явная составная команда
может разрешить подготовку и Docker-тестирование вместе. Локальный PASS
не заменяет результат stage или пользовательскую приёмку; контроль деплоев
остаётся у пользователя.

Три запуска задают границы разрешений. Пять внутренних фаз QA-loop описывают
работу внутри этапа testing; пользовательская памятка из пяти шагов включает
операционные действия, в том числе деплой и приёмку. Эти уровни не заменяют
три отдельно запускаемых этапа из канонического
`skills/slider-qa-loop/SKILL.md`.

Подробный регулярный контракт — `prompts/slider-qa-task-full-cycle.md`,
единственная точка входа — `../../QA-LAUNCH.md`;
`prompts/slider-qa-branch-deploy-testing.md` — внутренний профиль testing.
Controller обеспечивает доказательный цикл:

```text
требование → white-box → предварительный test design → исследование UI →
уточнение сценариев → автотесты → verdict
```

Если назначено несколько карточек, один исполнитель ведёт их последовательно,
с отдельными requirements, oracle, evidence и verdict. Следующая карточка
начинается после checkpoint и завершения или остановки предыдущего этапа.

## Специализированные режимы

Design, characterization, pilot, аудиты и прогоны выбираются через
[QA-LAUNCH.md](../../QA-LAUNCH.md). Их prompts описывают внутреннее выполнение,
не создают отдельного входа и не расширяют разрешения.

## Модель покрытия

Широкий baseline renewal не выполняется. Покрытие растёт по задачам: каждая
задача добавляет проверки на своё изменение, уже покрытое становится частью
регресса и прогоняется перед релизом. Молчаливое расхождение новых изменений
со старыми ожиданиями останавливает приёмку.

## Главные правила

- Все вопросы по Slider AI и файлам workspace — сначала Graphify
  (навык `graphify-first`).
- MCP для `slider-autotests` — только по allowlist:
  `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md`.
- Выбор клиента и модели регулирует
  [общая политика](../../docs/agent-execution-policy.md): межмодельное
  делегирование выключено по умолчанию, готовность нового клиента проверяется
  отдельно.
- Skill Review Loop: после каждой значимой задачи фиксируйте observations в
  `docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`;
  полный review — после 3-5 задач или при повторяемом agent behavior issue.
- `$SLIDER_AUTOTESTS_ROOT` — read/write только для QA/SDET docs, тестов,
  fixtures, reports и automation.
- Продуктовые исходники Slider AI — read-only source feed.
- Секреты не хранить в этих файлах; значения ключей не выводить в отчёты.

## Владение результатами

- Product runtime evidence и временные probes: ignored `.reports/`.
- Постоянные task-neutral тесты: `slider-autotests`.
- Принятые требования и тест-кейсы: `slider-qa-docs`.
- Product source repositories: только чтение.

Полный workflow, safety gates и approvals имеют одного владельца:
`skills/slider-qa-loop/SKILL.md`. Entry-point prompts их не дублируют.

## Минимальная проверка

```bash
./scripts/check-agent-layer.sh
```

Она проверяет целостность управляющего слоя и не заменяет продуктовые тесты.
