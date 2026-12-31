# Флоу тестирования задач Slider AI

Сквозная схема основного маршрута QA-задачи: от карточки Bitrix до доставки
автотестов. Документ не заменяет правила: источник истины — `AGENTS.md`,
`agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md` и промпты этапов.

## Основной маршрут

```mermaid
flowchart TD
    A[Карточка Bitrix<br/>чат, вложения, Figma, Wiki] --> B{Контекст полон?}
    B -- нет --> B1[typed gap / вопрос пользователю]
    B -- да --> C[ветка codex/qa-ID в основном каталоге<br/>+ evidence JSON]
    C --> D{Воспроизводимо локально?}
    D -- да --> E[disposable клон:<br/>кандидат + актуальный stage]
    D -- нет --> F[изолированный olddev-деплой ветки<br/>frontend SHA + backend SHA]
    E --> G[readiness: вход → дашборд →<br/>своя презентация → save → reopen]
    F -- терминальный build receipt --> G
    F -- только ack --> F1[WAITING: сборка не доказана]
    G --> H[целевые проверки: официальный runner<br/>+ ручные/runtime evidence]
    H --> I{Вердикт задачи}
    I -- FAIL/BLOCKED --> I1[отчёт разработчику + checkpoint<br/>ветка active, trigger продолжения]
    I -- FUNCTIONAL_PASS --> J[MR ветка → stage по формату<br/>assignee Игорь Пугачёв]
    J -- READY_FOR_MERGE --> K[merge выполняет ТОЛЬКО пользователь]
    J -- конфликт --> I1
    K --> L{Сборка stage}
    L -- FAIL --> L1[revert пользователем → автодеплой<br/>предыдущего stage → новый SHA → новый MR]
    L -- PASS --> M[пост-мерж: receipt в карточку →<br/>тег STAGE → стадия «Тестируется»]
    M --> N[stage-regression: правки и смежные пути]
    N -- FAIL --> N1[ветка active + trigger]
    N -- PASS --> O[приёмка пользователем →<br/>доставка тестов в main → удаление ветки]
```

## Состояния карточки

```mermaid
stateDiagram-v2
    [*] --> Ready: задача в работе
    Ready --> Testing: deploy + тесты
    Testing --> Rework: FAIL/BLOCKED
    Rework --> Ready: новый коммит
    Testing --> Merged: MR + merge пользователем
    Merged --> BuildFail: сборка stage упала
    BuildFail --> Reverted: revert пользователем
    Reverted --> Ready: новый SHA ветки
    Merged --> BuildOk: терминальный receipt
    BuildOk --> Testing: receipt + тег STAGE + стадия
    Testing --> Verified: smoke PASS + приёмка
    Verified --> [*]: cleanup
```

## Наблюдения, закреплённые по практике 2026-10-28

| Наблюдение | Следствие для флоу |
| --- | --- |
| Merge в stage выполняет только пользователь | QA-агент готовит MR и описание, merge и revert не выполняет |
| Merge без поста в карточку — не финал | stage-regression стартует после receipt пользователя в чате задачи и стадии «Тестируется»; тег `STAGE` — формальность, его отсутствие фиксируется typed gap, но не блокирует проверку |
| Слитый MR терминален | в `closed` не переводится; при откате выпускается новый MR (!734 → !735) |
| Локальный PASS ≠ stage PASS | сборка stage может упасть после успешной локальной проверки; результаты хранятся раздельно |
| Revert разворачивает предыдущее состояние stage автоматически | отдельная команда деплоя не нужна |
| Маркер `Last hash` может отсутствовать в бандле | версию подтверждает только терминальный build receipt; это ограничение evidence |
| Bitrix для агента read-only | статусы, теги и комментарии публикует пользователь; агент проверяет фактическое состояние |
| Глобальной резервации стенда нет | карточки выполняются по очереди; runtime SHA проверяются до и после волны, drift исключает перенос результатов |
| Передача пакета | FUNCTIONAL_PASS по совокупности результатов; READY_FOR_MERGE после проверки интеграции без конфликтов; итоговый PASS после единого регресса на stage. Дефект — FAIL, внешнее препятствие — BLOCKED |

## Где что описано

- Три этапа, approvals, вердикт — `AGENTS.md`, `skills/slider-qa-loop/SKILL.md`.
- Формат описания MR, assignee, пост-мерж флоу — `docs/slider-ai/mr-description-format.md`.
- Отказ сборки stage и identity — `skills/slider-qa-loop/SKILL.md`
  (раздел «Пост-мерж и отказ сборки stage»).
- Stage-regression и delivery — `agents/slider-ai-qa/skills/slider-qa-loop/references/post-merge-and-build-failure.md`.
- Локальный и Docker-маршруты — `docs/slider-ai/local-stage-regression.md`,
  `docs/slider-ai/sandbox-to-stage.md`.
