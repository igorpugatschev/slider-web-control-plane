# Входное условие: подготовка пользователя

Основной путь — существующая ветка разработчика с frozen SHA, одна задача
на runtime. См. ../../prompts/slider-qa-branch-deploy-testing.md и
../../references/qa-batch-contract.md. В slider-web-editor запрещено создавать
ветки, worktree или файлы. Ветка QA-задачи относится к `slider-autotests`.

`stage_merge_confirmation: CONFIRMED` нужен только для уже смерженного
legacy-пути `deploy_source: stage`. Отсутствие merge не блокирует branch QA.
До runtime обязательны точный source/deployed SHA и подтверждённый deploy.
Владение olddev сохраняется от начала сборки до окончания тестов; таймаут
запроса не доказывает остановку сборки и не разрешает следующий deploy.

Product source читается без authored edits. Ветки разработчиков не изменяются.
Merge в stage выполняет пользователь; автоматический revert запрещён.

Перед вердиктом проверяются `related_tasks` карточки и ссылки на другие задачи
в описании и чате. Работа может вестись на ветке связанной задачи (пример —
27798 на линии 28010/28024), и это фиксируется как намеренная линия разработки.
Подтверждённый конфликт merge с `stage` является технической остановкой задачи:
`execution.status: BLOCKED`,
`execution.technical_blocker: BLOCKED_MERGE_CONFLICT`; задача возвращается
разработчику и не продвигается до исправления. Это не product `FAIL`.

Перед сменой задачи Controller сохраняет checkpoint: task ID, stage/deployed
SHA, verdict, подтверждённые дефекты, terminal status всех обязательных
сценариев, активную ветку и commit автотестов, remote readback, cleanup и trigger
возобновления. Незакрытая ветка автотестов при FAIL остаётся active и не
объединяется с `main` без явного `COMMIT_MERGE_PUSH`.

`context-review` использует тот же state и intake, заканчивается результатом
`READY_FOR_TESTING_AFTER_DEPLOY | NEEDS_CLARIFICATION | CONTEXT_BLOCKED`, не
product verdict. Не выполняет QA_RUN_PREPARATION, runtime, создание task-ветки,
автоматизацию или delivery даже при ON_PASS. Уже выполненный merge не мешает
этому режиму и не заменяет готовность контекста; повторный merge/revert не нужен.
Доступный точный MR/task SHA проверяется read-only по разделу 1 основного
prompt. После уточнений повторяется только delta-review.

Запуск может отдельно содержать:

```yaml
automation_approval: PROPOSE_ONLY | IMPLEMENT
delivery_approval: NONE | COMMIT_ONLY | COMMIT_MERGE_PUSH | ON_PASS
acceptance_approval: NONE | ACCEPTED | ON_PASS
runtime_workers: 1
```

`IMPLEMENT` разрешает task-owned ветку текущего scope в `slider-autotests`.
`scripts/prepare-slider-autotests-task-branch.sh <task-id>` работает в текущем
проекте. При возврате команда переиспользует ту же ветку и вливает свежий
`origin/main`; перед паузой `--park` сохраняет закоммиченную ветку в GitLab.

В `testing` до **первого task-specific pytest**, включая пробный и регрессионный
запуск, Controller последовательно: (1) фиксирует `context_gate_v1` с target/indexed SHA, доказательством свежести и
фактическими Graphify tool receipts; (2) создаёт или переиспользует
`codex/qa-<task-id>` указанным выше скриптом; (3) сверяет
source/deployed SHA. Task-specific pytest запускается только через
`node scripts/run-slider-qa-task-tests.mjs`, даже если тесты пока не изменяют
репозиторий. `--worktree` указывает корень checkout на ветке этой карточки.
Framework unit/contract tests, не привязанные к продуктовой задаче, этим
launcher не ограничиваются.

Launcher читает ignored JSON evidence, например
`.reports/slider-qa-run/<task-id>.json`: `task_id`,
`context_gate_v1.{target_repository,target_sha,indexed_sha,freshness_evidence,
channel,tool_receipts[]}` и
`deployment.{component,mode,source_sha,deployed_sha}`. Receipt содержит
`tool`, `project_path`, `receipt_ref`; пустое поле или несовпадение SHA
блокирует запуск. Для `editor` дополнительно нужны
`deployment.status=success` и `deployment.receipt=build:<id>`; при
`deployment.mode=stage-auto-deploy` нужны `deployment.status=success`,
`deployment.build_receipt=build:<id>`, непустой `deployment.receipt` и
`deployment.evidence_ref` со ссылкой на подтверждение авто-деплоя стенда.
Для прочих сервисов `mode=stage-auto-deploy` и точный stage SHA, отдельное
сообщение сборки не требуется. Файл является ссылкой на проверенные
evidence, не заменяет проверку подлинности receipts Controller-ом.

Для Редактора обязателен `source_model.repos` с обеими половинами монолита:
`["slider-web-editor", "flask-slider-webeditor"]` (смежные репозитории можно
добавлять). Поле отсутствует, содержит только одну половину или помечено
`source_model.incomplete: true` — запуск блокируется как
`INCOMPLETE_SOURCE_MODEL`: вердикт по монолиту без второй половины неполон.

Для назначенного локального testing допускается `mode=testing` и
`deployment.mode=docker-sandbox`: профиль `docker-local`, loopback origin,
image ID/receipt, source/deployed SHA и runtime/readiness evidence по указанному
выше маршруту. Launcher устанавливает BASE_URL/UI_BASE_URL песочницы.
Такой receipt не разрешён для mode=stage-regression и не подтверждает olddev.

```sh
node scripts/run-slider-qa-task-tests.mjs \
  --task <task-id> --owner <codex|opencode> \
  --worktree <корень-checkout> --evidence .reports/slider-qa-run/<task-id>.json \
  -- .venv/bin/python -m pytest <task-tests>
```

Полная семантика параметров и условия delivery заданы в
`../../references/slider-qa-task-state.md#разрешения-и-delivery`.
Отсутствующие approvals означают NONE; текст и параметры с противоречивыми
разрешениями требуют уточнения до delivery, не до разрешённого QA.
`task` нормализуется в `tasks: [task]`; одновременно `task` и `tasks` запрещены.
Дублирующийся ключ, форма в скобках или висячая скобка (`mode: [context-review]`,
`mode: context-review]`) и Bitrix ID без разрешимого канонического URL требуют
`NEEDS_CLARIFICATION` до intake по
`../../references/slider-qa-task-state.md#нормализация-входа`.
Зависимые шаги исследовательского product runtime и смена candidate строго
последовательны; независимые запросы и проверки проектируй асинхронными.
`runtime_workers` задаёт лимит конкретного прогона, не всех задач и сессий.
Для конкурентного прогона фиксируй изоляцию и readiness на выбранном числе workers;
соблюдай явный пользовательский лимит. Smoke не разрешает новый scope или deploy.
