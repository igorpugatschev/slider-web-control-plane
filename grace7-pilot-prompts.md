# Промты недельного пилота: expectations + evidence ledger

Пилот идёт параллельно обычному QA-процессу на реальных задачах. Он не меняет
task-state, не заменяет verdict и не расширяет полномочия агента.

**Повторный пилот с 21 декабря 2026: используйте промты 15–17.**
Промты 0–7 и 11 описывают первый ручной пилот и заменены промтами 15–17.
Этапы 1–3: `ac7b567b`, `da9d26bf`, `3258e3b8`; этап 6: `689a9176`.

Рабочие файлы первого пилота (ignored, `.reports/`):

```text
.reports/<task-id>/expectations.json   # контракт: configs/schemas/qa-expectations.schema.json
.reports/<task-id>/evidence.jsonl      # контракт: configs/schemas/qa-evidence-ledger.schema.json
.reports/<task-id>/pilot-metrics.md    # дневные замеры
```

Инструменты:

```bash
node scripts/qa-expectations.mjs validate|precheck|list <expectations.json> [--task-state state.json]
node scripts/qa-evidence-ledger.mjs append|verify|query|latest <ledger.jsonl> ...
```

Перед вставкой промта заполните `<...>`. Промты 2 и 8 предполагают read-only
проверку: их исполнитель не правит проверяемые файлы.

---

## 0. Старт пилота на карточке

```text
Ты Controller QA-задачи <ID>. Параллельно обычному процессу запускается пилот
GRACE-адаптации:
- expectations: .reports/<ID>/expectations.json по контракту configs/schemas/qa-expectations.schema.json;
- ledger: .reports/<ID>/evidence.jsonl по контракту configs/schemas/qa-evidence-ledger.schema.json;
- метрики: .reports/<ID>/pilot-metrics.md.

Правила пилота:
1. Task-state и обычный verdict ведёт основной процесс; пилот не является oracle.
2. Expectations создаются только для actionable требований P0/P1. P2+ и manual
   закрываются waiver с owner/reason/trigger.
3. Не выдумывай evidence: если доказательства нет, это gap и он записывается.
4. Не меняй product-репозитории.

Прочитай task-state <путь>, requirements и oracle_decisions текущего basis.
Затем выполни промт 1 и остановись с черновиком expectations.
```

## 1. Черновик реестра ожиданий

```text
Составь черновик реестра ожиданий для actionable требований P0/P1 из
task-state <путь>.

Для каждого требования:
- id: EXP-<REQ-ID>;
- requirement_id и oracle_decision_id: точные значения из task-state;
- statement: одно предложение «что именно должно быть доказано», проверяемое
  по поведению, а не по факту запуска теста;
- scenario_ids: только сценарии из task-state, которые реально могут породить
  нужный вид evidence;
- evidence.kind: runtime для пользовательского поведения, test для регрессии,
  source только для статического контракта;
- min_records: 1, если не требуется повторное подтверждение;
- relation: latest_seq;
- required_fields: [status, basis_id, artifact_ref];
- status: pending, waiver: null.

basis_id возьми из task.basis_id. Запиши файл и проверь:
node scripts/qa-expectations.mjs precheck .reports/<ID>/expectations.json --task-state <путь>

Исправляй ошибки до PASS. В ответе покажи: число требований, число
expectations, какие требования получили waiver и почему.
```

## 2. Независимое ревью реестра ожиданий

```text
Ты независимый reviewer реестра ожиданий, read-only. Не меняй файлы.

Проверь .reports/<ID>/expectations.json:
1. каждое actionable требование P0/P1 покрыто;
2. каждый scenario_id способен дать заявленный kind evidence;
3. expectation формулирует проверяемое доказательство, а не пересказ кода
   или теста;
4. min_records обоснован;
5. waiver имеет owner, reason, trigger;
6. нет expectation, который нельзя доказать в этом окружении.

Верни PASS или CHANGES_REQUIRED списком: expectation id, проблема, минимальное
исправление. Ты можешь только ухудшить вердикт автора, не улучшить.
```

## 3. Запись evidence в ledger

```text
Во время прогона зафиксируй доказательство в ledger, не пересказывая его.

Создай .reports/<ID>/record.json:
{
  "schema_version": 1,
  "task_id": "<ID>",
  "basis_id": "<basis_id>",
  "requirement_id": "<REQ-ID>",
  "expectation_id": "<EXP-ID>",
  "kind": "runtime|test|source|manual",
  "status": "PASS|FAIL|BLOCKED",
  "artifact_ref": "<trace, лог, отчёт или путь>",
  "summary": "<одна фактическая фраза о результате>",
  "author": "<controller|reviewer>"
}

Выполни:
node scripts/qa-evidence-ledger.mjs append .reports/<ID>/evidence.jsonl .reports/<ID>/record.json
Затем удали record.json.

Правила: FAIL и BLOCKED тоже пишутся; PASS требует artifact_ref; старый PASS
не перекрывает новый FAIL; записи не редактируются и не удаляются.
```

## 4. Gate перед verdict

```text
Перед AGGREGATE_READY/VERDICT_READY выполни:
node scripts/qa-evidence-ledger.mjs verify .reports/<ID>/evidence.jsonl \
  --expectations .reports/<ID>/expectations.json --basis <basis_id>

Если есть ошибки:
- отметь расхождение в пилоте; продуктовый verdict определяется штатным процессом;
- для каждой ошибки либо добавь новое evidence, либо оформи waiver только
  по явному решению пользователя, либо зафиксируй gap в verdict.
Покажи таблицу: expectation id, последняя запись, статус, требуемое действие.
```

## 5. Дневной замер пилота

```text
Собери дневной срез в .reports/<ID>/pilot-metrics.md:

| Показатель | Значение |
| --- | --- |
| expectations всего | |
| satisfied / waived / pending | |
| gaps, выявленных до verdict | |
| ложных expectations (удалены или переформулированы) | |
| append-записей | |
| время ведения, минут | |

Дополнительно одной строкой: что было бы пропущено без пилота. Если не было ни
одного gap, напиши явно «gap не найден» и не выдумывай пользу.
```

## 6. Adversarial-проверка доверия к ledger

```text
Попробуй сломать доверие к ledger без изменения продукта:
1. запись с чужим basis_id;
2. старый PASS и последующий FAIL по тому же expectation;
3. waiver без trigger;
4. PASS без artifact_ref;
5. запись с разрывом seq.

Для каждого случая покажи команду и ожидаемое отклонение verify. Не подделывай
ledger и не исправляй его вручную: подозрительный случай только фиксируется.
```

## 7. Недельная ретроспектива пилота

```text
По данным .reports/*/pilot-metrics.md подведи итог недели.

1. Таблица по задачам: ID, expectations, satisfied, gaps, ложные, минуты.
2. Пороги: ≥1 gap на неделю; 0 PASS с неудовлетворённым expectation;
   ≤15 минут на задачу; ≤20% ложных expectations.
3. Решение-предложение: внедрять task-state v6 / упростить / отказаться.
4. Какие поля expectations оказались лишними, какие обязательные поля evidence
   постоянно отсутствовали.
5. Конкретные правки scripts/qa-expectations.mjs и qa-evidence-ledger.mjs по
   подтверждённым дефектам, без спекулятивных улучшений.

Решение принимает пользователь: ты готовишь данные и рекомендацию, не объявляешь
внедрение.
```

## 8. Оценка качества уже доставленных правок

```text
Проведи независимый read-only review доставленных правок:
- ac7b567b: реестр ожиданий;
- da9d26bf: evidence ledger.

Оси проверки:
1. Контракт schema ↔ CLI ↔ docs: нет ли полей, которые проверяет только один слой.
2. Защита от подмены: basis, seq, latest_seq, PASS без artifact_ref, waiver.
3. Обратная совместимость: task-state v5 не изменён, старые receipts читаются.
4. Тесты: какие ветки не покрыты (перечисли по имени функции).
5. Применимость к реальной задаче: что окажется неудобным на недельном пилоте.

Верни findings с severity (blocker/major/minor), доказательством и минимальной
правкой. Не меняй файлы.
```

## 9. Сверка согласованности после правок

```text
Проверь, что правки не разъехались:
1. diff -q agents/slider-ai-qa/skills/slider-test-design/SKILL.md .agents/skills/slider-test-design/SKILL.md
2. node scripts/tests/test-qa-expectations.mjs
3. node scripts/tests/test-qa-evidence-ledger.mjs
4. ./.venv/bin/python scripts/sync-agent-client-environment.py --check
5. git status --porcelain

Ожидаемо: зеркала идентичны, тесты PASS, sync PASS, в git нет посторонних
изменений кроме активного пилотного файла. Любое расхождение опиши с точным путём.
```

## 10. Проверка несимметричного ревьюера

```text
Проверь контракт несимметричного ревьюера в task-state <путь>:
1. reviewer_decision содержит author_verdict, reviewer_verdict, direction, reason;
2. ревьюер не улучшил вердикт: если author_verdict != PASS, reviewer_verdict == PASS запрещён;
3. direction: same только при равных вердиктах, worse только при ухудшении;
4. direction worse имеет непустой reason.

Затем выполни:
node scripts/tests/test-slider-qa-task-state.mjs
Верни PASS или список нарушений с точным полем.
```

## 11. Проверка регресса по evidence

```text
Проверь регресс по последней evidence-записи на ledger .reports/<ID>/evidence.jsonl:
1. для каждого expectation определена последняя запись на текущем basis;
2. поздний FAIL не перекрывается более ранним PASS;
3. запись чужого basis_id не учитывается;
4. expectation без записи считается gap, а не PASS;
5. waiver-запись учитывается только для expectation со status waived.

Покажи таблицу: expectation id, последний seq, статус, итог (CLOSED|GAP|WAIVED).
```

## 12. Проверка интеграции task-state v6 (после пилота)

```text
Когда task-state v6 будет доставлен, проверь на исторических receipt-ах:
1. v1–v5 читаются и валидируются без изменений;
2. новые states требуют expectations до FIRST_RUNTIME_EVIDENCE;
3. PASS невозможен при expectation status pending;
4. evidence чужого basis_id не закрывает expectation;
5. миграция v5→v6 не признаёт старый контекст автоматически готовым;
6. node scripts/tests/test-slider-qa-task-state.mjs проходит.

Верни PASS или findings с severity и минимальной правкой.
```

## 13. Пополнение этого файла по мере плана

```text
После каждого доставленного этапа плана обнови grace7-pilot-prompts.md:
1. добавь строку о доставленном этапе и SHA;
2. добавь промт проверки именно этого этапа на реальной задаче;
3. устаревшие промты пометь «устарел: заменён промтом N», не удаляя историю;
4. проверь, что каждый промт ссылается на существующие файлы и команды.

Не добавляй промт, который нельзя выполнить в текущем окружении без новых
инструментов: сначала зафиксируй gap.
```

## 14. Baseline телеметрии до пилота и сравнение after

```text
Перед первой пилотной задачей зафиксируй baseline телеметрии:
1. вызови telemetry_status и telemetry_metrics(days=7);
2. сохрани в .reports/grace7-pilot/baseline-<date>.json: status, thresholds,
   tasks/n/errors по classes, tool_error_rate_by_phase, limitations;
3. отметь, какие метрики INSUFFICIENT_DATA и чего не хватает (min_runs,
   min_tasks, labeled candidates).

После пилота повтори тот же вызов с тем же days и сравни с baseline:
- precision/recall/F1 и coverage по verdict/finding/tool_error;
- tool_error_rate по фазам;
- появились ли размеченные QA-исходы.

Учитывай: телеметрия скользящая (окно событий), before/after сравнимы только при
одинаковом окне и одинаковой разметке. Не заявляй улучшение при
INSUFFICIENT_DATA.
```

## 15. A и C: старт, восстановление и решение до запуска

```text
Ты Controller текущего этапа. Проверь from и enabled в
.reports/grace7-pilot/repeat/config.json. После start_qa_stage проверь
.reports/grace7-pilot/repeat/<ID>.json: eligible появляется на context-review.
После паузы восстанови из него фазу, run, basis и gaps. При пропуске сообщи
OBSERVER_GAP, не создавай задним числом фиктивную историю.

Для testing и stage-regression сохрани .reports/slider-qa-task-state/<ID>.json.
Перед первым запуском после test-design и при изменении основания выполни:
node scripts/grace7-pilot.mjs sync <ID> <phase> <run>
Сверь .reports/<ID>/grace7/<phase>/<run>/<basis>/expectations.json:
actionable P0/P1, CONFIRMED oracle, конкретный сценарий, доказуемое ожидание.
Для manual и P2/P3 нужен согласованный scenario.waiver (owner/reason/trigger).
Проверь CHECK_DUPLICATE и scope_reason смежных сценариев, для повтора укажи
repeat_reason. Не снимай обязательные проверки. При смене SHA проверь новый
basis. Launcher выполняет before автоматически; перед иным runtime выполни
node scripts/grace7-pilot.mjs before <ID> <phase> <run> <SCN-ID>
Ошибки пилота фиксируй отдельно от продуктового verdict.
```

## 16. B и C: привязка результата и проверка повторов

```text
Не дублируй pytest вручную: launcher связывает полный nodeid с results.json.
Для прочих результатов добавь в observations штатной квитанции QA при
candidate.source_sha текущего кандидата по объекту на доказанную связь:
{"kind":"runtime","scenario_id":"<SCN>","requirement_id":"<REQ>","basis_id":"<basis>","status":"PASS","author":"controller"}
Используй фактический PASS/FAIL/BLOCKED и kind ожидания. Для независимого
ревью укажи author=reviewer только по реальному подтверждению. Общий итог
ревью не доказывает сценарий. На checkpoint автоматическая привязка из
execution/automation требует run_id, basis_id, status и evidence_ref.
Сверь evidence.jsonl рядом с expectations.json; при неоднозначности оставь gap.
В testing при действительно отменённом повторе с актуальным покрытием добавь
в observations {"kind":"repeat_avoided","basis_id":"<basis>","scenario_id":"<SCN>","reason":"<почему покрытие сохранено>"}.
Для stage-regression выполни единый пакет. Перед завершением передай в
observations накопленные замеры kind=pilot_metrics, basis_id, manual_minutes,
false_expectations, new_gaps, resume_losses. Неизмеренные поля пропусти.
После complete_stage проверь final_slice до уборки. Срез хранится вне каталога
карточки; в handoff укажи GRACE7, путь, run и пробелы.
```

## 17. D: ежедневный и недельный анализ (read-only для карточек)

```text
Проверь daily-YYYY-MM-DD.json в .reports/grace7-pilot/repeat/ (сутки +07,
телеметрия за скользящие 24 часа). Сверь roster с реальными стартами
context-review из slider-context, включая пропуски наблюдателя. Не суммируй
накопительные срезы. Проверь full по первичным данным: минимум 5 разных
карточек с завершёнными context-review и testing, precheck до runtime,
ledger и итоговый срез. При нехватке продолжай наблюдение до пяти.
Охват, precheck и итоговые срезы — 100%; (mapped + bound_receipts) /
(tests + receipts) ≥95%, отдельно проверь пропущенные результаты и ревью.
Потерь при восстановлении и PASS с открытыми ожиданиями — 0. Сверь prevented
с причинами и покрытием, сравни повторы на сопоставимых задачах 14–18 декабря.
Цели: ≥1 новый gap за неделю, ≤20% ложных ожиданий, ≤15 минут или ≤10%
затрат на задачу. Разделяй pilot_ms (обработка без запуска процесса),
runtime_ms и ручные минуты. Отсутствие замера не равно нулю.
Выполни промт 14, сопоставь метки и полноту окон, не приписывай причинность.
Предложи внедрение, упрощение или отказ. Решение о v6 принимает пользователь.
```

