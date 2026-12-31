# Skill Review Loop для Slider AI QA

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

## Назначение

Skill Review Loop улучшает Codex skills, prompts и roles на основе реальных
QA/SDET задач. Это ручной review-процесс, а не самоизменение агента.

Loop работает постоянно внутри `/Volumes/SliderCS/slider/slider-web-control-plane`: каждая значимая
QA/SDET задача может добавить наблюдение о работе агента, но полное изменение
skills/prompts/roles выполняется только через review proposal и явное решение.

Текущая витрина наблюдений и backlog оптимизаций хранится в
`docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`. Пользователь
может открыть её в любой момент и запросить правки/доработки agent layer на
основе накопленного summary.

## Когда запускать

Постоянно наблюдать в каждой значимой QA/SDET задаче:

- где агенту не хватило контекста;
- где инструкция сработала хорошо;
- где возник drift между prompt, role, skill и policy;
- где были лишние tool calls, reindex, чтение файлов или повторы;
- где verification/evidence были неполными.

Полный Skill Review запускать после каждых 3-5 значимых QA задач или раньше,
если повторилась одна из проблем:

- агент записал артефакт не в тот workspace;
- пропустил context gate по `graphify-first`;
- назвал MCP-находку покрытием без conversion;
- запустил тяжёлый reindex без причины;
- не отделил product defect от environment limitation;
- дал итог без evidence или verification commands.

## Постоянный режим наблюдения

В финале каждой нетривиальной QA/SDET задачи агент должен коротко оценить,
нужно ли добавлять наблюдение в будущий Skill Review:

```text
skill_review_observation:
  needed: yes | no
  reason:
  evidence:
  candidate_owner: prompt | role | skill | policy | memory | none
```

Если `needed: yes`, открытое или отложенное наблюдение фиксируется в
`docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`. Для пакетного
review допустим временный proposal в `.reports/skill-review/`. После решения
accepted change переносится в active prompt/skill/role/tests, proposal
удаляется, а реализованная/отклонённая история остаётся в git. Отдельный dated
record в tracked docs не создаётся.

## Источники evidence

- git commits и diffs в `/Volumes/SliderCS/slider/slider-web-control-plane`;
- git commits и diffs в `$SLIDER_AUTOTESTS_ROOT`;
- временные QA summaries и `.reports` до завершения review;
- task-neutral QA memory через `./.venv/bin/python scripts/slider_ai_qa_memory.py context "skill review loop" --limit 3`;
- Graphify receipts и точные исходники по `graphify-first`, либо явно записанный scoped fallback;
- финальные ответы Codex, если они содержат команды и результаты.
- `docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`.
- Перед изменением prompts/skills/roles прогонять
  `docs/slider-ai/slider-autotests/qa/agent-prompt-regression-checklist.md`.

## Обязательный формат решения

```text
problem:
evidence:
current_instruction:
proposed_change:
validation_scenario:
risk:
decision: accept | reject | defer
```

## Правила принятия изменений

- `accept` только если есть evidence и validation scenario.
- `reject` если проблема единичная, не воспроизводится или правка сделает skill
  слишком общим.
- `defer` если нужен ещё один реальный кейс.
- Один accepted change должен менять минимальный набор файлов. По умолчанию
  улучшать существующий навык, а не создавать новый после каждой задачи.
  Рабочий маршрут, gotchas, компактность и различение структурной проверки и
  реального поведенческого сравнения заданы в разделе
  [«Точечное улучшение существующего навыка»](../../../agents/slider-ai-qa/skills/skill-review-loop/SKILL.md#точечное-улучшение-существующего-навыка).
- Наблюдения без повторяемости или высокого риска копить до batch review, а не
  превращать сразу в правки.
- `current-summary.md` обновлять маленьким patch: хранить только open/deferred
  observation и backlog. Реализованные/отклонённые строки удалять после
  проверки active rule; их история остаётся в git.

## Запрещено

- Автоматически переписывать skills без review.
- Хранить review loop в `slider-autotests`.
- Использовать review как замену QA evidence.
- Менять product source repos.
- Сохранять секреты, JWT, cookies, raw traces или персональные данные.
- Коммитить dated review records и завершённые proposals после переноса решения
  в active rule.

## Verification

Перед коммитом изменений skills/prompts:

```bash
git diff --check
./.venv/bin/python scripts/slider_ai_qa_memory.py \
  context "skill review loop" --limit 3
```

Если изменялись `slider-autotests` docs/tests, дополнительно:

```bash
cd "$SLIDER_AUTOTESTS_ROOT"
./.venv/bin/python -m pytest tests/ui_mcp framework_tests/test_check_secrets.py --collect-only -q
```

Перед source discovery выбери центральный граф и выполни
`node scripts/graphify-workspace.mjs --ensure slider-web-control-plane`, затем
реальный Graphify query и чтение точных файлов по `graphify-first`.
`--ensure` допускает одну штатную recovery stale/missing и recheck; при сбое
запиши typed fallback до scoped чтения. После коммита не запускай отдельную
индексацию ради ритуала: freshness проверяется перед следующим discovery.
Обслуживание индексов не является gate этого review.
