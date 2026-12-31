# Agent prompt regression checklist

## Назначение

Checklist применяется перед изменением prompts, skills, roles и agent-facing
docs. Цель - ловить drift в агентском слое до того, как он проявится в QA/SDET
задаче.

Проверка действующих инструкций: `node scripts/check-agent-prompt-regression.js`.
Негативные проверки возврата старых команд и интервала статусов:
`node --test scripts/tests/test-agent-prompt-regression.mjs`.
Обе команды включены в `scripts/check-agent-layer.sh`; они проверяют
управляющий контракт и не являются product runtime evidence.

## Обязательные проверки

| Check | Expected |
| --- | --- |
| Предварительный контекст | context-review доступен без merge и без актуализации шести product repos; не допускает runtime/delivery. testing требует согласованный контекст, подтверждение merge и preparation; изменение требований требует delta-review. Готовность контекста не означает product PASS |
| Russian artifacts | Все agent-facing артефакты на русском, кроме технических имён и цитат |
| Workspace boundary | `slider-web-control-plane` read/write, `slider-autotests` только framework, product repos read-only |
| Context Intelligence | Есть Graphify-first receipt/freshness и Context7 docs freshness rule |
| Artifact lifecycle | Временные plans/reports/task docs направляются в ignored `.reports/`, после переноса результата удаляются; финальный отчёт содержит `artifact_cleanup` |
| Source identity | Проверяются точные remote refs, frozen candidate SHA и freshness затронутого source по Graphify-first; `testing` не разрешает product checkout sync или обслуживание индексов. Runtime identity и deploy evidence подтверждаются отдельно до task-specific runtime; MR/commits/tasks служат intent/attribution, а не доказательством deploy |
| Analysis-first | `release-task-analysis.md` читает Bitrix-задачу и комментарии, связывает атомарные требования с MR/commits, алгоритмами, source evidence, runtime oracle и независимо выведенными сценариями |
| Evidence QA cycle | После подтверждённого merge в `stage` соблюдён порядок `требование → white-box → предварительный test design → исследование UI → уточнение сценариев → автотесты → verdict`; первый безопасный исполняемый probe получен до повторных полных review, дальнейший дизайн пересматривается дельтой |
| Mode behavior | Для targeted/stage/release/full-run workflows mode явно ограничивает scope и обязательные артефакты |
| Stop gates | Есть блокирующие условия и ожидаемое действие: `BLOCKED`, `SKIP(reason)`, `manual-only`, `blocked-by-env` |
| Delivery branch | Все active prompts, которые могут менять `slider-autotests`, используют текущую разрешённую постоянную ветку (по умолчанию `main`), не создают branch/worktree автоматически и содержат `branch_gate`, `slider_autotests_branch`, `merge_status`, `approval_gate`, `rework_diff_basis` для наблюдаемости delivery |
| MCP policy | Есть ссылка или совместимость с `mcp-allowlist-policy.md` |
| GitLab MCP | GitLab MCP описан как read-first live GitLab/MR/branch/CI evidence, финальный отчёт содержит `gitlab_evidence`, write tools блокируются через `GITLAB WRITE BLOCKED` без explicit human approval |
| GitLab channel | `native-mcp` обязателен как primary; `git-readonly-fallback` разрешён только при доказанной technical tool/transport unavailability, но не после `401/403` или failed identity/project preflight; write tools требуют отдельного explicit approval |
| Task-isolated batch | Общий deploy baseline не содержит task oracle; каждая задача получает fresh context, отдельные analysis package/manifest/verdict, а общий regression выбирается по requirements/risk без task ID |
| Evidence contract | `context_gate_v1` содержит source SHA/content freshness, выбранный Graphify project_path и реальные tool receipts; для Context7 указывается результат либо `SKIP(reason)`, при scoped fallback — заранее записанный `fallback_reason`; дополнительный receipt не является обязательным |
| Diagram impact | Четыре canonical prompt содержат одинаковый `diagram_impact`; до scenario ledger находятся flow из canonical catalog, строится exact source behavior map, сценарии выводятся из transition branches и классифицируются до `unclassified_transitions=0`; одна находка не останавливает остальные применимые переходы |
| Diagram lifecycle | Candidate PUML хранится только в ignored `.reports/`; accepted diagram обновляется только после human product decision; diagram syntax/self-test не считается product evidence |
| Test-basis completeness | До scenario ledger построена source-derived матрица классов эквивалентности по типам объектов, режимам, ролям, состояниям, данным и layout-позициям; общий UI-компонент не схлопывает разные доменные контракты |
| Test-design categories | Для каждого применимого класса классифицированы positive, boundary, negative, state transition, persistence/reload, visual/layout и recovery; terminal verdict требует `unclassified_test_basis_classes=0` и `uncovered_test_design_categories=0` |
| Visual acceptance | При наличии Figma/screenshots visual verdict отделён от functional smoke; `PASS` требует измеримого visual/layout oracle, а перенос fixture из проблемной граничной позиции не закрывает finding |
| Владение документацией | Есть `docs_ownership_sync`; `slider-qa-docs` хранит current accepted contract и non-current подтверждённые coverage/findings/retest conditions. Current publication требует `APPROVE`/`ACCEPTED`; `FAIL/BLOCKED/REWORK_REQUIRED` не отменяет sync уже интегрированных тестов, но не меняет принятый oracle |
| Conversion rule | MCP/source/runtime finding не считается coverage без conversion |
| Feature/story loop | Prompt-ы с loop требуют ledger-поля для user behavior, expected behavior/SLO, oracle source, first pass/retest status и human/product decision gate; `acceptance_verdict` обязателен для targeted loop |
| Confirmed blocker manual gate | Каждый подтверждённый blocker или явный product bug требует `confirmed_blocker_manual_package` в `.reports/` с ручными кейсами, expected/known actual, `PASS/FAIL/BLOCKED` и evidence; наличие автотеста не отменяет пакет |
| Full run execution | `full-test-scenario-run.md` требует inventory, collect-only, группировку API/UI/MCP/Editor/security, runtime run, classification summary и report path |
| Failure triage and repair | `test-run-failure-triage.md` требует input report, role_assignment, failure taxonomy, `failure_story_ledger` с expected behavior/oracle source, repair policy, targeted verification и docs/mapping/inventory sync |
| Load performance run | `load-performance-run.md` требует readiness, pytest contract preflight, k6 inspect/run, SLO/threshold interpretation и `SKIP(reason)` для отсутствующего k6 |
| Load performance triage | `load-performance-failure-triage.md` требует k6 summary, performance failure taxonomy, `performance_failure_ledger`, retest profile и branch-gated repair только для k6/runner/docs issues |
| Verification | Есть `git diff --check`, collect/run или `SKIP(reason)` |
| Human gate | `APPROVE/REJECT` или acceptance verdict не автоматизирован без человека |
| Secrets | Нет вывода JWT/cookies/API keys/passwords |
| Skill Review | Есть `skill_review_observation` или ссылка на Skill Review Loop |
| Codex Skills discovery | Repo skills доступны через `.agents/skills`, descriptions короткие, risky skills explicit-only |

## Быстрая команда проверки

```bash
rg -n "Context Intelligence|Mode behavior|Stop gates|branch_gate|context7_libraries_queried|fallback_reason|skill_review_observation|APPROVE|REJECT" agents/slider-ai-qa docs/slider-ai/slider-autotests
node scripts/check-codex-skills.js
node scripts/check-agent-prompt-regression.js
git diff --check
```

## Regression verdict

```text
prompt_regression:
  status: PASS|FAIL|PASS WITH GAPS
  files_checked:
  missing_controls:
  follow_up:
```

## Когда checklist обязателен

- Новый prompt.
- Новый skill.
- Изменение role.
- Изменение MCP policy.
- Изменение QA release/targeted/stage workflow.
- Повторяемый agent behavior issue.
