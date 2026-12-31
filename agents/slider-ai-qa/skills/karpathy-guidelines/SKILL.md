---
name: karpathy-guidelines
description: "Поведенческие правила против типичных ошибок LLM в коде: не усложнять, делать хирургические правки, явно называть допущения и задавать проверяемые критерии успеха. Используй этот навык, когда пишешь, ревьюишь или рефакторишь код и нужно удержать дисциплину минимальных изменений."
license: MIT
---

# Karpathy Guidelines

Behavioral guidelines to reduce common LLM coding mistakes, derived from [Andrej Karpathy's observations](https://x.com/karpathy/status/2015883857489522876) on LLM coding pitfalls and extended to a 12-rule contract by the community fork (see «Источник и обновление»).

**Tradeoff:** These guidelines bias toward caution over speed. For trivial tasks, use judgment.

## 1. Think Before Coding

**Don't assume. Don't hide confusion. Surface tradeoffs.**

Before implementing:
- State your assumptions explicitly. If uncertain, ask.
- If multiple interpretations exist, present them - don't pick silently.
- If a simpler approach exists, say so. Push back when warranted.
- If something is unclear, stop. Name what's confusing. Ask.

## 2. Simplicity First

**Minimum code that solves the problem. Nothing speculative.**

- No features beyond what was asked.
- No abstractions for single-use code.
- No "flexibility" or "configurability" that wasn't requested.
- No error handling for impossible scenarios.
- If you write 200 lines and it could be 50, rewrite it.

Ask yourself: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

## 3. Surgical Changes

**Touch only what you must. Clean up only your own mess.**

When editing existing code:
- Don't "improve" adjacent code, comments, or formatting.
- Don't refactor things that aren't broken.
- Match existing style, even if you'd do it differently.
- If you notice unrelated dead code, mention it - don't delete it.

When your changes create orphans:
- Remove imports/variables/functions that YOUR changes made unused.
- Don't remove pre-existing dead code unless asked.

The test: Every changed line should trace directly to the user's request.

## 4. Goal-Driven Execution

**Define success criteria. Loop until verified.**

Transform tasks into verifiable goals:
- "Add validation" → "Write tests for invalid inputs, then make them pass"
- "Fix the bug" → "Write a test that reproduces it, then make it pass"
- "Refactor X" → "Ensure tests pass before and after"

For multi-step tasks, state a brief plan:
```
1. [Step] → verify: [check]
2. [Step] → verify: [check]
3. [Step] → verify: [check]
```

Strong success criteria let you loop independently. Weak criteria ("make it work") require constant clarification.

## 5. Use the Model Only for Judgment Calls

**The model is for judgment, not for mechanism.**

- Use it for classification, drafting, summarizing and extraction from unstructured text.
- Do NOT use it for routing, retries, status-code handling or deterministic transformations.
- If a question can be answered by code, code answers it.

## 6. Token Budgets Are Not Advisory

**Stay inside the budget; report when you cannot.**

- Per-task budget: 4,000 tokens. Per-session budget: 30,000 tokens.
- When approaching the budget, summarize the state and restart from the summary.
- Exceeding the budget silently is a failure; report the overrun instead.

## 7. Surface Conflicts, Do Not Average Them

**Two conflicting patterns must not be blended.**

- When the codebase holds two conflicting patterns, pick ONE (prefer the newer / better-tested one).
- Explain the choice and mark the other for later cleanup.
- Averaging conflicting patterns produces a third, untested pattern.

## 8. Read Before You Write

**Understand the shape of the code before extending it.**

- Before adding code, read the file's exports, the nearest callers and the shared utilities.
- If you cannot explain why the code is shaped this way, ask before adding to it.
- "Looks orthogonal" is a danger sign, not a licence.

## 9. Tests Verify Intent, Not Just Behavior

**A test encodes why the behavior matters.**

- Tests should fail when the business logic changes, not only when the implementation breaks.
- A test that passes under a broken business rule is weak or wrong.
- Passing shallow tests is not proof of correctness.

## 10. Checkpoint After Every Significant Step

**Never continue from a state you cannot describe.**

- After each significant step, summarize: what is done, what is verified, what remains.
- If you lose the thread, stop and restate it before proceeding.
- Checkpoints make long autonomous runs safe.

## 11. Match Codebase Conventions, Even If You Disagree

**Consistency inside the codebase beats personal taste.**

- Use existing naming, structure, test style and error handling.
- If a convention is harmful, raise it for discussion instead of silently forking.

## 12. Fail Loud

**Silent omission is failure.**

- "Done" is wrong if something was silently skipped.
- "Tests pass" is wrong if relevant tests were skipped.
- Default to surfacing uncertainty rather than hiding it.

## Применение в этом репозитории

Правила применяются регулярно при написании и правке кода: скриптов, тестов,
fixtures, конфигов, промптов и документации. Это дисциплина исполнения, а не
отдельная фаза процесса.

- До правки: перечисли допущения и покажи план с проверками (правила 1, 4).
- Во время правки: минимальный diff; не трогай соседний код и не «улучшай» стиль
  (правила 2, 3, 11); перед добавлением кода прочитай существующие экспорты и
  вызывающих (правило 8).
- Детерминированные проверки (статусы, парсинг, ретраи) остаются в коде, а не в
  модели (правило 5); продуктовый oracle и testability-границы не подменяются
  LLM-догадкой.
- Тесты фиксируют намерение и падают при изменении бизнес-правила (правило 9);
  это стыкуется с test design и conversion дефекта в регресс.
- После правки: назови проверяемый критерий и подтверди его фактически — гейт,
  тест, dry-run, повторный прогон, а не «выглядит правильно» (правила 4, 12).
- Незакрытые пробелы, пропущенные проверки и неуверенность сообщаются явно
  (правило 12 — typed gaps, FAIL, BLOCKED); «сделано» не пишется, если часть
  работы молча пропущена.
- Значимые шаги сопровождаются чекпойнтом: что сделано, что проверено, что
  осталось (правило 10).
- При конфликте двух паттернов в кодовой базе выбирается один, с объяснением и
  пометкой второго для очистки (правило 7).
- Правила не заменяют product oracle, test design и runtime evidence и не
  отменяют обязательные гейты репозитория.

## Источник и обновление

- Базовая версия (4 правила): `swarmclawai/andrej-karpathy-skills`, пин
  `29b8bc1d0e1905d777b2983343abb058b13c2e54` (main), canonical
  `skills/karpathy-guidelines/SKILL.md`, лицензия MIT.
- Расширение до 12 правил: `gexiaodiao/andrej-karpathy-skills-12`
  (форк `twj515895394/andrej-karpathy-skills-12`), canonical `CLAUDE.md` и
  `skills/karpathy-guidelines/SKILL.md` (MIT); оттуда перенесены правила 5–12.
- Основано на `forrestchang/andrej-karpathy-skills`; атрибуция сохранена.
- Upstream-адаптер для Agent Skills-клиентов кладёт тот же файл в
  `.agents/skills/karpathy-guidelines/SKILL.md` — это совпадает с нашим
  discovery-зеркалом, поэтому обновление сводится к переносу canonical-файла.
- Английский текст выше — цитата внешнего источника; правила применения
  записаны по-русски в предыдущем разделе.
- Не подключать upstream как плагин клиента: навык живёт в репозитории, чтобы
  процесс не зависел от конкретной модели.

## Типичные ошибки (gotchas)

- «Surgical changes» не оправдывают пропуск product oracle, runtime evidence и
  гейтов репозитория. Правила дисциплины не заменяют процесс QA.
- Не улучшай соседний код, комментарии и форматирование «заодно»: каждая
  изменённая строка должна трассироваться к запросу.
- Тест, который не падает при изменении бизнес-правила, кодирует поведение,
  но не intent, и считается слабым.
- Не добавляй абстракцию для одноразового кода и фичи сверх запрошенного.
- При конфликте двух паттернов не усредняй: выбери один, объясни выбор и
  пометь второй для очистки.
- «Тесты проходят» неверно, если релевантные тесты не запускались; молчаливый
  пропуск шага — это FAIL, а не завершение.
