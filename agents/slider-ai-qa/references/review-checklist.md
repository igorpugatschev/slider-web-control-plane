# Slider AI Codex Layer Review Checklist

## Терминология

- [ ] Основной клиент выбирает специалист по `docs/agent-execution-policy.md`;
      текущий Codex-профиль сохранён, делегирование ограничено native subagents,
      прямые API-вызовы моделей запрещены. OpenCode используется только по запросу
      в указанной пользователем ранее использованной сессии с его ручным выбором модели.
- [ ] Клиентские entrypoints ссылаются на общие правила, не дублируют QA-логику
      и не включают старые provider pools.
- [ ] Active layer не ссылается на удалённые архивные директории.

## Workflow

- [ ] Для задачи выбран один режим: `full-release-sdet`, `targeted-feature-qa`,
  `bugfix-verification` или `docs-test-sync`.
- [ ] Source discovery выполнен по `graphify-first`: выбран центральный
      `project_path`, выполнены `--ensure`, при доступности реальный Graphify query
      и чтение точных исходников; предусмотренный fallback указан ниже.
      Граф не выдан за полноту требований или runtime evidence.
- [ ] Scoped fallback имеет причину, записанную до чтения; `result-missing`
      в свежем графе не вызвал повторную индексацию.
- [ ] `context_gate_v1` заполнен до source discovery; tool receipts подтверждают
      фактические Graphify-вызовы либо предусмотренный fallback, а не самоотчёт модели.
- [ ] Отсутствие MCP само по себе не объявлено `BLOCKED_CONTEXT_GATE`:
      проверен переносимый CLI/stdio либо scoped fallback; blocker указан только
      если необходимые доказательства недоступны и этим путём.
- [ ] Product repos не редактируются.
- [ ] Skill Review observation заполнен для нетривиальной QA/SDET задачи:
  `needed`, `reason`, `evidence`, `candidate_owner`.
- [ ] Если `needed=yes`, обновлён
  `docs/slider-ai/slider-autotests/qa/skill-reviews/current-summary.md`.
- [ ] Если накопилось 3-5 задач или повторяемый agent behavior issue, создан
  временный proposal в `.reports/skill-review/`; после решения он удаляется.
- [ ] Проверить prompt/skill regression по
  `docs/slider-ai/slider-autotests/qa/agent-prompt-regression-checklist.md`.

## QA/SDET артефакты

- [ ] Docs ownership проверен перед созданием новых документов.
- [ ] Test basis связан с test cases/test data/traceability.
- [ ] Autotests обновляются только после docs/test-surface evidence.
- [ ] Manual-only gaps имеют причину отсутствия автоматизации.
- [ ] До расширения runtime-пробы подтверждены helper, реальный пользовательский
      вход и валидная фикстура; TEST_BUG не записан как дефект продукта.
- [ ] Обязательные требования сопоставлены с текущими результатами; `EXCLUDED`
      обоснован, gaps и повторы не увеличили PASS. Шапка checkpoint согласована
      с последним итогом, verdict/acceptance/delivery разделены.
- [ ] Для Figma scope каждый frame имеет `figma_evidence_v1`; semantic test не
      засчитан как visual automation, а counters разделены по группам и oracle.
- [ ] Различаются `figma_source_export`, `reviewed_browser_baseline` и
      `runtime_actual_and_diff`; browser baseline имеет review receipt.
- [ ] Проверены critical CSS/property ledger, targeted run каждой группы и один
      `current_acceptance_run`; historical invalid runs не участвуют в verdict.

## Verification

- [ ] `rg` не находит устаревшие active-layer ссылки.
- [ ] Заполнен `artifact_cleanup`: временные планы/reports/task docs удалены
      или имеют конкретные `reason` и `remove_after`.
- [ ] Raw evidence создавался только в ignored `.reports/` и не добавлен в git.
- [ ] `git diff --check` чистый.
- [ ] Freshness Graphify проверена по SHA и content fingerprint штатным
      `--ensure`; stale/missing вызвал не более одной recovery с recheck.
      Ограничения ignored/symlink/submodule scope указаны; обрезанный ответ
      не выдан за полный.
- [ ] Если изменялись инструкции `slider-autotests`, strict secrets scan прошел.
