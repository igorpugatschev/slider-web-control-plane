# Контракт продвижения reusable knowledge

## Назначение

Контракт соединяет результат отдельной QA-задачи с улучшением управляющего
слоя. Он не хранит продуктовый oracle и не меняет product verdict.

Цепочка:

    task evidence → knowledge observation → batch review
    → human decision → skill/policy/methodology change → regression gate

## Классификация

| classification | Владелец |
| --- | --- |
| methodology_gap | QA methodology cards и связанные reference |
| process_rule | skill, prompt, validator или AGENTS.md |
| environment_local | ENVIRONMENT.md этого ПК |
| product_specific | slider-qa-docs после product acceptance |
| noise | отклоняется, в permanent knowledge не переносится |

Каждое наблюдение содержит source_refs, устойчивый recurrence_key,
occurrence_count, disposition и human_review. Task ID может оставаться только в
ignored task-state/evidence; permanent process knowledge должно быть
task-neutral.

## Promotion gate

Статусы knowledge_review:

- NOT_REVIEWED — допустим также после VERDICT_READY: review не является продуктовым gate;
- NO_REUSABLE_LESSON — наблюдений для продвижения нет;
- CANDIDATE — наблюдение ждёт batch review;
- DEFERRED — evidence пока недостаточно;
- PROMOTED — изменение принято и защищено regression evidence;
- REJECTED — наблюдение признано шумом или неверной обобщённой гипотезой.

PROMOTED требует:

1. human_review=APPROVED;
2. target_path активного правила;
3. regression_evidence;
4. минимум два независимых появления одного recurrence_key либо явно
   обоснованный critical_override_reason.

Один случай можно сохранить кандидатом, но нельзя автоматически превращать в
общее правило. Product-specific и environment-local знания не продвигаются в
универсальные skills.

## Связь с существующими механизмами

- skill_effects отвечает, как skill повлиял на текущую задачу;
- process_effectiveness измеряет стоимость и автономность выполнения;
- knowledge_review решает, есть ли reusable lesson и кто им владеет;
- skill-review-loop агрегирует 3–5 задач и предлагает изменение;
- qa-agent-memory хранит только reviewed task-neutral process knowledge;
- Git хранит историю реализованных и отклонённых решений;
- current-summary.md содержит только открытую очередь.

Межцикловая очередь хранится в `configs/knowledge-review-ledger.json` и
обновляется командой
`node scripts/sync-knowledge-review-ledger.mjs <task-state.json>`. В ledger
попадают хэш terminal-цикла и task-neutral recurrence keys, но не task ID и не
product oracle. Операция идемпотентна. Повтор одного CANDIDATE либо пять циклов
после последнего review выставляют `review_due: true`; это требует batch review,
но не выполняет promotion автоматически. Task state получает
`knowledge_handoff` с fingerprint обновлённого ledger.

## Минимальный receipt

    knowledge_review:
      status: CANDIDATE
      observations:
        - id: OBS-...
          classification: process_rule
          source_refs: [skill-effect:..., process-metric:...]
          recurrence_key: stable-process-key
          occurrence_count: 1
          disposition: OBSERVE
          human_review: PENDING

В v5 после promotion также обязательны `decision_by: USER`, `decision_source`,
`decision_at` и `approval_ref`. После promotion добавляются target_path и regression_evidence. Временный
proposal удаляется через artifact_cleanup после переноса решения.
