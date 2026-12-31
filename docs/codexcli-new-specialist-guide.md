# Быстрый старт QA/SDET Slider AI

## Назначение

`slider-web-control-plane` управляет прямым QA-процессом. Продуктовые проверки и постоянная
автоматизация находятся в `slider-autotests`, принятые требования и тест-кейсы — в
`slider-qa-docs`.

## Регулярная задача

```text
/goal Используй $slider-qa-loop.

mode: testing
tasks:
- <Bitrix ID или URL>

stage_deployment_evidence:
AUTO

Запусти процесс по каноническому prompt:
agents/slider-ai-qa/prompts/slider-qa-branch-deploy-testing.md
```

Несколько задач указываются одним списком, но выполняются строго
последовательно и каждая получает новый context.

## Рабочий процесс

1. Получить Bitrix description, comments и attachments.
2. Доказать deployment/source identity.
3. Исследовать MR, исходники и developer unit tests.
4. Вывести требования и полный risk-based scenario ledger.
5. Найти существующие task-neutral тесты и gaps.
6. Выполнить API/UI runtime-проверки на olddev.
7. Классифицировать каждое расхождение.
8. Для подтверждённого бага подготовить bug report и manual package.
9. Вернуть product verdict с выполненными сценариями и residual risks.
10. После approval добавить постоянную automation и принятую QA-документацию.

## Границы

- Product repositories — только чтение.
- Task ID — только provenance.
- `slider-autotests` изменяется после `MUTATION_APPROVAL`.
- Merge/push `slider-autotests` выполняется после `MERGE_APPROVAL`.
- `slider-qa-docs` применяется после `ACCEPTANCE_APPROVAL`.
- Self-tests slider-web-control-plane не являются доказательством качества Slider AI.

## Минимальная проверка управляющего слоя

```bash
./scripts/check-agent-layer.sh
```

После изменения `slider-autotests` дополнительно:

```bash
./scripts/check-agent-layer.sh --cross-repo
```

Product verdict всегда основывается на task-relevant тестах `slider-autotests` и
runtime evidence.
