# Промпт регулярной задачи

Адаптирован из ежедневного промпта под Битрикс,
`slider-qa-docs` и два основных клиента. Владелец процесса —
[канонический QA-цикл](../../agents/slider-ai-qa/prompts/slider-qa-task-full-cycle.md),
детали — [контракт](../../agents/slider-ai-qa/references/regular-task-contract.md).
Промпт реализован; operational acceptance требует реальных пилотов P9.

```text
Выполни регулярную QA-задачу Slider: <Bitrix URL/ID>.
Этап: <context-review | testing | stage-regression>.
Исполнитель: текущий Codex либо OpenCode.
Candidate, подтверждённый deploy и approvals: <checkpoint либо явные параметры>.

Используй slider-qa-loop и канонический slider-qa-task-full-cycle.md.
State: schema_version=5, workflow_profile=regular-task-v1.
Соблюдай references/regular-task-contract.md; запускай state validator с --regular.
Собери карточку и весь чат с media, имеющиеся Wiki/Figma; найди релевантное
принятое знание slider-qa-docs, source/dependencies через Graphify-first,
точный MR/diff/SHA и обсуждения через корпоративный GitLab MCP.
Повторно используй unchanged basis, перечитывай delta. По применимости изучи
read-only БД: данные/предусловия, before/after, persistence и побочные эффекты.

Построй risk/scenario/oracle модель, после готовности стенда рано проверь
опасный пользовательский путь. Сначала заверши проверки правки, затем смежный регресс по принятому qa-docs.
Заполни regular_task_v1.regression, reuse_review, oracle_review и execution;
ожидания меняй только по явному изменению требований.
Переиспользуй тесты, реализуй недостающее,
выполни полный разрешённый scope, triage и retest. Находка не останавливает
независимые проверки. Непроверенное не становится PASS.

В context-review найди ветку задачи и её актуальный полный SHA через GitLab,
сохрани candidate и выдай его мне для подтверждения деплоя на стенд.
Деплой — только после моего отдельного подтверждения. После успешного деплоя
я отдельно запускаю testing.

Заверши именно порученный этап. После предусмотренной приёмки и delivery
обнови кейсы/coverage slider-qa-docs, проверь remote SHA, выполни cleanup.
После каждой партии: анализ, ревью, ретроспектива; дефекты процесса исправляй
в разрешённом scope, корректируй остаток плана. Верни краткий product-first
отчёт, gaps, время, docs/delivery состояние и точный resume trigger.
```
