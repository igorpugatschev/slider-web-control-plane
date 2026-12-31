# Журнал исполнения и контроль OpenCode

Журнал дополняет task state и telemetry, не заменяет их. Он не меняет verdict,
пользовательскую приёмку, разрешения на деплой или доставку. Локальное хранилище —
ignored `.reports/<scope>/execution-ledger/`; raw log не публикуется автоматически.
Права receipts/log —600, каталога —700. Не передавать секреты в параметры команд.

## Запуск проверки

Controller готовит локальный manifest с отдельным scope задачи, сценарием,
исходниками и снимком стенда. Текстовый ID разрешён для исследований без Bitrix ID.
`deployment_ref` — точный известный снимок; если Git-привязка не доказана, явно
указать `UNKNOWN` и доступный fingerprint. Не выдавать source SHA за runtime SHA.

```json
{
  "task_id": "charts-python",
  "case_id": "column-save-reopen",
  "deployment_ref": "UNKNOWN; artifact-sha256:<фактический-hash>",
  "source_files": ["/absolute/path/test.py", "/absolute/path/helper.py"],
  "session_id": "ses_назначенного_исполнителя"
}
```

Все влияющие на сценарий helpers включаются в `source_files`. Запуск из рабочего
дерева тестов, используя его `.venv` и уже разрешённые runner/параллельность:

```sh
node /absolute/path/control-plane/scripts/qa-execution-ledger.mjs run \
  --ledger /absolute/path/.reports/charts-python/execution-ledger \
  --manifest /absolute/path/.reports/charts-python/column.json -- \
  .venv/bin/python scripts/run_test_layer.py --layer stage_delta -- <точный-selector> -q
```

Wrapper запускает только явно переданную команду без shell. Сохраняются хеши
исходников, лог и terminal receipt. Exit0 не означает продуктовый PASS: состояние
всегда `REVIEW_DUE`. Новый запуск получает отдельный run ID. Повтор одного case
требует в manifest `repeat_reason`: причина, внесённое изменение, ожидаемый
различающий результат. Повторять только затронутые проверки; независимые сценарии
могут выполняться параллельно с изолированными данными и ограничением workers.

## Наблюдение за назначенным исполнителем

В manifest добавить `anchor_message_id` — ID последнего поручения Controller.
Это граница задачи: одного session ID недостаточно. Следующая пользовательская
команда в сессии требует явной перепривязки. `watch` читает только OpenCode API,
не отправляет сообщения, не меняет модель, стенд и разрешения.

```sh
node scripts/qa-execution-ledger.mjs watch \
  --ledger .reports/charts-python/execution-ledger \
  --manifest .reports/charts-python/executor.json
```

Одна команда наблюдает до55секунд и возвращает управление Controller. Пока
исполнитель работает, выполнять независимую разрешённую работу и повторять
наблюдение на границе шага. Не завершать разрешённую очередь только потому,
что OpenCode показывает `running`. `idle` или отдельный `tool.completed` тоже
не являются результатом поручения. Финальный ответ после якоря записывается
как отдельный handoff с `REVIEW_DUE`. Его `HANDOFF_OBSERVATION_ONLY`
означает снимок в момент наблюдения, а не в начале выполненного QA. Если якорь не попал в первые200 сообщений,
observer читает следующие страницы (до10 страниц, общий бюджет20секунд).
При исчерпании бюджета без якоря — `SCOPE_UNKNOWN`, а не догадка.
`observe` делает одну такую проверку.

## Ревью Controller

```sh
node scripts/qa-execution-ledger.mjs status \
  --ledger .reports/charts-python/execution-ledger --task charts-python
node scripts/qa-execution-ledger.mjs review \
  --ledger .reports/charts-python/execution-ledger --task charts-python \
  --run <run-id> --decision ACCEPTED --evidence /absolute/path/review.md \
  --next CONTINUE_AUTHORIZED --next-ref /absolute/path/authorized-queue.md
```

Коды `status` и observer: 3 — `REVIEW_DUE`/изменённые доказательства;
4 — пустой журнал, незавершённое исполнение или неизвестная граница;
5 — `WAIT_USER`; 6 — замечания, необходимое действие Controller или
`CONTINUE_REQUIRED`. Код0 разрешён только после явного `TASK_COMPLETE`
от Controller для проверенного объёма. Это завершение работы с доказательствами,
не продуктовая приёмка. Повторное наблюдение принятого handoff читает сохранённое
решение, не возвращает его в `REVIEW_DUE`.

При ревью укажи `--next CONTINUE_AUTHORIZED|WAIT_USER|TASK_COMPLETE|REVIEW_ONLY`.
Для продолжения/ожидания обязательна `--next-ref` с основанием/следующим действием.
`REVIEW_ONLY` сохраняет необходимость действия Controller и не означает готовность.
Исторические решения сохраняются; последующая проверка того же case определяет
его актуальное действие, но непроверенные receipts и нарушения целостности
остаются открытыми. При одинаковом времени последних запусков одного case
возвращается `ORDER_UNKNOWN` (код6); порядок по UUID не угадывается. Никакие команды продолжения автоматически не отправляются. Ревью
`ACCEPTED` означает принятие пакета доказательств, а не автоматический PASS
продукта или пользовательскую приёмку. `CHANGES_REQUIRED` фиксирует замечания.
В review.md указать сверенные case IDs/логи, ошибки тестов, подтверждённые
дефекты, неизвестные причины и следующее поручение. Сверять каждый claimed PASS
с исходным terminal log; framework PASS/collection не означают product PASS.
Не менять прежнее решение: исправление получает новый run ID и новый review.

Timeout/null status остаются наблюдением. Диагноз «продукт/тест/инструмент/
окружение» требует доказательств; при их отсутствии — «причина не установлена».
После review продолжить разрешённую очередь, сохранить проверенный checkpoint
и выполнить commit/push в разрешённую ветку. Пользовательская пауза сохраняет
приоритет. Потерянный процесс без terminal остаётся `RUNNING_OR_INTERRUPTED`,
а не завершённым: сначала установить его состояние, не запускать дубликат.

Самопроверка harness без продуктового QA:
`node --test scripts/tests/test-qa-execution-ledger.mjs`.
