# Владение QA-документацией и правила актуальности

## Назначение

Этот документ фиксирует постоянную модель владения QA-документацией Slider AI.
Цель не просто разложить существующие файлы по местам, а сделать так, чтобы
документация не устаревала незаметно после изменений в `slider-autotests`, QA-control
flow или продуктовых source feeds.

## QA-вики: источники и приёмка

`slider-qa-docs` — внутренняя QA-вики: описание функциональности для QA,
связанные требования, состояния, пользовательские пути, проверки, данные,
автотесты, известные дефекты и ограничения. Это продолжение существующей
QA-базы, без параллельной копии test basis или новой базы требований.

**Внешняя Яндекс Вики аналитика имеет приоритет над QA-вики.** Она описывает
требования владельца продукта и стейкхолдеров. Описание задачи и согласованные
уточнения дополняют её в применимой части. Если раздел во внешней вики ещё
отсутствует, используй подтверждённые требования задачи и явные продуктовые
решения с provenance; отсутствие внешней страницы само по себе не блокирует
независимый согласованный scope и не разрешает придумать expected result.

При противоречии внешней вики и задачи/QA-вики фиксируй `ORACLE_GAP` для
зависимого сценария и запрос на разрешение аналитику или владельцу продукта.
Более позднее явное решение уполномоченного владельца может изменить требование:
сохрани источник, дату, применимую версию и причину отступления, отметь необходимость
обновления внешней вики. Не переписывай норму по текущему коду или наблюдению.
Figma задаёт визуальные ожидания, а не заменяет бизнес-требования.

**После исследования, тестирования и явной приёмки задачи обновляй QA-вики
по функциональности.** При основном маршруте Редактора это публикация после
успешного stage-regression и приёмки; testing PASS сам по себе её не разрешает.
Дополни существующую страницу области и связанные test basis, cases, данные,
traceability, automation/gaps. Новая страница нужна только при отсутствии
подходящей. Включай лишь проверенную и принятую дельту; незавершённые соседние
сценарии не становятся принятой функциональностью.

Сохраняй ссылки на внешние требования, версию/hash прочитанного источника,
действующие решения, проверенные frontend/backend SHA, среду, evidence и
границы проверки. Описание ожидаемого поведения, наблюдаемый результат,
product acceptance, состояние дефекта и наличие автотеста — отдельные факты.
При `FAIL/BLOCKED` можно публиковать подтверждённые findings/history/gaps как
`non-current`; ошибочное поведение не становится нормативным правилом.

Вход в QA-вики — `slider-qa-docs/docs/onboarding/functionality.md`.
При доставке каждой принятой задачи обновляй страницу функционала и её запись
в каталоге. На странице и в каталоге указывай ссылки на проверенные сценарии
в `docs/test-cases/`, а в каталоге также поддерживай ссылку на саму страницу
функционала. Проверь, что ссылки ведут на существующие файлы и якоря и
соответствуют принятому объёму. Подтверди коммит в удалённой
`slider-qa-docs/main` перед завершением доставки и очисткой артефактов.
Каталог ведёт к актуальным контрактам и их источникам на целевых страницах.

## Каноническая модель владения

```text
slider-qa-docs = актуальная командная QA-база знаний
slider-autotests      = фреймворк автотестов + техническая документация запуска
slider-web-control-plane       = правила и управляющий слой агентов: промпты, роли, навыки и MCP
```

Жёсткие границы:

- slider-web-control-plane не хранит permanent product requirements;
- slider-autotests не хранит task reports;
- slider-qa-docs не хранит raw traces/secrets;
- slider-qa-docs хранит current и historical product knowledge.

Канонический lifecycle знания:

```text
temporary evidence
→ validated knowledge delta
→ permanent ledger/current docs
→ migration completeness proof
→ artifact cleanup
```

Эта модель работает только как единая связка. Для задач, которые меняют
правила, автотесты, runtime evidence или командную QA-базу, агент заполняет
`qa_control_baseline_check` по контракту
`docs/slider-ai/slider-autotests/qa-control-baseline.md`. Baseline связывает:
`slider-web-control-plane` rules, `slider-autotests` executable coverage, `slider-qa-docs` accepted
knowledge base, Git/GitLab/runtime live evidence и принятые snapshot-ы.

### `slider-qa-docs`

Целевой владелец командной QA-базы знаний:

- onboarding QA, аналитиков, разработчиков и новых специалистов;
- QA-стратегия, тестовая база, тест-кейсы, тестовые данные и трассировка;
- функциональные, регрессионные, security, UI, AI и нефункциональные чек-листы;
- известные пробелы, manual-only сценарии и backlog автоматизации;
- сводки поведения продукта и исторические evidence после проверки актуальности.

`slider-qa-docs` разделяет current contract и historical knowledge. Current
получают только требования и решения с `APPROVE`, `ACCEPTED`,
`задача принята` либо эквивалентным human gate. После `FAIL/BLOCKED`
подтверждённые findings, requirement history, gaps и coverage decisions
сохраняются как non-current и не меняют принятый oracle. Черновые targeted
checks, raw traces, неподтверждённые гипотезы и task reports не публикуются.

Для модели `prod_regression` / `stage_delta` / `known_issues` / `quarantine`
в `slider-qa-docs` после acceptance публикуется только принятая lifecycle
policy: смысл слоёв, правила conversion, принятые риски и командный test basis.
Иными словами, `slider-qa-docs` получает принятую lifecycle policy, но raw migration logs не публикуются: поузловые inventory, черновая
классификация, xfail/flaky audit, локальные branch/SHA probes и промежуточные
run logs остаются working/control evidence в `slider-web-control-plane` или technical evidence
в `slider-autotests` согласно их владельцу.

Командный QA-документ считается актуальным только если он содержит источник
evidence, дату/commit/ref, gate приёмки и явно указывает `freshness_status`.
Для проектной памяти об исходниках он должен соответствовать принятому состоянию
`stage`. Текущий snapshot до verdict может быть
`deployed-stage-under-test`; он не является командной истиной до перевода того
же SHA в role `accepted-stage`.

Локальная рабочая копия: `/Volumes/SliderCS/slider/slider-qa-docs`.
Если репозиторий доступен, accepted-state изменения публикуются туда. Если он
недоступен в сессии, финальный отчёт фиксирует `SKIP(reason:
slider-qa-docs unavailable)` и список docs-to-sync.

### `slider-autotests`

Канонический владелец только для исполняемого фреймворка:

- pytest/Playwright/k6 тесты;
- fixtures, clients, models, runtime helper scripts;
- CI, runner setup, `.env.example`, Allure/troubleshooting;
- generated inventory и impact mapping;
- короткие technical docs, нужные для запуска и поддержки фреймворка.

В `slider-autotests` нельзя хранить новые release-readiness ledgers, targeted-feature
process docs, агентские инструкции, локальные memory stores и долгоживущую
командную QA-базу знаний. Если такой документ временно нужен рядом с
фреймворком, он должен быть короткой ссылкой на `slider-qa-docs` или иметь
`SKIP(reason)` в отчёте задачи.

### `slider-web-control-plane`

Канонический владелец только для управляющего слоя агентов:

- промпты, роли, skills и правила маршрутизации;
- управление MCP, runbook GitLab MCP, policy Context7;
- agent evidence contract, prompt regression checks, Skill Review Loop;
- правила миграции и актуальности для синхронизации `slider-qa-docs` и
  `slider-autotests`.

`slider-web-control-plane` не является хранилищем командных QA docs. Первичный
source-to-migrate слой удалён после нормализации и перенастройки consumers;
test basis, checklists, test cases, traceability и gaps читаются из
`slider-qa-docs`. Новые task reports, raw evidence и task-specific test docs
здесь не коммитятся: временные материалы создаются в ignored `.reports/`, а
после приёмки полезный результат публикуется у канонического владельца.

Полный cleanup gate и сроки хранения определены в
`docs/codexcli-artifact-lifecycle-policy.md`. Git history является архивом;
создавать отдельные архивные копии завершённых задач без действующего
operational consumer запрещено.

## Статусы актуальности

Каждый переносимый или обновляемый QA-документ получает один из статусов:

| Статус | Значение | Действие |
| --- | --- | --- |
| `current-source-confirmed` | Подтверждён source/runtime/pytest evidence и принят product decision | Публиковать/обновлять current contract |
| `historical-confirmed` | Подтверждённый finding/history/gap при `FAIL/BLOCKED` | Публиковать как non-current без изменения принятого oracle |
| `current-framework-confirmed` | Подтверждён текущим состоянием фреймворка `slider-autotests` | Оставить source в `slider-autotests`, дать командное summary/link |
| `needs-refresh` | Есть польза, но evidence старый или неполный | Не публиковать как truth без refresh task |
| `legacy-archive` | Исторически полезно, но не текущий контракт | Перенести в archive с предупреждением или оставить в history |
| `delete-after-salvage` | Дублирует/вводит в заблуждение после извлечения полезного | Удалять только после salvage note и human approval |

Запрещено переносить старые `PASS`/`FAIL`/`SKIP` статусы как актуальные без
нового run evidence или явного `legacy-archive`.

Для публикации current contract `current-source-confirmed` недостаточен сам по
себе: нужен `acceptance_status: accepted`. При `FAIL/BLOCKED` подтверждённые
знания публикуются только со статусом `historical-confirmed`; непроверенное
evidence остаётся `working-evidence-only` в `.reports/`.

## Gates обновления

### После изменений в `slider-autotests`

Если менялись tests, fixtures, runtime scripts, CI, `impact_mapping.json`,
inventory или technical docs:

1. обновить generated mapping/inventory/docs в `slider-autotests`;
2. обновить или отметить затронутые командные docs в `slider-qa-docs`;
3. если `/Volumes/SliderCS/slider/slider-qa-docs` недоступен в текущей сессии,
   записать `SKIP(reason: slider-qa-docs unavailable)` и список docs-to-sync;
4. запустить `./scripts/check-agent-layer.sh` из `slider-web-control-plane`.

### После изменений в командной QA-базе знаний

Если менялись test basis, QA checklists, traceability, gaps, backlog или manual
acceptance:

1. до terminal verdict primary update остаётся во временном `.reports/`;
2. после `APPROVE/ACCEPTED` current contract идёт в `slider-qa-docs`; после
   `FAIL/BLOCKED` подтверждённые findings/history/gaps идут туда как
   non-current;
3. `slider-autotests` получает только technical link/run instruction, если это нужно
   framework users;
4. `slider-web-control-plane` получает только agent/control-plane rule, если изменился flow;
5. финальный отчёт содержит `docs_ownership_sync`.

### Публикация lifecycle policy модели тестов

| Артефакт | Владелец до acceptance | Публикация в `slider-qa-docs` после acceptance |
| --- | --- | --- |
| Lifecycle policy слоёв и conversion rules | `slider-web-control-plane` | Да, как принятая командная QA-policy без agent internals |
| Test-layer registry, runner и generated inventory | `slider-autotests` | Только technical link или summary, если нужен framework users |
| Raw migration logs, node-level classification и xfail/flaky audit | ignored `.reports/` или technical output `slider-autotests` | Нет |
| Local branch/SHA probes и промежуточные runtime logs | ignored `.reports/` | Нет |

До acceptance lifecycle policy остаётся `working-evidence-only`; она не
подменяет принятую командную истину и не открывает публикацию raw migration
logs.

### После изменений в управляющем слое агентов

Если менялись prompts, roles, skills, MCP policy или Skill Review Loop:

1. update остаётся в `slider-web-control-plane`;
2. командное summary в `slider-qa-docs` нужно только если правило влияет на
   командный QA процесс;
3. regression gate `node scripts/check-agent-prompt-regression.js` должен
   защищать новые обязательные tokens.
4. После проверки удалить завершённый implementation plan, dated work report и
   Skill Review record, если принятое решение уже отражено в active rule и
   `current-summary.md`.

## Обязательный блок финального отчёта

```yaml
docs_ownership_sync:
  ownership_model: "slider-qa-docs/slider-autotests/slider-web-control-plane"
  acceptance_status: accepted|working|rejected|blocked
  accepted_snapshot_baseline: accepted-current|not-updated|manual-update-needed|blocked
  slider_qa_docs:
    action: updated|copy-needed|not-needed|blocked|skipped
    reason:
    target_paths:
  slider_autotests:
    action: updated|kept-technical|not-needed|cleanup-needed|skipped
    reason:
    source_paths:
  codexcli:
    action: updated|governance-only|not-needed
    reason:
    source_paths:
  stale_docs:
    - path:
      status: needs-refresh|legacy-archive|delete-after-salvage
      next_action:

qa_control_baseline_check:
  codexcli_checked:
  slider_autotests_checked:
  slider_qa_docs_checked:
  accepted_snapshot:
  gitlab_runtime_checked:
  docs_ownership_sync:
  result: synced|stale|blocked|skip
```

## Правило миграции

Для существующей документации `slider-autotests` и `slider-web-control-plane` агент обязан работать по
четырём корзинам:

- `move`: перенести в `slider-qa-docs` и убрать из старого владельца;
- `copy/link`: опубликовать summary/link в `slider-qa-docs`, но оставить source
  рядом с framework или control-plane;
- `keep`: оставить только в текущем repo, потому что документ обслуживает код,
  runner или agent governance;
- `archive/delete`: архивировать или удалить после salvage pass и approval.

Нельзя удалять старые документы автоматически только потому, что они устарели:
сначала нужен salvage pass, проверка ссылок и явное решение человека.

## Правило публикации принятого состояния

1. Исследование и testing согласованного scope завершены; есть явная приёмка
   человеком. В основном маршруте Редактора успешный stage-regression обязателен.
2. Публикуется проверенная дельта принятой функциональности с точным scope,
   frontend/backend SHA, источниками требований и evidence. Полный release scope
   нужен только при назначенном release workflow, а не для каждой принятой задачи.
3. Source freshness подтверждена Graphify-first либо заранее записанным typed
   scoped fallback; дополнительные индексы не являются условием публикации.
4. QA-вики сверена с внешней Яндекс Вики по разделу выше; противоречия не скрыты.
5. Evidence очищен от секретов; raw traces и приватные payloads не публикуются.
6. Обновлены существующие страницы и функциональный каталог; устаревшие
   конфликтующие утверждения отмечены needs-refresh/non-current с причиной.

До приёмки рабочая дельта остаётся в ignored `.reports/`. Подтверждённые
findings/history/gaps при FAIL/BLOCKED публикуются отдельно как non-current,
без обновления принятого ожидаемого поведения.
