---
name: qa-task-completion-validator
description: "QA completion validator Slider AI: проверять docs, test cases, automation, run evidence, manual gaps и human gate перед release approval. Используй этот навык, когда проверяешь docs, test cases, automation, run evidence и human gate перед release approval."
---

# QA Task Completion Validator

SDET-gate для проверки, что QA-задача завершена доказуемо: документация
актуализирована, test surface покрыт автотестами где возможно, результаты
прогонов зафиксированы, а manual-only gaps объяснены.

## Когда использовать

- Перед пользовательским `APPROVE/REJECT`
- После обновления docs/test cases/autotests
- После полного регресса API/UI/MCP
- Перед snapshot/memory capture внутри `full-release-sdet`

## Completion review перед финальным ответом

Обязателен без отдельной команды пользователя при успехе, BLOCKED и паузе
нетривиального этапа. Сначала определить применимость gates: context-review,
testing, stage-regression или отдельная control-plane работа. Полный release
aggregate не требуется для целевого stage-regression; считать его непроведённым,
не PASS. Неприменимые gates не расширяют согласованный scope.

- [ ] Для Редактора сверены [выбор и переиспользование](../slider-qa-loop/references/editor-debug.md)
      в `observation_channels`, коде и evidence текущего этапа. Для применимого
      сценария проверены независимый результат и причины замены готового метода.
      При импорте подтверждено фактическое предусловие каждого варианта;
      нормализованные условия, потерявшие проверяемое свойство, учтены как
      пробелы. Для State Diff проверены соседи и обе группы изменений,
      результат в интерфейсе отделён от факта записи на сервере.
      Отсутствие подходящих задач в прошлом не является нарушением.
- [ ] Краткая ретроспектива отделена от product verdict; при необходимости reusable
      lesson сохранён после verdict. Отсутствие knowledge_review не блокирует verdict.
- [ ] Пользователь получит отклонение, причину, действие и target_path/владельца;
      либо честное сообщение об отсутствии новых выводов.
- [ ] Предложения отделены от уже одобренных изменений; отсутствие разрешения
      на правку не задерживает анализ и предложение.
- [ ] При BLOCKED указан trigger, при паузе — active repository/branch и
      незавершённые обязательства; незавершённая задача не названа выполненной.
- [ ] При handoff/compaction переданы текущий этап, ограничения, approvals с
      источником, отозванные разрешения, evidence refs и обязательства.
- [ ] После восстановления они сверены с актуальным AGENTS.md и последними
      командами пользователя; старые approvals не возобновлены автоматически.

Существующие knowledge_review, process_effectiveness, skill_effects и
artifact_cleanup остаются единственными записями; новый журнал не нужен.
Не объявлять все проверки завершёнными по одному только push или pytest PASS.

## 9 областей проверки

### 0. Run isolation и readiness

- [ ] Для задачи создан новый manifest в `.reports/qa-harness/runs/`, его
      `schema_version`, `flow_version` и `payload_sha256` валидны
- [ ] `execution_mode` соответствует mode matrix из JSON Schema; обязательные
      states пройдены, запрещённые не выполнялись
- [ ] `task_id`, source refs, feature area, profiles, product scope и runtime
      identity относятся только к текущей задаче; чужой task context не
      наследовался
- [ ] Resume выполнен только при exact identity/runtime match; расхождение
      заблокировало resume и потребовало новый run без изменения исходного
      manifest
- [ ] `task_id` используется только как provenance/defect metadata, а test
      selection основан на requirement/component/profile/risk/lifecycle layer
- [ ] `adhoc-...` существует только в run-scoped manifest/evidence и отсутствует
      в permanent profile, selector, test data и lifecycle identity
- [ ] Previous chat, foreign `.reports`, archive, candidate и чужой manifest не
      использованы как normative product oracle
- [ ] Runtime identity содержит `.venv`/Python, dependency fingerprints,
      `repository_shas`, account, fixture и product stage/index identity
- [ ] В shadow violations зафиксированы, а `unsafe_blockers` остановили опасное
      продолжение; shadow finding не переписал product verdict
- [ ] Strict не включён без migration PASS, classified collection delta,
      reviewed node migrations, `unknown_failures: 0`, `unsafe_blockers: 0` и
      content-bound approval (`migration_hash`, `pilot_run_ids`,
      `repository_shas`, `approved_by`, `approved_at`)
- [ ] Run дошёл по канонической цепочке до `VERDICT_READY`, затем `DOCS_SYNC`,
      `CLEANUP`, `COMPLETE`; `PASS_PROVISIONAL` не использован как state
- [ ] `execution_result` отделён от `product_interpretation`; окончательный
      `APPROVED/REJECTED` появился только после явного решения человека

### 0. Requirements and code basis

- [ ] Передан current analysis package из `release-task-analysis.md`
- [ ] Зафиксированы `task_description.quality: full|partial|title_only` и
      `test_basis.mode: spec_backed|reverse_engineered|hybrid`
- [ ] Для `title_only` выполнен current source/developer tests/runtime discovery;
      source и unit tests не назначены нормативным oracle
- [ ] Собраны задача, комментарии/решения, связанные MR/commits и принятые QA docs
- [ ] Требования атомизированы, конфликты и superseded решения отмечены
- [ ] Каждое критичное требование связано с алгоритмом/data flow и source evidence
- [ ] Для каждого критичного требования определён наблюдаемый runtime oracle
- [ ] Test scenarios выведены из требований и ветвей алгоритма до просмотра
      готового pytest subset
- [ ] Выполнен adversarial completeness review: negative, boundary,
      state-transition, persistence, migration/compatibility и recovery paths
- [ ] Все проверки функционала и каждый подтверждённый дефект имеют постоянный
      исполняемый pytest node; manual execution не является финальным статусом
- [ ] Для полей ввода есть негативные проверки валидации и верификации ввода,
      инъекций (XSS, SQL, шаблонные) и подтверждения санитизации на пользовательской границе
- [ ] `test_basis_review.result: PASS`; иначе acceptance run и verdict запрещены
- [ ] `failure_summary.unknown = 0`; execution evidence и product interpretation
      классифицированы до verdict

### 1. Knowledge Source

- [ ] Graphify-first выполнен: source SHA/content, query receipts и точное чтение
- [ ] Fallback к исходникам/`rg`/`git diff` явно объяснён, если был
- [ ] Продуктовые исходники не изменялись
- [ ] `qa_control_baseline_check` заполнен: `slider-web-control-plane`, `slider-autotests`,
      `slider-qa-docs`, Git/GitLab/runtime evidence и Graphify source snapshot
      согласованы либо drift явно описан
- [ ] До `ORACLE_READY` есть `knowledge_retrieval_v1`: полный docs SHA,
      artifact/query/receipt, выбранные и отклонённые stable IDs; `NO_MATCH`
      объяснён, `BLOCKED` не выдан за найденный oracle

### 2. Docs First

- [ ] Просканированы релевантные разделы
      `/Volumes/SliderCS/slider/slider-qa-docs/docs/`
- [ ] Обновлены принятые test basis/checklists/test cases/traceability либо
      подготовлена pre-acceptance delta в `.reports/`
- [ ] Управляющие contracts `slider-web-control-plane` менялись только при изменении процесса
- [ ] Документация указывает на test surface, а не живёт отдельно
- [ ] Проверен ownership model:
      `slider-qa-docs = актуальная командная QA-база знаний`,
      `slider-autotests = фреймворк автотестов + техническая документация запуска`,
      `slider-web-control-plane = правила и управляющий слой агентов: промпты, роли, навыки и MCP`
- [ ] Для публикации current contract в `slider-qa-docs` есть
      `APPROVE`/`ACCEPTED`, публикуемый product snapshot совпадает с принятым `deployed_stage_sha`;
      Graphify receipts связаны с тем же SHA/content
- [ ] После приёмки и merge покрытия в `slider-autotests/main` сформирован
      `knowledge_delta_v2` с `UPDATE/MERGE/SUPERSEDE/SKIP(reason)`; при
      `FAIL/BLOCKED` результаты ожидают приёмки в task-state/ignored evidence
- [ ] Если `qa_control_baseline_check.result != synced`, verdict не сильнее
      `PASS WITH GAPS`/`BLOCKED` без явного human decision

### 3. Test Design

- [ ] Обновлены test cases
- [ ] Обновлены test data
- [ ] Для каждого scenario заполнен v4 test-data contract: class, fixture ID,
      owner, mutation policy, cleanup и parallel safety
- [ ] Persistent fixtures не изменяются на месте; disposable copies имеют
      точный cleanup, а P0/P1 — `test_design_basis`
- [ ] Traceability связывает docs -> API/UI/MCP сценарии -> тесты
- [ ] Manual-only сценарии имеют причину отсутствия автоматизации

### 3.1 Knowledge Sync

- [ ] Для PASS, PASS_WITH_LIMITATION, FAIL и BLOCKED создан
      `qa-knowledge-delta.json`; Task ID разрешён только как provenance
- [ ] Requirements, decisions, findings, scenarios, automation drift и
      testability gaps классифицированы; `unclassified_scenarios: 0`
- [ ] `knowledge_delta_sha256` связан с точным source report
- [ ] FAIL/BLOCKED сохраняют findings/history/gaps как non-current; current
      contract обновляется только после accepted product decision

### 4. Automation

- [ ] API/UI/MCP автотесты добавлены или обновлены там, где это возможно
- [ ] Новые тесты проверяют бизнес-результат, а не только HTTP 200/видимость
- [ ] Тесты не используют hardcoded credentials/URLs/secrets

### 5. Run Evidence

- [ ] Один `.reports/slider-qa-task-state/<task-id>.json` прошёл
      `scripts/validate-slider-qa-task-state.mjs` и является источником всех
      итоговых counters
- [ ] Product verdict, automation, delivery и пользовательская приёмка разделены.
      process_effectiveness, skill_effects, knowledge_review и knowledge_handoff
      не являются prerequisites verdict; при promotion соблюдён
      `../../references/knowledge-promotion-contract.md`.


- [ ] В testing сверены результаты по сценариям и профилям без повторного
      aggregate. READY_FOR_MERGE требует успешной интеграционной проверки.
      На stage один приёмочный прогон пакета и проверка рисков слияния.
      Только в полном релизном цикле обязателен один `current: true` aggregate.
- [ ] Concurrency smoke прошёл на конфигурации current aggregate, включая
      осознанный serial вариант `workers: 1`
- [ ] Existing tests и new tests запущены и зафиксированы раздельно
- [ ] Полный регресс API/UI/MCP запущен для релизного gate
- [ ] FAIL/SKIP имеют причину, ссылку на баг/evidence или manual gap
- [ ] `SKIP` использован только для доказанного environment/applicability gap;
      применимый test с недоступной инфраструктурой имеет внутренний
      `TEST_HARNESS` и сохраняет задачу `IN_PROGRESS`, а неизвестный или
      contract failure остаётся `FAILED`

### 6. Lifecycle Inventory и `prod_safe` evidence

- [ ] Generated layer inventory относится к текущему registry SHA и collect
      evidence; все counters приложены к отчёту.
- [ ] `unclassified = 0` для release verdict. Пока есть `unclassified`, model
      migration остаётся blocked и release нельзя одобрить.
- [ ] У каждого collected pytest node ровно один lifecycle layer:
      `prod_regression`, `stage_delta`, `known_issues` или `quarantine`.
      Ортогональные markers не заменяют lifecycle layer.
- [ ] `prod_safe` evidence доказывает production-contract пригодность
      `prod_regression`: зафиксированы `prod_sha`, индексированный deployed
      `stage`, полный `prod_sha..stage_sha_after_index` и безопасный локальный run против
      `staging.example.internal`. `prod_safe` не означает запуск тестов в production
      environment.
- [ ] `xfail` отсутствует в `prod_regression` и `quarantine`. Каждый
      `known_issues` содержит `xfail(strict=True)` и metadata: task/bug id,
      причина, severity, owner, release decision и review date.
- [ ] У каждого cumulative `stage_delta` есть `conversion_status` в
      `feature_story_ledger` и final report; после release он отражает
      promotion в `prod_regression`, `known_issues` или явный blocker.

### 7. Release Gate

- [ ] Если есть подтверждённый блокер или явный product bug, подготовлен
      `confirmed_blocker_manual_package` для ручной проверки пользователем,
      даже когда дефект уже покрыт автотестом
- [ ] Каждый кейс пакета содержит task/requirement, окружение и SHA,
      предусловия, данные, точные шаги, expected/known actual,
      `PASS/FAIL/BLOCKED` и безопасное evidence
- [ ] Нестабильные observations отделены от подтверждённых дефектов и не
      представлены пользователю как доказанный blocker
- [ ] User decision gate `APPROVE/REJECT` явно зафиксирован
- [ ] До QA доказаны доступность нужного olddev surface и стабильность
      `stage_sha_before_index == indexed_source_sha == stage_sha_after_index`
- [ ] После APPROVE опубликован только принятый snapshot; после
      REJECT rejected findings не подменяют accepted contract

### 8. Artifact Cleanup

- [ ] Task reports, raw evidence и промежуточные планы находятся в `.reports/`
      либо удалены; новые session artifacts не добавлены в git
- [ ] Принятое знание перенесено в `slider-qa-docs`, исполняемое покрытие — в
      `slider-autotests`, управляющее правило — в active prompt/skill/runbook
- [ ] Dated Skill Review record удалён после переноса решения в active rule и
      `current-summary.md`, если он больше не нужен для открытого review
- [ ] Для каждого временно оставленного файла указаны `reason` и
      `remove_after`; бессрочное хранение «на всякий случай» запрещено
- [ ] Заполнен блок `artifact_cleanup` со статусом
      `clean|debt-recorded|blocked`

## Validation Output

```markdown
## VALIDATION STATUS: APPROVED / REJECTED

### Critical Issues
- [ ] [HIGH] [scenario] — нет постоянного автотеста; manual-only допустим только как явное решение пользователя с владельцем и trigger

### Evidence
- Run manifest: run_id/state/hash/readiness/runtime match/human decision
- Docs updated: yes/no
- Knowledge sync: status/delta SHA/unclassified scenarios
- Синхронизация владения docs: yes/no/SKIP(reason)
- QA-control baseline: synced/stale/blocked/SKIP(reason)
- Test cases/test data updated: yes/no
- Autotests run: existing/new/regression
- Layer inventory: registry SHA, total nodes, `unclassified = 0`, ровно один
  lifecycle layer
- `prod_safe` evidence: yes/no, `prod_sha`, `stage_sha_after_index`, полный
  Git/GitLab tree diff, olddev run
- xfail metadata: valid/invalid, `strict=True`
- conversion_status: recorded/pending/blocked
- Manual gaps package: yes/no
- confirmed_blocker_manual_package: prepared/not-applicable/blocked, path, count
- Artifact cleanup: clean/debt-recorded/blocked

### Recommendation
REJECT — critical issue: release gate не имеет достаточного QA evidence
```

## Gotchas

- Документация без привязки к тестам не закрывает SDET-задачу
- Нельзя подменять автопокрытие ручным сценарием без причины
- Локальная сборка/Docker/env не являются gate, если задача тестируется на olddev

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Документация потом» | В этом процессе docs — первый результат анализа. |
| «Ручной кейс достаточно» | Нужна причина, почему сценарий нельзя автоматизировать сейчас. |
| «Сократ не нужен, я прочитал файл» | Обязателен Graphify-first: receipt и freshness до source discovery. |

## Red Flags

- Нет evidence map
- Acceptance tests запущены без current analysis package и
  `test_basis_review.result: PASS`
- Сценарии выбраны по именам существующих pytest tests до анализа требований и
  ветвей алгоритма
- Нет валидного run manifest или в него перенесён контекст другой задачи
- `PASS_PROVISIONAL` трактуется как автоматический `APPROVE`
- Нет обновления `docs/`
- Нет test data для новых сценариев
- Нет разделения existing/new/regression run results
- Нет layer inventory или `unclassified > 0` перед release verdict
- У node нет lifecycle layer либо назначено больше одного
- `prod_safe` заявлен без SHA/Git/GitLab/olddev evidence
- `known_issues` без `xfail(strict=True)` или обязательных metadata
- Нет `conversion_status` для cumulative `stage_delta`
- Подтверждённый blocker или явный product bug передан без
  `confirmed_blocker_manual_package` для ручной пользовательской проверки
- Product source изменён из QA repo/process

## Verification

- [ ] Docs актуализированы до тестов
- [ ] Автотесты обновлены после docs/test surface
- [ ] Все автотесты запущены или невозможность запуска объяснена
- [ ] Manual package готов для неавтоматизированных сценариев
- [ ] Inventory подтверждает `unclassified = 0` и ровно один lifecycle layer
      у каждого collected node
- [ ] `prod_safe` evidence и xfail metadata с `strict=True` проверены
- [ ] `conversion_status` отражён для всех cumulative `stage_delta`
- [ ] Для каждого подтверждённого blocker/product bug подготовлен
      `confirmed_blocker_manual_package` либо доказано `not-applicable`
- [ ] APPROVE/REJECT gate подготовлен

## Проверка правки и смежный регресс

В testing сначала завершить набор `change`, затем набор `adjacent` по принятому
контракту qa-docs и доказанным зависимостям. Для каждого сценария обязательны
`reuse_review` (reuse/extend/new с inventory и причиной), `oracle_review`
(сравнение ожиданий; изменение только с REQUIREMENT_CHANGE) и execution receipt.
Смежный сценарий связывается с qa_baseline и точным docs SHA. Нельзя ослаблять
ожидания ради PASS. Пустой смежный набор требует impact evidence и причины.
Канон полей и gates — `agents/slider-ai-qa/references/regular-task-contract.md`
от корня control-plane; валидатор запускается с `--regular`.
