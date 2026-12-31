---
name: skill-review-loop
description: "Skill Review Loop Slider AI: после 3-5 QA/SDET задач или повторного agent issue улучшать prompts/roles/skills по evidence без self-editing. Используй этот навык, когда после 3-5 задач или повторного agent issue нужно улучшить prompts, roles и skills по evidence."
---

# Skill Review Loop

## Purpose

Improve slider-web-control-plane agent instructions from real task evidence while preserving
human review and validation gates.

## When To Use

- After 3-5 completed QA/SDET tasks.
- When agent behavior repeats a known failure.
- Before changing shared prompts, roles, or skills.
- After a release QA cycle reveals process friction.

## Required Context

1. `docs/slider-ai/slider-autotests/skill-review-loop.md`
2. `docs/slider-ai/slider-autotests/qa/skill-reviews/template.md`
3. `docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`
4. `agents/slider-ai-qa/references/review-checklist.md`
5. `agents/slider-ai-qa/references/knowledge-promotion-contract.md`
6. Recent git log/diff for `slider-web-control-plane` and `slider-autotests`
7. QA process memory:

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python \
  scripts/slider_ai_qa_memory.py context \
  "skill review loop agent behavior" --limit 5
```

Если `/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python` отсутствует, зафиксировать
`VENV BLOCKED`; системный `python`, `python3`, `pip` или `pip3` не использовать.

## Review Rules

- Краткий completion review выполняется без отдельного запроса; оформление
  knowledge_review и knowledge_handoff по необходимости следует после verdict
  и не блокирует продуктовый результат.
- Периодический review после 3–5 задач не заменяет эту ретроспективу.
- Предлагай изменения самостоятельно; применяй их в уже одобренном scope,
  иначе подготовь конкретное предложение для одобрения.
- Every proposed change must cite evidence.
- Каждое наблюдение классифицировать как `methodology_gap`, `process_rule`,
  `environment_local`, `product_specific` или `noise` и сохранить устойчивый
  `recurrence_key`.
- Promotion требует human review, target path и regression evidence; единичный
  случай остаётся кандидатом, кроме явно обоснованного critical override.
- Product-specific truth принадлежит `slider-qa-docs`, локальная особенность
  этого ПК — `ENVIRONMENT.md`; обе категории запрещено обобщать в skill.
- Prefer one-line or one-section instruction fixes over broad rewrites.
- Reject changes that only make the skill sound more impressive.
- Defer if there is not enough evidence.
- Keep `current-summary.md` up to date. It is the user-facing live state for
  optimization requests.
- В `current-summary.md` хранить только открытые и отложенные наблюдения.
  История реализованных или отклонённых решений остаётся в git, а не в
  постоянном dated record.
- Review proposal может временно находиться в `.reports/skill-review/`; после
  переноса решения в active rules и tests удалить его до финального commit.
- Framework-facing изменения в `$SLIDER_AUTOTESTS_ROOT` выполнять в текущей
  разрешённой постоянной ветке, по умолчанию `main`. Не создавать
  branch/worktree автоматически; отдельная branch/worktree допустима только по
  прямому запросу пользователя.

## Точечное улучшение существующего навыка

1. По умолчанию исправляй существующий навык: одну строку или раздел у
   действующего владельца правила. Новый навык предлагай только для отдельной
   повторяемой задачи, которую не покрывают существующие; не создавай его после
   каждого успешного выполнения.
2. Используй реальные шаги, пользовательские исправления, входы/выходы,
   действующие правила и Git diff. Пробелы не заполняй общими советами.
   Неудачные попытки сохраняй как конкретные gotchas, а случайный обход не
   объявляй штатным маршрутом. Product evidence не копируй в универсальное правило.
3. Для каждой инструкции спроси: «Какую ошибку агент совершит без неё?».
   Удали дублирование и текст без влияния на решение. Для хрупких действий
   укажи точную команду; для выбора объясни причину и задай один default.
4. При изменении description опиши «Используй этот скилл, когда…», включая
   неявные триггеры и границы; не более 1024 символов. Ориентир для SKILL.md —
   менее 540 строк (гейт check-codex-skills.js) и 5000 токенов, не цель
   заполнения. Подробности выноси в
   references/ с явным условием чтения. Канон и discovery-зеркало меняй парно.
5. До правки определи проверяемый сценарий и ожидаемый результат. После неё
   проверь не только ответ, но и траекторию: лишние чтения, вызовы и повторы.
   Проверка структуры и наличие evals.json не доказывают выполнение сценария.
   Для заявления об улучшении сравни старую и новую версии на одинаковых входах;
   непройденные поведенческие проверки явно обозначь, не выдавая их за PASS.

Источник подхода: [официальное руководство](https://agentskills.io/skill-creation/best-practices).
Изменение остаётся в согласованном scope и не запускает массовый review или
межмодельные вызовы. Подробный процесс —
`docs/slider-ai/slider-autotests/skill-review-loop.md`.

## Validation Scenarios

Use at least one scenario per accepted change:

- targeted-feature QA keeps process docs in `slider-web-control-plane`;
- MCP finding converts to automated/manual/blocked/rejected state;
- Source discovery следует `graphify-first`: ensure, реальный query, точные
  исходники либо typed scoped fallback без повторного refresh при result-missing;
- QA сохраняет границы отдельно запускаемых этапов context-review, testing и
  stage-regression; verdict не подменяет пользовательскую приёмку и delivery;
- Bitrix24 write actions require explicit human confirmation.

## Output

Верни `Skill Review Proposal`. Если для большого review нужен файл, создавай
его только в ignored `.reports/skill-review/`. После approval перенеси решение
в active prompts/roles/skills/tests, обнови открытые/отложенные пункты в
`current-summary.md` и удали временный record. Всегда заполняй
`artifact_cleanup`.

При разборе процессного наблюдения можно сохранить необязательный receipt
навыка, реально повлиявшего на решение; это не prerequisite verdict:

```yaml
skill_effects:
  - id:
    skill:
    trigger:
    inputs_used: []
    decision_changed:
    added_checks: []
    prevented_issue:
    friction:
    result: useful | neutral | harmful | unknown
```

Не считать полезностью сам факт загрузки навыка. После 3–5 задач агрегировать
receipts вместе с user interventions, false positives, triage duration и
повторными recovery. Task-specific product evidence в универсальный skill или
QA memory не переносить.

Итог review отразить в `knowledge_review` task state по контракту
`agents/slider-ai-qa/references/knowledge-promotion-contract.md`. Реализованное
изменение получает `PROMOTED` только после проверки target и regression gate.
