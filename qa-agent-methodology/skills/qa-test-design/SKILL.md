---
name: qa-test-design
description: "Универсальное проектирование и ревью API, UI, component, integration и E2E тестов: выбор техники, построение risk/state/domain model, определение независимого oracle, минимизация комбинаций, размещение по пирамиде и доказательство достаточности покрытия. Использовать для test design, coverage review, regression design и анализа testability в любом проекте."
---

# QA Test Design

Преобразуй требования, наблюдаемое поведение и риски в проверяемую модель до
выбора конкретного фреймворка, node ID или locator.

## Обязательный порядок

1. Зафиксируй test basis: атомарные behaviors, риски, ограничения и неизвестное.
   Сначала свяжи каждое нормативное требование с model row, case либо явным
   gap. Source и runtime подтверждают реализацию, но не заменяют product oracle;
   design baseline задаёт существенное визуальное соответствие без
   pixel-perfect требования.
   При наличии Figma обязательно примени
   `references/figma-visual-oracle.md`: зафиксируй frame/version и матрицу
   `viewport × state × data`, раздели visual, behavior и accessibility oracle,
   веди `figma_evidence_v1` и раздельные counters; semantic coverage не
   засчитывай как visual automation.
2. Получи проектный контекст через доступный source-intelligence канал.
   Прямое чтение используй для exact-content verification или при явно
   зафиксированном fallback.
3. Построй risk fingerprint и выбери 5–8 карточек из
   `references/qa-methodology/cards/` по `risk_tags`, `technique_ids` и
   `coverage_criteria`. При работе непосредственно из checkout репозитория,
   где локальный bundle отсутствует, используй
   `../../knowledge/qa-methodology/cards/`.
4. Выбери минимальную модель: domains/boundaries, decision table,
   state-transition, pairwise, property/metamorphic или scenario model.
5. Для каждой строки укажи наблюдаемый результат, независимый oracle и evidence.
   Source code и существующий тест — implementation evidence, а не нормативный
   expected result.
6. Размести каждый test case ровно на одном primary layer: unit, component,
   integration, API, UI или E2E. Manual — способ выполнения, visual — quality
   dimension, а не слои.
7. Докажи достаточность: перечисли покрытые строки, непокрытые риски, exclusions
   и residual risk. Количество тестов само по себе ничего не доказывает.
8. Для каждого кандидата на автоматизацию оцени повторяемую ценность,
   стабильность публичного seam, машинный oracle, данные/cleanup,
   диагностичность и стоимость поддержки, чтобы выбрать слой и форму node.
   Каждая проверка и подтверждённый дефект получают постоянный автотест;
   manual execution — промежуточный способ получения evidence. Отсутствие
   стабильного seam — `TESTABILITY_GAP`, блокирующий приёмку, а не основание
   для `manual-only`.
9. До runtime раздели design verdict, characterization result и product verdict.

## Fail-closed правила

- Неизвестный expected result маркируй `UNKNOWN` или `ORACLE_REQUIRED`.
- Недостижимый публичный seam маркируй `TESTABILITY_GAP`.
- Не называй observation дефектом без независимого expected result.
- Не компенсируй отсутствие дешёвого слоя большим E2E-сценарием.
- Не закрывать проверку как `manual-only` без явного решения пользователя с владельцем и trigger.
- Не копируй реализацию продукта в тест ради получения seam.

## Ресурсы

- Oracle и evidence: [references/oracle-evidence.md](references/oracle-evidence.md)
- Пирамида: [references/test-pyramid.md](references/test-pyramid.md)
- Модели тест-дизайна: [references/test-design-models.md](references/test-design-models.md)
- Figma visual oracle: [references/figma-visual-oracle.md](references/figma-visual-oracle.md)

Перед выводом сверяй выбранные карточки с `taxonomy.json` и `conflicts.json` в
том же каталоге методологии. Если retrieval не дал подходящей методики,
фиксируй `methodology_gap`, а не подменяй её догадкой.

Если проект подключил локальный каталог
`qa-literature-catalog`, обращайся к нему только для исследования
`methodology_gap` или exact provenance. Обычный выбор делай по компактным
карточкам; полнотекстовый коммерческий корпус не копируется в результаты.

Инструкция для установки и регулярного цикла Codex находится в
`references/codex-installation-and-usage.md`. В исходном checkout используй
fallback `../../docs/codex-installation-and-usage.md`.
