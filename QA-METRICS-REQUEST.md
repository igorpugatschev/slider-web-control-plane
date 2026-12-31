# Запрос метрик и калибровки QA

Готовые короткие промты для регулярного использования. Метрики строятся только
по явным меткам `qa.outcome`: отсутствие метки не равно отрицательной метке.
Правила расчёта и oracle — `docs/agent-telemetry-evaluation.md`.

## Обязательный сбор при запуске QA в OpenCode

Controller выполняет эти шаги без дополнительного промта. Калибровка из раздела 1
запускается только по отдельной команде.

1. На входе из `QA-LAUNCH.md`, до исследования, выполни `--enter-phase` по
   [контракту фаз](docs/agent-telemetry-next.md#границы-qa-фазы). Сохрани ID
   сессии, задачи, фазы и уникальный `qa_run_id` в checkpoint. Если он отличается
   от `evidence.context.run_id`, передавай `SLIDER_TELEMETRY_RUN_ID` с этим ID
   только конкретной команде запуска. Повторы pytest, анализ и исправления
   внутри этапа используют один ID. Новый этап получает новый ID.
2. Сохрани в checkpoint `telemetry_run`, результат, `coverage` и `findings.items`.
   Заверши этап в slider-context перед `--exit-phase`: выход сам запишет
   `qa.receipt`. Проверь `checkpoint_receipt`: ожидается `INSERTED` или
   `ALREADY_RECORDED`. При пробеле запиши receipt по разделу 2. При паузе
   зафиксируй фактический статус вручную до выхода.
3. После stage-regression привяжи метки раздела 3 к исходному **testing**.
   Для ошибок инструментов используй `--target-kind tool_error --target-id <event_id>
   --oracle-kind manual_triage` с доказательством: CONFIRMED — ошибка модели,
   REJECTED — подтверждена другая причина. Не назначай виновника по коду возврата.
4. После выхода проверь `metrics.collection` в `node scripts/agent-telemetry-analyze.mjs --days 7`.
   Сверь задачу, фазу и SHA256 `qa_run_id` с записями; в отчёте укажи статус
   сбора и пробелы. До подтверждения на stage ожидается `PARTIAL`. Отсутствие
   запуска в срезе, усечение или сбой записи обозначь явно. Не меняй verdict,
   не повторяй продуктовые проверки ради метрик.

## 1. Калибровка по завершённым задачам

Скопируйте промт, подставив ID задач (оптимально 5–10 этапов с разными исходами):

```text
Проведи калибровку метрик по задачам [<ID>, ...].
Для каждой завершённой testing-фазы собери testing receipt и метки stage-regression.
Запиши недостающие метки qa.outcome для вердикта и findings, затем запусти
node scripts/agent-telemetry-analyze.mjs --days 7 и сверь metrics с ручным разбором:
TP/FP/TN/FN, precision/recall/F1 с Wilson-интервалом, coverage, конфликты меток,
кейсы FAIL без stage-метки. Каждое расхождение отнеси к причине: ошибка метки,
пробел oracle, несовпадение ID или дефект расчёта. Не меняй verdict и приёмку.
```

## 2. Запись testing receipt

После завершения testing-этапа:

```sh
node scripts/agent-telemetry-qa-receipt.mjs \
  --session <ses_id> --task <ID> --qa-run-id <run_id> --phase testing \
  --receipt <receipt.json> --model <model-id> [--skill slider-qa-loop]
```

В `receipt.json` обязательны `status`, для бинарного решения testing вердикт (`verdict`),
`coverage` с `planned` и `executed` и поштучные
`findings.items` с устойчивыми ID (`id`, `classification`, `severity`).
Если замечаний нет, укажи `findings.items: []`. Тексты и пути не принимаются: только ID, статусы и хэши.
`FUNCTIONAL_PASS` и `READY_FOR_MERGE` записывай без `verdict`. В отчёте покажи
`metrics.phase_statuses` отдельно по фазам. Итоговый `PASS` относится к stage-regression.

## 3. Запись метки oracle-а после stage-regression

Вердикт testing (положительный класс — FAIL):

```sh
node scripts/agent-telemetry-outcome.mjs \
  --task <ID> --qa-run-id <run_id> \
  --target-kind verdict --target-id <run_id> \
  --label CONFIRMED --oracle-kind stage_regression --oracle-ref <источник>
```

Каждый finding:

```sh
node scripts/agent-telemetry-outcome.mjs \
  --task <ID> --qa-run-id <run_id> \
  --target-kind finding --target-id <finding_id> \
  --label CONFIRMED --oracle-kind stage_regression --oracle-ref <источник>
```

Правила: `CONFIRMED` — подтверждён, `REJECTED` — явно отклонён, `UNKNOWN` —
не выяснено. FAIL, исправленный до stage, помечайте по fix/возврату, а не по
stage PASS. `--oracle-ref` сохраняется только как SHA256.

## 4. Получение метрик

```text
Выдай metrics за последние <N> дней через MCP slider-telemetry → telemetry_metrics.
По каждому классу (verdict, finding, tool_error) покажи статус, TP/FP/TN/FN,
precision/recall/F1 с Wilson-интервалом, coverage и конфликты меток.
Если статус INSUFFICIENT_DATA, перечисли, каких меток не хватает,
и не делай выводов о моделях.
```

Эквиваленты без MCP:

```sh
node scripts/agent-telemetry-analyze.mjs --days 7   # раздел metrics
node scripts/agent-telemetry-viewer.mjs              # http://127.0.0.1:4867
```

## 5. Как читать результат

- Порог публикации: 20 размеченных единиц и 5 задач; иначе `INSUFFICIENT_DATA`.
- Единого балла и рейтинга моделей нет: каждая ось и класс отдельно.
- Сравнивать модели допустимо только на одинаковых задаче, candidate и harness.
- Stage-regression не полностью независим, а FAIL-кейсы часто остаются без метки.
- Recall по findings и tool-ошибкам требует полного обхода oracle.
- Конфликтующие метки исключаются; `UNKNOWN` не считается отрицательной меткой.
- Codex не входит в срез analyze (`client='opencode'`), это не ноль ошибок.
