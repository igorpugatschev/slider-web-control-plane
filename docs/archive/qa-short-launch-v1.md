# Архив: короткий запуск Slider QA (v1, superseded)

Статус: **архив**. Сохранён по запросу пользователя как справочный материал; не
является действующим контрактом. Актуальный короткий запуск — `docs/qa-short-launch.md`
(Вариант D: context-review → branch-deploy testing → stage-regression).

Ниже — предыдущая версия коротких промтов (testing через merge в stage,
без пер-веткового деплоя).

---

# Короткий запуск Slider QA

Этот документ генерируется из `configs/qa-launch-presets.json`. Канонический
entrypoint: `agents/slider-ai-qa/prompts/slider-qa-testing.md`; полный контракт: `agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md`.

## 1. Сначала контекст

```text
Используй $slider-qa-loop.
tasks: [<Bitrix24 ID или URL>]
mode: context-review
coordination_backend: native-subagents
```

`context-review` не запускает product runtime, автоматизацию или delivery.

## 2. После согласования контекста и deploy

Безопасный запуск без автоматической приёмки и доставки:

```text
Используй $slider-qa-loop.
tasks: [<Bitrix24 ID или URL>]
mode: testing
stage_merge_confirmation: CONFIRMED
stage_deployment_evidence: AUTO
automation_approval: IMPLEMENT
delivery_approval: NONE
acceptance_approval: NONE
runtime_workers: 1
coordination_backend: native-subagents

Продолжи ранее подготовленный контекст задачи.
Проверь изменения требований, комментариев, вложений и макетов;
не повторяй полный intake без изменений.
Выполни QA_RUN_PREPARATION и полный QA-цикл по действующему контракту.
Заверши все обязательные product-сценарии и вынеси итоговый verdict.
```

## 3. Условная приёмка и delivery после PASS

Используй этот вариант только когда заранее разрешены acceptance и полный delivery
после доказанного PASS и всех обязательных gates:

```text
Используй $slider-qa-loop.
tasks: [<Bitrix24 ID или URL>]
mode: testing
stage_merge_confirmation: CONFIRMED
stage_deployment_evidence: AUTO
automation_approval: IMPLEMENT
delivery_approval: ON_PASS
acceptance_approval: ON_PASS
runtime_workers: 1
coordination_backend: native-subagents

Продолжи ранее подготовленный контекст задачи.
Проверь изменения требований, комментариев, вложений и макетов;
не повторяй полный intake без изменений.
Выполни QA_RUN_PREPARATION и полный QA-цикл по действующему контракту.
Заверши все обязательные product-сценарии и вынеси итоговый verdict.
```

При `FAIL`, `BLOCKED` или незавершённом visual/product gate разрешение
`ON_PASS` не действует. Если задача уже смерджена, повторный merge не нужен.
