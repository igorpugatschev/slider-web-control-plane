---
name: sdet-reverse-engineering-docs
description: "Docs-first SDET Slider AI: создавать/обновлять QA docs из Graphify/source/runtime evidence до изменения автотестов. Используй этот навык, когда создаёшь или обновляешь QA-документацию из Graphify/source/runtime evidence до изменения автотестов."
---

# SDET Reverse Engineering Docs

## Назначение

Создаёт и актуализирует QA-базу знаний по модели владения:

```text
slider-qa-docs = актуальная командная QA-база знаний
slider-autotests      = фреймворк автотестов + техническая документация запуска
slider-web-control-plane       = правила и управляющий слой агентов: промпты, роли, навыки и MCP
```

Рабочая командная база находится в `slider-qa-docs/docs/`: сначала test basis,
затем test design, test data, автотесты, traceability и regression. До terminal
verdict результат остаётся во временном ignored `.reports/`. После
`APPROVE`/`ACCEPTED` current contract отражает принятый product snapshot того же SHA;
при `FAIL/BLOCKED` findings/history/gaps переносятся
как non-current без изменения принятого product contract.

Это не архитектурная документация ради документации. Каждый обновлённый раздел
должен помогать автоматизации: объяснять контракт, сценарий, риск, покрытие,
test data или manual gap.

## Источники

Рабочие выводы, evidence и gaps сохраняй в общем slider-context по разделу
«Контракт QA: вход, работа навыка и выход» в
`docs/slider-ai/slider-autotests/slider-context-storage.md` от корня control-plane.
Публикация принятой командной базы остаётся в `slider-qa-docs` после приёмки;
БД хранит представление с repo/SHA/path, а не альтернативный принятый контракт.

1. Graphify — основной канал source intelligence: структура, связи и точки
   чтения (навык `graphify-first`, `node scripts/graphify-workspace.mjs --ensure`).
2. Runtime evidence: API responses, UI/CDP observations, console/network logs,
   Allure/pytest/MCP results.
3. Fallback к файлам исходников, `rg`, `git diff`, точечному чтению — когда граф
   и индекс не дают ответа, устарели или нужен branch-specific точный контекст.

Продуктовые исходники не править и не ревьюить как разработчик. Defects
оформлять как QA evidence/repro/bug report.

## Когда использовать

- `full-release-sdet` result 1: docs-first перед обновлением автотестов.
- Нет актуальной документации по API/UI поведению, но нужно автоматизировать.
- Изменился API/UI contract, test data или пользовательский сценарий.
- Нужно связать docs -> TC -> autotest -> coverage/manual gap.

## Workflow

1. Проверить context bootstrap: AGENTS, QA memory, git status/env,
   Graphify freshness/query receipts по graphify-first.
2. Сформировать evidence map:
   - project/area;
   - endpoint/UI flow;
   - observed behavior;
   - risk/P-priority;
   - current tests/docs;
   - docs gaps and test gaps.
3. До scenario ledger выполнить обязательный diagram gate:
   - найти применимые flow в
     `/Volumes/SliderCS/slider/slider-qa-docs/docs/models/state-machines/catalog.md`
     по functional layer, endpoint, handler и requirement;
   - построить exact source behavior map и зафиксировать его SHA-256;
   - сравнить каждый применимый переход принятой диаграммы с source behavior;
   - при расхождении создать candidate PUML delta только в ignored
     `.reports/state-machines/<flow-id>/`, не публикуя её как accepted;
   - вывести позитивные, негативные, boundary, race, retry, recovery и cleanup
     сценарии из transition branches и связать их со стабильными transition ID;
   - классифицировать все применимые переходы до
     `unclassified_transitions: 0`.
   Одна находка не останавливает проверку остальных применимых переходов.
   Diagram syntax/self-test не является product evidence. Accepted diagram
   обновляется только после явного human product decision.
4. Просканировать релевантные разделы
   `/Volumes/SliderCS/slider/slider-qa-docs/docs/` и определить целевого
   владельца по `docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md`.
   До приёмки готовить delta только во временном `.reports/`.
5. Для каждого обновления указать, как оно влияет на тесты:
   - new/updated API test;
   - new/updated UI test;
   - MCP smoke case;
   - manual-only gap with reason.
6. Заполнить `docs_ownership_sync`: что обновлено в `slider-qa-docs`, что
   осталось technical в `slider-autotests`, что является governance в `slider-web-control-plane`, и
   какие stale docs требуют `needs-refresh`, `legacy-archive` или
   `delete-after-salvage`.
7. Для PASS, PASS_WITH_LIMITATION, FAIL и BLOCKED сформировать
   `qa-knowledge-delta.json`; Task ID разрешён только как provenance.
   Классифицировать все сценарии до `unclassified_scenarios: 0`.
   FAIL/BLOCKED сохраняют findings/history/gaps как non-current; current
   requirement version разрешена только после accepted product decision.
8. Передать `@tester`/`@ui-test-author` готовый test surface и test data.

`$SLIDER_AUTOTESTS_ROOT/docs/` использовать только для технических
framework-facing инструкций: запуск тестов, fixtures/config, UI/MCP runner notes
и короткие ссылки на командную QA-базу. Не возвращать туда
release-readiness, targeted-feature-qa, local memory stores и agent-facing
инструкции.

## Обязательный inventory

- `docs/slider-ai/slider-autotests/README.md`
- `docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md`
- `docs/slider-ai/slider-autotests/mcp-allowlist-policy.md`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/test-basis/`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/test-cases/`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/traceability/`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/models/state-machines/catalog.md`
- `docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md`
- `docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`

## Формат результата

```markdown
## SDET Docs Update

### Источники evidence
- Graphify: source SHA/content, receipts или typed fallback
- Runtime/API/UI evidence: ...
- Fallback files: SKIP or reason

### Обновлённые docs
| File | Status | Reason | Test Impact |
|------|--------|--------|-------------|

### Синхронизация владения docs
| Owner | Action | Paths | Reason |
|-------|--------|-------|--------|

### Test Surface
| Scenario | Priority | Automation Target | Test Data | Manual Gap Reason |
|----------|----------|-------------------|-----------|-------------------|
```

## Verification

- [ ] Source gate соблюдён: есть Graphify receipt и freshness, при обращении к
      Graphify — подтверждена свежесть графа, fallback явно обоснован.
- [ ] Проверены релевантные разделы `slider-qa-docs` и управляющие contracts.
- [ ] Проверен `qa-docs-ownership-policy.md`.
- [ ] Заполнен `docs_ownership_sync` или `SKIP(reason)`.
- [ ] Каждая правка docs связана с test design, coverage или manual gap.
- [ ] Scenario ledger выведен из transition branches; все применимые transition
      ID классифицированы, `unclassified_transitions: 0`.
- [ ] Candidate PUML остаётся в ignored `.reports/`, а accepted diagram не
      обновлялась без явного human product decision.
- [ ] `knowledge_sync` завершён либо содержит доказанный blocker; delta hash
      зафиксирован для любого terminal verdict.
- [ ] Нет предложений правок продуктового source.
- [ ] Перед переходом к автотестам закрыт docs gate: `UPDATED / CURRENT / SKIP(reason)`.

## Обновление QA-вики по функциональности

При публикации применяй раздел «QA-вики: источники и приёмка» в
`docs/slider-ai/slider-autotests/qa-docs-ownership-policy.md` от control-plane.
Внешняя Яндекс Вики аналитика приоритетнее QA-вики; конфликт даёт ORACLE_GAP,
отсутствующий раздел дополняется согласованными требованиями с provenance.
После исследования, testing и приёмки обнови существующую страницу области,
её проверки/traceability/gaps и `slider-qa-docs/docs/onboarding/functionality.md`.
Testing PASS не заменяет stage-regression и приёмку основного маршрута.
FAIL/BLOCKED не становятся принятым поведением; подтверждённые находки — non-current.
