# Координация Slider AI QA в нескольких сеансах

## Назначение

Этот workflow применяется к QA-пилотам и инфраструктурной работе вне карточек
Битрикс. Карточки, включая их доставку, ведутся последовательно по `slider-qa-loop`.
Он применяется вместе с `$slider-qa-loop`: Controller сам выбирает локальное
исполнение или bounded-делегирование по сложности и независимости write-set.

Цель модели — держать несколько независимых ролей занятыми полезной работой,
не смешивать исполнение с приёмкой и не превращать технический blocker одного
сеанса в остановку всего пилота.

## Когда включать

Используйте режим `coordinated-pilot`, если выполняется хотя бы одно условие:

- одновременно затронуты `slider-web-control-plane`, `slider-autotests` и `slider-qa-docs`;
- scope содержит несколько независимых P0/P1 сценариев или длится больше одного
  рабочего сеанса;
- нужны runtime execution и независимый product-evidence arbitration;
- один результат должен пройти author → independent reviewer → Controller;
- требуется реконцилиация накопленного ledger без повторного полного runtime;
- есть несколько готовых пакетов, и простой исполнителя задерживает critical
  path.

Для одной локальной задачи, одного документа или одного безопасного теста
Controller может выполнить работу локально; это не является запретом на
bounded-делегирование, если оно сокращает critical path и сохраняет
author/reviewer separation.

## Роли

| Роль | Ответственность | Не имеет права |
| --- | --- | --- |
| Controller/Coordinator | Scope, очередь, bounded corrections, итоговый arbitration, метрики и stop conditions | Самостоятельно засчитывать собственную реализацию |
| Analyst/Designer | Frozen row oracle, source-derived test design, exact package и ограничения | Выполнять runtime и принимать свой design |
| Runtime/Implementer | Один принятый пакет, точное исполнение, cleanup и sanitized terminal | Расширять oracle, назначать product credit или retry |
| Independent Reviewer/Reconciler | Проверка package/evidence, отделение product от framework, `PASS`/`CHANGES_REQUIRED` | Редактировать проверяемый snapshot |
| Docs/Completion Validator | QA docs, traceability, pyramid/inventory и ownership sync | Подменять product acceptance документационным PASS |

Роли могут переиспользовать долгоживущие сеансы. Для одного артефакта автор и
reviewer всегда разные.

## Несимметричный вердикт

Independent Reviewer может ухудшить вердикт автора, но не улучшить:
`PASS → FAIL/BLOCKED` допустимо, `FAIL/BLOCKED → PASS` запрещено.
В `coordination_plan.reviewer_decision` фиксируются `author_verdict`,
`reviewer_verdict`, `direction` (`same|worse`) и `reason`; ухудшение без
`reason` отклоняется валидатором task-state.

Роли выполняются в выбранном специалистом клиенте по
[политике исполнения](../../../agent-execution-policy.md). Межмодельное
делегирование выключено по умолчанию. В текущем профиле этого ПК сохраняются
Codex-сеансы и субагенты; независимый review не требует другого бренда модели.
Исполнитель без доступа к графу получает hash-bound evidence от Controller;
без него source-bearing задача завершается `BLOCKED_CONTEXT_GATE`.

## Рабочий цикл

```text
CONTROLLER FREEZE
  → PARALLEL READ-ONLY ANALYSIS
  → ONE BOUNDED PACKAGE
  → INDEPENDENT REVIEW
  → RUNTIME OR DOCS EXECUTION
  → SANITIZED TERMINAL
  → CONTROLLER ARBITRATION
  → NEXT READY PACKAGE OR STOP
```

Controller обязан:

1. Зафиксировать denominator, frozen row oracle, разрешённые write boundaries и
   stop conditions.
2. Назначить каждому сеансу одну роль и одну bounded задачу.
3. Держать Runtime занятым первым независимо проверенным пакетом; не запускать
   непроверенный scope только ради устранения простоя.
4. После каждого terminal сначала использовать safe ledger progress:
   reconciliation, independent review, docs sync или materialization.
5. Разрешать не более одной correction для одного технического blocker, если
   correction не изменяет product oracle.
6. Останавливать повторные probes, когда более поздний запуск только усиливает
   harness, locator, cleanup или source identity сверх frozen row oracle.
7. Публиковать изменение метрик только после независимого review.

## Правило product evidence

Строка получает `PRODUCT_EVIDENCE_ACCEPTED`, когда:

1. row и expected result зафиксированы до запуска;
2. выполнено публичное UI/API-действие;
3. наблюдён frozen row-level product oracle;
4. нет более позднего evidence, противоречащего тому же oracle.

Framework, deployment, fixture, sourcemap, permanent automation и cleanup —
отдельные gates. Они не обнуляют завершённый product oracle, если не входят в
expected result строки. Поздний probe отменяет прежний зачёт только при прямом
противоречии тому же frozen oracle.

## Диспетчеризация и простой

- `Runtime idle` — сигнал Controller выдать первый reviewed package.
- Если package отсутствует, Analyst materializes следующий credit-bearing row,
  Reviewer проверяет предыдущий, а Reconciler восстанавливает ledger.
- Нельзя запускать framework/security/docs ветку, если она не блокирует
  ближайший product-credit package.
- Сеанс с завершённой задачей получает следующую bounded роль либо состояние
  `RESOURCE_DEPENDENCY_WAIT` с точной зависимостью.
- Координатор сообщает пользователю только изменение метрики, новый bug,
  correction, blocker или stage transition; неизменный heartbeat не создаёт
  новый scope.

## Независимость и shared checkout

- Один writer на пересекающийся write-set.
- Независимый reviewer работает read-only на frozen hashes.
- Foreign changes перечисляются и исключаются, а не объявляются отсутствующими.
- Staging и commit выполняются path-limited после объединённого attribution
  review.
- Непринятые изменения сохраняются recoverably и не попадают в delivery.

## Stop conditions

Остановить coordinated pilot при первом условии:

- цель достигнута;
- пользователь дал `PAUSE` или `STOP`;
- нужен новый аккаунт, authority или product decision;
- все credit-bearing rows получили terminal disposition;
- дальнейший прогресс возможен только через изменение frozen denominator или
  product oracle.

`READY_NOT_MET` не означает продолжать бесконечно. Controller возвращает
фактическую acceptance, `NOT_EVALUATED`, blockers и честный ceiling.

## Обязательный итог

```text
product_evidence:
  accepted: <n>/<denominator>
  not_evaluated: <n>/<denominator>
  confirmed_bugs: <n>
automation:
  permanent: <n>/<denominator>
docs_ownership_sync:
  slider-qa-docs: updated | blocked | skipped(reason)
  slider-autotests: updated | blocked | skipped(reason)
  slider-web-control-plane: updated | skipped(reason)
artifact_cleanup:
  temporary: removed | retained(reason, remove_after)
delivery:
  commits:
  pushes:
  merges:
```

Нельзя сводить product evidence, permanent automation, docs integrity и
framework readiness в одну метрику.

## Проверка модели

После первых двух следующих coordinated pilots провести Skill Review:

- ни один completed product oracle не обнулён post-oracle blocker;
- Runtime не простаивал при наличии reviewed package;
- author/reviewer separation соблюдён;
- число correction на blocker не превышало установленный budget;
- итоговые метрики воспроизводятся из построчного ledger.
