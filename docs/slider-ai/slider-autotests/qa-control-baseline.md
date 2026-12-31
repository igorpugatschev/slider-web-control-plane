# QA-control baseline

## Назначение

`qa_control_baseline` фиксирует согласованное состояние связки
`slider-web-control-plane -> slider-autotests -> slider-qa-docs`. Это не ещё один отчёт, а короткий
контракт, который показывает, какие правила применялись, чем поведение
проверено, какая командная база опубликована и какой поисковый snapshot
использовался.

Baseline нужен перед началом QA подтверждённого frozen candidate, перед
`APPROVE`/`ACCEPTED`, после принятой задачи и перед публикацией в
`slider-qa-docs`. Он отдельно фиксирует последнее принятое состояние и
проверяемый task SHA. Source evidence поступает через Graphify и `context_gate_v1`;
Принятый snapshot — необязательная compatibility metadata.

## Типы истины

Короткая формула: `slider-web-control-plane rules + slider-autotests executable coverage +
slider-qa-docs accepted knowledge + Git/GitLab/runtime live state +
Graphify/context_gate_v1 receipts`.

| Тип истины | Владелец | Что хранит | Чем проверять |
| --- | --- | --- | --- |
| Правила | `slider-web-control-plane` | prompts, skills, roles, MCP governance, gates | `node scripts/check-agent-prompt-regression.js`, `./scripts/check-agent-layer.sh` |
| Исполняемое покрытие | `slider-autotests` | автотесты, fixtures, inventory, mapping, runtime evidence | pytest collect/run, `scripts/test_inventory.py`, `check-slider-autotests.sh` |
| Принятая командная база | `slider-qa-docs` | требования, чек-листы, тест-кейсы, traceability, gaps | acceptance gate, freshness metadata, links to tests/manual gaps |
| Live-состояние | Git/GitLab/runtime | branch, SHA, MR, CI, deploy, olddev evidence | `git status`, `git diff`, выбранный GitLab evidence channel, runtime checks |
| Source context | Graphify | source SHA, fingerprint, graph pointers и ограничения | `node scripts/graphify-workspace.mjs --ensure <repo>`, реальные tool receipts в `context_gate_v1`, exact source verification |

## Контракт

Ниже сохранена legacy форма для совместимости с consumers; имена машинных полей
этой документной правкой не меняются. Блок `accepted_snapshot` и поле
`qa_control_baseline_check.accepted_snapshot` — optional compatibility metadata:
если канал не используется, укажите `SKIP(maintenance не назначен)` в текстовом
check-поле, не создавая фиктивный snapshot. Graphify receipts записываются в
существующий task `context_gate_v1` по `graphify-first`.
Stage/prod-поля ниже применяются только к назначенному stage/release scope;
они не требуют checkout stage и не подменяют frozen task SHA в task state.

```yaml
qa_control_baseline:
  created_at:
  purpose:
  status: accepted|draft|stale|blocked
  codexcli:
    branch:
    sha:
    rules_version:
    changed_paths:
  slider_autotests:
    branch:
    sha:
    test_inventory:
    impact_mapping:
    runtime_evidence:
    framework_portability:
      status: verified|blocked|not-evaluated
      ai_required: false
      codexcli_required: false
      dependency_snapshot:
      windows_clean_clone:
      macos_clean_clone:
      linux_clean_clone:
      manual_collect:
      api_smoke:
      ui_smoke:
      pyramid_layer_registry:
      functional_component_registry:
      unclassified_pyramid_layer:
      multiple_primary_layers:
      unclassified_product_component:
      all_file_function_selection:
      layer_selection:
      component_selection:
      combined_selection:
      blockers:
  product_repositories:
    - path:
      prod_sha:
      stage_sha_before_index:
      local_stage_sha:
      indexed_source_sha:
      stage_sha_after_index:
      release_diff_range:
      merge_base:
      prod_stage_relation: synced|prod-hotfix-gap|diverged|unknown
      stage_stable_during_index: yes|no|unknown
      final_branch: stage
  test_layer_model:
    registry_sha:
    total_nodes:
    prod_regression:
    stage_delta:
    known_issues:
    quarantine:
    prod_safe:
    unclassified:
    runtime_target: local-pytest-to-olddev
    status: draft|verified|blocked
  slider_qa_docs:
    branch:
    sha:
    published_sections:
    acceptance_gate:
  accepted_snapshot:
    snapshot_file: configs/slider-ai/accepted-editor-snapshots.json
    snapshot_id:
    indexed_projects:
    snapshot_role: deployed-stage-under-test|accepted-stage
    branch: stage
    deployed_stage_sha: unknown|<deployed-stage-sha>|multi-repo-map
    deployed_stage_shas:
    last_accepted_stage_sha: unknown|not-established|<accepted-stage-sha>|multi-repo-map
    last_accepted_stage_shas:
    accepted_at:
    indexed_at:
    prod_shas:
    release_diff_ranges:
    deploy_confirmation: telegram-success|missing|blocked
    qa_status: candidate|accepted|rejected|blocked
    index_status: current|stale|failed
    watcher: active|external-active|unknown
    watcher_state: active|external-active|unknown
    telemetry_status: consistent|status-auto-starts-watcher|external-watcher-observed|transport-closed|not-checked
    readonly_inspector: used|not-used|blocked
  editor_artifact_identity:
    required: yes|no
    result: pass|blocked|skip
    gitlab_stage_sha:
    indexed_source_sha:
    runtime_artifact_evidence:
    reason:
  gitlab:
    channel: native-mcp|git-readonly-fallback
    fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable
    preflight: pass|blocked|not-available-via-fallback
    projects:
      - project:
        prod_ref: prod
        prod_sha:
        stage_ref: stage
        stage_sha_before_index:
        stage_sha_after_index:
        related_mrs:
        release_diff_range: prod_sha..stage_sha_after_index
    pipeline_evidence: optional|available|not-found|not-checked
  runtime:
    environment:
    deploy_confirmation: telegram-success|missing|blocked
    test_runs:
    manual_evidence:
  docs_ownership_sync:
    status: synced|stale|blocked|skip
    reason:
```

`last_accepted_stage_sha: not-established` означает, что для product source ещё
нет принятого `stage` baseline. Текущий deployed candidate при этом можно
индексировать для QA, но нельзя публиковать как принятую командную истину.

`native-mcp` является обязательным первичным каналом GitLab evidence.
`git-readonly-fallback` допустим только при доказанной технической
недоступности MCP tools/transport, включая `401`, `403` или failed identity/project
preflight, и ограничен read-only remote refs/source sync/exact diff.
Если оба канала не доказывают необходимые refs, результат — infrastructure blocker.

Перед source analysis выполните `node scripts/graphify-workspace.mjs --ensure <repo>`:
check → один refresh stale/missing → recheck, затем Graphify query и exact read.
При failure заранее фиксируется typed scoped fallback; result-missing свежего
графа не требует refresh. Проверяются frozen task SHA и fingerprint; checkout
на stage ради source gate запрещён. `prod..stage` применяется только для
назначенного release-анализа. MR/commits объясняют происхождение изменений.
Pipeline optional; подтверждение версии runtime обязательно до зависимого testing:
для Editor — точные frontend/backend SHA, readiness и receipt выбранного маршрута
(terminal build для olddev либо предусмотренный локальным маршрутом receipt).
Source analysis, verdict и принятая публикация не зависят от legacy-индексов. При REJECT
`slider-qa-docs` не обновляется.

## Принятый baseline модели слоёв

Следующие датированные записи до раздела «Правила применения» — историческое
evidence. Их SHA, схемы и результаты не обновляются под новый маршрут; старые
устаревшие follow-up об индексах не назначают обязательный gate новым QA-задачам.

Техническая модель принята пользователем 2026-07-14. После `APPROVE` вручную
обновлены product collections до зафиксированных `stage` SHA, выполнен
telemetry gate и опубликована командная инструкция. Более новые непринятые
коммиты Editor/Flask не включены в snapshot.

```yaml
task_7_accepted_baseline:
  recorded_at: 2026-07-14
  status: accepted
  codexcli:
    branch: codex/prod-stage-test-model-bootstrap
    implementation_sha: 024ef3248f7ea6d2298d93767db0a2eac99eeb3a
  slider_autotests:
    branch: codex/prod-stage-test-model-bootstrap
    sha: 31c65ec1c35eedbc6b023695f9ccb0ffd48ff809
  slider_qa_docs:
    branch: codex/prod-stage-test-model-onboarding
    sha: be4f00843ce0a9cc2dd3b54f8af6760dc31d4479
    published_sections:
      - docs/onboarding/autotest-layers.md
    acceptance_gate: APPROVE технической модели автотестов Task 7, 2026-07-14
  test_layer_model:
    registry_sha: 31c65ec1c35eedbc6b023695f9ccb0ffd48ff809
    total_nodes: 1579
    prod_regression: 1464
    stage_delta: 115
    known_issues: 0
    quarantine: 0
    prod_safe: unknown
    unclassified: 0
    invalid: 0
    orphan_rules: 0
    runtime_target: local-pytest-to-olddev
    status: verified
  accepted_snapshot:
    snapshot_id: accepted-stage-2026-07-14-task-7
    snapshot_role: accepted-stage
    branch: stage
    accepted_stage_sha: multi-repo-map
    accepted_stage_shas:
      slider-ai-dashboard-frontend: a9fcccdabd2426f851783449af4b764c4f9739be
      slider-ai-frontend-landing: 0db0951bd73f457adf44f3cb5ccd5d619a9fcb70
      web_search_yandex: 1c8696a668cb41698e5885b7e13b245ea28b3b7b
      pptx-converter-service: 1034ee0fa3b55a959f7dd3abfa2bb183f64c76bf
      slider-web-editor: 1e897a20a63d93c3839ca8ec52101f5874424f3a
      flask-slider-webeditor: 3d5ddea8a5c9d587071b117dcf9e6fd77680eecd
    accepted_at: 2026-07-14
    indexed_at: 2026-07-14
    prod_shas:
      slider-ai-dashboard-frontend: 215cd29f5ecfd250114aa6959e7186dcc55720eb
      slider-ai-frontend-landing: c20c853d21090ca8967bcec6c7587d696d6e3453
      web_search_yandex: 0a332fdd2cd91ecbadd81fa798abe153eec28e01
      pptx-converter-service: 3e1b525951cbffd925d0393d844541c90512e783
      slider-web-editor: f7a2e072c3b09d41ed8550f229f3c36bc73063a4
      flask-slider-webeditor: f82db7c56d819d2a73ccf2a0f7d50d8447b1a978
    diff_ranges:
      slider-ai-dashboard-frontend: 215cd29f5ecfd250114aa6959e7186dcc55720eb..a9fcccdabd2426f851783449af4b764c4f9739be
      slider-ai-frontend-landing: c20c853d21090ca8967bcec6c7587d696d6e3453..0db0951bd73f457adf44f3cb5ccd5d619a9fcb70
      web_search_yandex: 0a332fdd2cd91ecbadd81fa798abe153eec28e01..1c8696a668cb41698e5885b7e13b245ea28b3b7b
      pptx-converter-service: 3e1b525951cbffd925d0393d844541c90512e783..1034ee0fa3b55a959f7dd3abfa2bb183f64c76bf
      slider-web-editor: f7a2e072c3b09d41ed8550f229f3c36bc73063a4..1e897a20a63d93c3839ca8ec52101f5874424f3a
      flask-slider-webeditor: f82db7c56d819d2a73ccf2a0f7d50d8447b1a978..3d5ddea8a5c9d587071b117dcf9e6fd77680eecd
    watcher: stopped
    watcher_state: inactive
    telemetry_status: consistent
    status: current
    pre_gate_note: project-level telemetry была ненадёжной; итоговый global status показал отсутствие watcher-ов
    post_gate: все девять watcher-ов явно остановлены; повторный global status пуст; лишние MCP-пары завершены; app-server восстановил одну штатную idle-пару
    editor_index:
      guard: MAX_FILE_SIZE_MB=3
      excluded_generated_file: src/packages/chart/slider-chart-editor.js
      files: 1589
      generated_chunks: 2746
      collection_chunks: 6191
      graph: 1574 files / 4471 edges
  live_drift:
    slider-web-editor: local/origin stage e6f5762d9b1bf13ac0fdb52a637f388716eeb044 новее принятого snapshot
    flask-slider-webeditor: origin/stage 4c034ac2186fd87406ecf510109279dbe07ee390 новее принятого snapshot; local stage оставлен на принятом SHA
  docs_ownership_sync:
    status: synced
    reason: командная модель опубликована после APPROVE и ручного accepted-stage update
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: accepted-stage current
    gitlab_runtime_checked: SKIP(Task 7 проверяет техническую модель, не release runtime)
    docs_ownership_sync: synced
    result: synced
```

## Post-integration runtime gate 2026-07-14

```yaml
post_integration_runtime_2026_07_14:
  status: blocked
  integration:
    slider_autotests:
      branch: develop
      runtime_sha: fb8ecee
      documentation_sha: 6216cda
    codexcli:
      branch: main-web
      integration_sha: c0e2dfc
    slider_qa_docs:
      branch: codex/qa-docs-bootstrap-inventory
      integration_sha: ca17852
  test_layer_model:
    registry_sha: fb8ecee
    inventory_prod_regression: 1464
    runtime_selected: 711
    passed: 607
    failed: 28
    skipped: 86
    errors: 0
    prod_safe: false
  runtime:
    target: https://staging.example.internal
    junit: /private/tmp/prod-regression-2026-07-14.xml
    junit_sha256: 3ab5ccb788c85bd3d50a99435c4318e9f01c9d461377b66c30b7339510cf5172
    evidence_commit: c0e2dfc
    evidence_retention: historical runtime summary доступен через git history slider-web-control-plane
    failure_triage: 11 PRODUCT + 3 TEST + 14 UNKNOWN; 8 UNKNOWN are ENV candidates
    skip_triage: 10 physical guards + 44 contract + 19 setup/data + 1 rate-limit + 12 applicability/manual candidates
    report_retention: raw report удалён после переноса открытого долга в Skill Review summary
  docs_ownership_sync:
    slider_autotests_technical_docs: updated
    codexcli_control_plane: updated
    slider_qa_docs: SKIP(runtime debt is not accepted team knowledge)
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: accepted-stage current; MCP transport unavailable in this session
    gitlab_runtime_checked: SKIP(local integration and runtime scope)
    docs_ownership_sync: synced-with-skip
    result: blocked
```

Task 7 добавил три meta-теста runner-а, поэтому текущая проверенная partition
отличается от исторической partition Task 5 на три framework nodes:
`1579 = 1464 prod_regression + 115 stage_delta`.

На момент принятия Task 7 `prod_safe` оставался `unknown`. После controlled
olddev run 2026-07-14 он равен `false`: зафиксированы 28 failures и 76
фактических runtime skips, требующих remediation decision.

## Targeted QA shadow integration baseline 2026-07-17

```yaml
targeted_qa_shadow_integration_2026_07_17:
  recorded_at: 2026-07-17
  status: synced
  integration:
    slider_autotests:
      branch: develop
      sha: 45f5fbb3ab6da343572ed05566f033181be38e3f
      approved_source_sha: e4f17d27cedbcf466e055b8443ddcd68c0485fbc
    codexcli:
      branch: main-web
      implementation_sha: dfeaf2d986cd5013cb2fc72eac9c597a111f6f34
      owner_fix_sha: 3afffad8a05c4f9b11f168f94bf8819cc8a7b3aa
      baseline_record: this_commit
    slider_qa_docs:
      branch: main
      sha: 88d19e7dab052151269163e668264d5f5b75adec
      owner_fix_sha: 005c66b7ef150efdf8a765ab804aaec95b9ebbf1
  rollout:
    mode: shadow
    strict_approval: null
    strict_activation: forbidden
  gates:
    slider_autotests:
      contract_tests: 248 passed
      collection: 1782
      inventory: PASS
      lifecycle_inventory: PASS
      impact_mapping: 109 tests / 157 endpoints
      regression_neutrality_migration: PASS
      prohibited: 0
      unexplained_added_nodes: 0
      unexplained_removed_nodes: 0
      unclassified: 0
      orphaned_registry_nodes: 0
    codexcli:
      check_agent_layer: PASS
      control_plane_tests: 461 passed
    slider_qa_docs:
      checker_contract_tests: 16 passed
      direct_linked_worktree_check: PASS
      text_block_chains: 4
      confirmed_gaps: 57
    aggregate:
      command: ./scripts/check-agent-layer.sh
      manual_collect_bypass: no
      result: PASS
  docs_ownership_sync:
    status: synced
    reason: framework, control-plane contracts и принятая командная QA-база интегрированы в репозитории-владельцы
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: SKIP(индексы implementation worktree были проверены независимым аудитом; автоматическое обновление после merge не запускалось)
    gitlab_runtime_checked: SKIP(интеграция shadow framework не меняет product runtime)
    docs_ownership_sync: synced
    result: synced
```

## Functional и quality catalog integration baseline 2026-07-23

```yaml
functional_quality_catalog_integration_2026_07_23:
  recorded_at: 2026-07-23
  status: integrated-with-index-gap
  integration:
    codexcli:
      branch: codex/local-agent-managed-environment
      implementation_sha: 66640adc230d17014d9ba9dad190335930c4f373
      baseline_record: this_commit
    slider_autotests:
      branch: develop
      sha: 233999ec33d07d8aa5638199a7d694bf4ad27860
      functional_catalog_commit: 18060e1737dbd5dc9b24fe6d19c7c64752f86016
      quality_catalog_commit: 233999ec33d07d8aa5638199a7d694bf4ad27860
    slider_qa_docs:
      branch: main
      sha: e44dbcef6fdac68c304ef15d4bc3dfbd1d0cab03
  gates:
    aggregate:
      command: ./scripts/check-agent-layer.sh
      orchestrator_tests: 645 passed
      inventory_tests: 18 passed
      collection: 1802
      impact_mapping: 111 test files / 160 endpoints
      qa_docs_check: PASS
    regression_neutrality:
      prohibited_permanent_matches: 0
      unexplained_added_nodes: 0
      unexplained_removed_nodes: 0
      unclassified: 0
      functional_scenario_set_preserved: true
  docs_ownership_sync:
    status: synced
    reason: functional, Security и Performance contracts опубликованы владельцами
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: stale
    gitlab_runtime_checked: SKIP(catalog integration не меняет product runtime)
    docs_ownership_sync: synced
    result: stale
    next_action: refresh source context before task-isolated pilots
```

## QA knowledge retention integration baseline 2026-07-24

```yaml
qa_knowledge_retention_integration_2026_07_24:
  recorded_at: 2026-07-24
  status: synced
  repositories:
    slider_qa_docs:
      branch: main
      sha: 577eb48
    codexcli:
      branch: main-web
      baseline_record: this_commit
    slider_autotests:
      branch: develop
      sha: 92ce176
  knowledge:
    requirements: 46
    requirement_versions: 47
    product_decisions: 11
    findings: 14
    coverage_scenarios: 51
    unclassified_scenarios: 0
    canonical_sha256: 4609f2b199c6260bf18070c441e9cf6ff81471f79c6f7ab84fdb2da476553369
  migration:
    source_files: 133
    knowledge_items: 72
    rejected_analysis_packages: 0
    pending_files: 0
    missing_items: 0
    unresolved_duplicates: 0
    result: PASS
  gates:
    aggregate_control_plane: 674 passed
    collection: 1810
    inventory: 18 passed
    impact_mapping: 113 tests / 161 endpoints
    qa_docs: PASS
    independent_review: READY
  docs_ownership_sync:
    status: synced
    reason: канонические знания находятся в slider-qa-docs, исполняемое покрытие в slider-autotests, enforcement в slider-web-control-plane
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: SKIP(автоматический refresh после merge не запускался)
    gitlab_runtime_checked: SKIP(изменения относятся к QA-control и не меняют product runtime)
    docs_ownership_sync: synced
    result: synced
```

## Baseline Renewal integration baseline 2026-08-09

```yaml
baseline_renewal_integration_2026_08_09:
  recorded_at: 2026-08-09
  status: accepted-with-snapshot-follow-up
  acceptance_scope: QA-control, executable coverage and accepted framework knowledge; not a product release verdict
  repositories:
    codexcli:
      branch: codex/telegram-session-channels
      baseline_record: this_commit
    slider_autotests:
      branch: develop
      sha: 8005028caff6f0bda08504f05efd06f4f88d7053
      remote: origin/develop
    slider_qa_docs:
      branch: main
      sha: 7ef64e307b02c5b614f3c893808c674452464325
      remote: origin/main
      published_sections:
        - docs/test-basis/editor-baseline-renewal.md
        - docs/traceability/automation-coverage-map.md
        - docs/traceability/test-basis-index.md
  executable_inventory:
    pytest_nodes: 1904
    prod_regression: 1755
    stage_delta: 149
    known_issues: 0
    quarantine: 0
    unclassified: 0
    test_files: 129
    impact_mapping_endpoints: 163
  validation:
    targeted_delivery_run: 46 passed, 1 xfailed
    pre_commit_collection: 1904 tests collected
    qa_docs_check: PASS
    qa_knowledge_check: PASS
    qa_docs_contract_tests: 21 passed
    unclassified_scenarios: 0
    secrets_check: PASS
  docs_ownership_sync:
    status: synced
    acceptance_status: accepted
    slider_qa_docs: accepted task-neutral regression surface and gaps
    slider_autotests: canonical tests, helpers, mappings and generated inventories
    codexcli: cross-repo baseline and governance only
  accepted_snapshot:
    passport_validation: PASS
    automatic_update: not-run
    editor_snapshot_role: deployed-stage-under-test
    flask_editor_snapshot_role: deployed-stage-under-test
    status: manual-update-needed
    reason: framework/docs integration не изменяет product stage; candidate snapshots нельзя автоматически объявлять accepted-stage
  gitlab_runtime:
    repository_refs: verified
    product_deployment_gate: SKIP(эта фиксация не является product release verdict)
  artifact_cleanup:
    status: clean
    reason: permanent knowledge опубликовано у владельцев; task reports и raw evidence не добавлялись
  qa_control_baseline_check:
    codexcli_checked: yes
    slider_autotests_checked: yes
    slider_qa_docs_checked: yes
    accepted_snapshot: manual-update-needed
    gitlab_runtime_checked: repository-refs-only
    docs_ownership_sync: synced
    result: stale
    accepted_follow_up: отдельный manual product snapshot/deployment gate до следующего product verdict
```

## Правила применения

1. Нельзя считать актуальным только один слой. Если менялись правила в
   `slider-web-control-plane`, тесты в `slider-autotests` или командная база в `slider-qa-docs`,
   baseline должен показать состояние остальных слоёв.
2. `slider-qa-docs` обновляется только после acceptance. До этого baseline
   может иметь `status: draft`, но не должен публиковать черновик как командную
   истину.
3. `slider-autotests` является доказательным слоем: новые требования и кейсы должны
   иметь связь с автотестом, manual-only причиной или backlog автоматизации.
4. `slider-web-control-plane` является управляющим слоем: если изменился flow, prompt, skill или
   MCP policy, это фиксируется как rule change и защищается regression gate.
5. Graphify — основной source context: `--ensure`, query и receipts в
   `context_gate_v1`.
6. Git/GitLab/runtime evidence проверяет live-состояние и не заменяет
   source context или исполняемое pytest/runtime evidence.

## Минимальный gate перед verdict

```yaml
qa_control_baseline_check:
  codexcli_checked:
  slider_autotests_checked:
  slider_qa_docs_checked:
  accepted_snapshot:
  gitlab_runtime_checked:
  docs_ownership_sync:
  result: synced|stale|blocked|skip
```

`PASS`, `APPROVE` или `ACCEPTED` допустимы только если `result: synced` либо
gaps явно приняты в `PASS WITH GAPS`/`ACCEPTED WITH FOLLOW-UP`.

## Drift-сценарии

| Сценарий | Статус | Действие |
| --- | --- | --- |
| `slider-autotests` изменён, но inventory/mapping/docs не обновлены | `stale` | обновить generated artifacts или записать `SKIP(reason)` |
| `slider-qa-docs` обновлён без acceptance evidence | `blocked` | откатить из командной базы или перевести в draft/work report |
| `slider-web-control-plane` prompt изменён без regression guard | `stale` | добавить token/check и прогнать `check-agent-layer.sh` |
| Graphify receipt не совпадает с frozen task SHA/content | `stale` | `--ensure` для нужного repo; при failure scoped fallback, без переключения checkout |
| GitLab/runtime показывает другой SHA, чем baseline | `stale` | обновить baseline или остановить verdict |

## Definition of Done

- `qa_control_baseline_check.result` заполнен.
- `docs_ownership_sync` заполнен или есть `SKIP(reason)`.
- Связка `slider-web-control-plane -> slider-autotests -> slider-qa-docs` согласована по SHA/веткам
  или drift явно описан.
- `context_gate_v1` содержит Graphify receipts либо доказанный scoped fallback;
  legacy `accepted_snapshot` optional и не заменяет этот gate.
- Для Editor/assets задач доказаны frozen frontend/backend SHA, соответствие
  подтверждённому deploy и runtime artifact identity. Stage SHA требуется только
  для назначенного stage-regression.
- Read-only inspector, если использовался, не выполнял index/update/delete.
- Git/GitLab/runtime evidence подтверждает live-состояние задачи.
