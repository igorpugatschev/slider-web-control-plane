# Команды разработки и проверки

Корневого build-раннера нет: проверки запускаются точечно из корня репозитория.
Каталог перенесён из `AGENTS.md`, чтобы правила агента оставались короткими;
источник истины по назначению команд — этот файл.

- `./scripts/check-agent-layer.sh` — smoke gate управляющего слоя; `--cross-repo` добавляет сверку трёх QA-control репозиториев.
- `node scripts/qa-agent-eval.mjs --questions` — получить ситуации без ключа; `node scripts/qa-agent-eval.mjs .reports/answers.json` — оценить ответы; `node --test scripts/tests/test-qa-agent-eval.mjs` — проверить оценщик. [Методика и границы пилота](qa-agent-evaluation.md).
- `node scripts/finalize-control-plane-change.mjs` — обязательная финализация перед `git add`: agent-flow codemap, docgraph, основная codemap и проверки.
- `node scripts/deliver-control-plane-change.mjs --paths-file <JSON> --message <commit>` — доставка выбранных целых файлов через изолированный снимок с finalizer, gates и push; [контракт](isolated-control-plane-delivery.md).
- `node scripts/setup-pycharm-project.mjs [--check|--apply]` — локальная настройка JetBrains IDE: excludes, SDK из `.venv`, run configurations, плагин OpenCode V2 UI; `--check` — гейт (код 1 при drift).
- `./scripts/install-git-hooks.sh` — подключить tracked pre-commit (только read-only `--check --fast --staged`).
- `node scripts/update-codexcli-codemap.mjs` — перегенерировать карту `slider-web-control-plane`; проверка — `node scripts/check-codemap.js`.
- `npm test --prefix qa-agent-methodology` — gate методологической базы; при `CODEMAP DRIFT` сначала `npm run codemap:write --prefix qa-agent-methodology`.
- `node scripts/check-agent-prompt-regression.js` — регрессия prompts и skills.
- `./.venv/bin/python scripts/check_agent_metadata.py` — проверить YAML-frontmatter промтов и навыков по существующим реестрам промтов и навыков.
- `node scripts/agent-telemetry-retrieval.mjs --session ses_... --source-id ID --query-hash SHA256 --result-count N --latency-ms X --status completed --channel slider-context` — записать model-facing факт выборки контекста: только ID, хеши, счётчики и задержка, без текста и путей; канал — `slider-context`, `graphify`, `qa-docs`, `qa-knowledge`, `filesystem` или `other`.
- `node scripts/agent-telemetry-bind.mjs --session ses_... --task ID --evidence-ref REF [--phase ...]` — явная привязка сессии контроллером; без неё `task_id` в телеметрии остаётся null.
- `node scripts/agent-telemetry-bind.mjs --measure --session ses_... --task ID --phase PHASE --qa-run-id RUN` — прочитать накопленные метрики этапа без смены привязки. [Правила пилота RAG](slider-ai/qa-knowledge-mcp.md).
- `./.venv/bin/python scripts/slider_context_qa_lifecycle.py --home PATH` — детерминированный `start`/`complete` QA-этапа из JSON stdin: только профильный `start_qa_stage`, а при завершении — проверка checkpoint/evidence и порядок snapshot → rebase → checkpoint → complete.
- `./.venv/bin/python scripts/slider_context_service_control.py start|status|stop [--home PATH]` — запустить отделённый локальный `slider-context`, проверить его реальным storage-health запросом или безопасно остановить; основной агентский lifecycle вместо foreground-процесса в bounded shell.
- `./.venv/bin/python scripts/qa_knowledge_query.py status|facts|docs|tests|bundle ...` — переносимый read-only facade: нормализованные факты, принятые QA-документы и каталог автотестов без копирования знаний; свежесть и typed gaps обязательны.
- `./.venv/bin/python scripts/slider_rag.py search|context 'вопрос' [--mode AUTO|FAST|STANDARD|DEEP]` — поиск в опубликованных снимках и переход к тестам; [права и проверка версий](slider-ai/qa-knowledge-mcp.md).
- `./.venv/bin/python scripts/slider_rag_explore.py 'символ или тема' [--task-id ID] [--isolated ID --sha SHA]` — [теневое исследование кода и QA](slider-ai/qa-knowledge-mcp.md#связанный-контекст).
- `./.venv/bin/python scripts/slider_rag_affected.py BASE HEAD [--isolated ID] [--task-id ID] [--topic 'термины']` — [кандидаты регресса по изменениям](slider-ai/qa-knowledge-mcp.md#кандидаты-регресса).
- `./.venv/bin/python scripts/slider_rag_scip.py slider-web-editor|flask-slider-webeditor|slider-autotests SHA` — [локальный эксперимент SCIP](slider-ai/qa-knowledge-mcp.md#эксперимент-scip), только вне активного прогона.
- `./.venv/bin/python scripts/slider_rag_compare.py BASE HEAD --topic 'термины' [--scip]` — [сравнение B/C/D](slider-ai/qa-knowledge-mcp.md#измерения-пилота) на общем снимке.
- `./.venv/bin/python scripts/slider_rag_impact.py --id ID` или `--diff BASE HEAD` — [связи и кандидаты в регресс](slider-ai/qa-knowledge-mcp.md#межрепозиторные-связи).
- `./.venv/bin/python scripts/slider_rag_impact.py --id ID --task-branch` — [теневое сравнение с веткой автотестов](slider-ai/qa-knowledge-mcp.md#теневое-сравнение-ветки-задачи).
- `./.venv/bin/python scripts/slider_rag_impact.py --diff BASE HEAD --editor PATH --editor-registry FILE --topic 'термины задачи'` — поиск по изолированной версии редактора и подбор похожих сценариев. `--topic` работает и с `--id ID`.
- `./.venv/bin/python scripts/slider_e5_setup.py` — [установка и проверка локального кодировщика](slider-ai/qa-knowledge-mcp.md#локальное-сравнение-e5).
- `./.venv/bin/python scripts/slider_e5.py .reports/e5.json` — [сравнение ранжирования принятых документов](slider-ai/qa-knowledge-mcp.md#локальное-сравнение-e5).
- `./.venv/bin/python scripts/qa_task_watchdog.py --task-id ID [--session ses_...] [--state-dir PATH]` — read-only watchdog процессных метрик QA-сессии: `OK`, `QA_THROUGHPUT_EXCEEDED` или `NO_TASK_BINDING`; правило — `slider-ai/slider-autotests/qa/qa-testing-throughput-contract.md`.
- `./.venv/bin/python scripts/qa_knowledge_measure.py [--samples N] [--task ID] [--phase PHASE] [--limit N] [--output PATH]` — read-only протокол измерений `qa-knowledge`: control/candidate/control, медиана по ≥6 прогонам, `ACCEPT` только при обыгрыше обоих контролей без потери результатов >3%; отчёт — `.reports/tool-health/`.
- `./.venv/bin/python scripts/sync-agent-client-environment.py --check` — сверка
  проектных MCP и личных навыков Codex с OpenCode; `--apply` обновляет только
  локальные подключения Codex и добавляет ссылки на недостающие личные навыки.
- `node scripts/tests/<test>.mjs` — точечный node-тест, например `test-agent-execution-policy.mjs`.
- `node scripts/grace7-pilot.mjs enable|disable|daily` — включение повторного пилота с 21.12.2026 (+07), отключение и суточный срез; `sync <ID> <phase> <run>` сверяет текущее основание, `before <ID> <phase> <run> [SCN-ID ...]` проверяет ручной запуск, `event` принимает внутреннее событие JSON из stdin. Порядок — [промты 15–17](../grace7-pilot-prompts.md).
- `node scripts/qa-expectations.mjs validate|precheck|list <expectations.json> [--task-state state.json]` — реестр ожиданий: структурная проверка, mental-test pre-check против task-state и фильтрация по requirement/status; контракт — `slider-ai/slider-autotests/qa/agent-evidence-contract.md`.
- `node scripts/qa-evidence-ledger.mjs append|verify|query|latest <ledger.jsonl> ...` — append-only evidence журнал с seq/basis: запись, проверка инвариантов и полноты expectations, фильтрация и последние записи; контракт — `slider-ai/slider-autotests/qa/agent-evidence-contract.md`.
- `./.venv/bin/python scripts/cleanup-rework-task-artifacts.py --task-id ID [--apply --capsule-confirmed] [--include-disposable-clones --head-sha SHA]` — план/уборка тяжёлых task-артефактов `.reports/` при возврате задачи на доработку; без `--apply` только план, `--capsule-confirmed` подтверждает капсулу в slider-context, компактная капсула и ветка/worktree сохраняются, правило — `codexcli-artifact-lifecycle-policy.md`.
- `./.venv/bin/python -m pytest scripts/tests/<test>.py -q` — точечный pytest, например `scripts/tests/test_sync_secrets_to_env.py`; QA-memory проверяется `scripts/tests/test_slider_ai_qa_memory_retrieval.py` и `scripts/tests/test_slider_ai_qa_memory_detectors.py`.
- `./.venv/bin/python scripts/slider_ai_qa_memory.py search|context|detect|recheck ...` — process memory и покрытие детекторов с evidence; [правила](slider-ai/slider-autotests/qa/memory/README.md).
- `./.venv/bin/python scripts/bitrix-task-read.py <URL|ID>` — карточка, чат и вложения Bitrix без браузера.
- `./.venv/bin/python scripts/bitrix-media-fetch.py --task-id ID` (либо `--task-url URL`) — медиа-контекст карточки:
  скачивает вложения чата и файлы задачи, извлекает кадры видео и локальные транскрипты
  звука в `.reports/bitrix-media/<id>/` (manifest.json + frames/ + transcripts/);
  `--fetch-only` — только скачать; `--skip-transcribe` / `--no-frames` — частичные режимы.
- `./.venv/bin/python scripts/bitrix-browser-verify.py --task-id ID` (либо `--task-url URL`) — браузерный
  верификатор карточки: headless Chrome с history pump докачивает полную историю чата и снимает
  сообщения/медиа/файлы со связью `message_id` в JSON `.reports/`; `--compare-to <rest.json>`
  сверяет покрытие с выгрузкой `bitrix-task-read.py`. REST остаётся каноническим инвентарём
  и текстами; браузер — верификатор и rendered view, не замена REST.
- `./.venv/bin/python scripts/setup_media_tooling.py [--apply]` — диагностика и
  воспроизводимая установка медиа-инструментария (ffmpeg/ffprobe, faster-whisper
  из `requirements-tools.txt`); без `--apply` ничего не меняет.
- `./.venv/bin/python scripts/context_fetch.py fetch <URL>` — связанный контекст Bitrix/Wiki/Figma.
- `scripts/resolve-slider-autotests-path.sh` — единственный способ получить путь к `slider-autotests`.
- `scripts/prepare-slider-autotests-task-branch.sh [--dry-run] <task-id>` — создать обычную ветку `codex/qa-<id>` от свежего `origin/main` или вернуться в неё и влить свежий `origin/main`. `--park <task-id>` публикует закоммиченную ветку в GitLab, сверяет SHA и освобождает основной каталог. Старое имя `prepare-slider-autotests-task-worktree.sh` совместимо.
- `node scripts/run-slider-qa-task-tests.mjs --task ID --owner codex|opencode --worktree PATH --evidence JSON [--dry-run] -- <pytest ...>` — единственный разрешённый запуск task-specific pytest; `--dry-run` выполняет те же provenance/helper/context/probe gates с реальной selection без product runtime и `STARTED`.
  Для повторной проверки доставленных тестов из чистого основного `main` укажите в evidence `delivered_main_sha` (полный HEAD, совпадающий с обеими ветками `main` и `codex/qa-ID` на `origin`), `deployment.source_ref=stage`, `deployment.target=olddev` и подтверждение успешной сборки Редактора. Требуется решение пользователя.
- В `slider-autotests`: `./.venv/bin/python scripts/run_code_quality_gate.py --scope changed` — гейт сложности и дублирования framework-кода; установка инструментов — `scripts/setup_quality_tooling.py --apply`; когда и как запускать — `slider-ai/slider-autotests/code-quality-gate.md`.
- В `slider-autotests`: `./.venv/bin/python -m pytest framework_tests/ -q` — обязательный полный прогон перед push в `main`. CI-job `framework-selfcheck` работает только после merge, а контрактные проверки репозитория ловят нарушения CI-конфигурации и правил venv, которые затронутые файлы не показывают.
- `scripts/qa-orchestrator-lock.sh status` — подтверждение отключения глобального QA-lock; legacy claim/release не резервируют задачи или стенд.
- `scripts/qa-orchestrator-lock.sh main-claim <client>|main-release <client>|main-status` — короткий main-lease для доставки в `main`; доступен любому писателю.
- `scripts/check-main-lease.sh` — гейт: коммит в `main` control-plane требует удержания main-lease (вызывается pre-commit).
- `scripts/prepare-writer-worktree.sh [--dry-run] <client>` — необязательная подготовка linked worktree по явному запросу; запуск сессии её не требует.
- `node scripts/sync-secrets-to-env.js` — синхронизировать секреты Codex в локальный vault без вывода значений; проектные `.env` не затрагиваются.
- `./scripts/<name>.sh --dry-run` — посмотреть эффект изменений без применения.
- `./.venv/bin/python scripts/check_command_safety.py -- "<команда>"` — whitelist-first
  проверка команды агента без выполнения: `0 ALLOW`, `2 DENY`, `3 UNKNOWN`;
  команду передавать целиком одним аргументом в кавычках (иначе оболочка
  разберёт метасимволы до запуска guard).
- `./.venv/bin/python scripts/generate_weekly_qa_report.py [--week YYYY-MM-DD | --start YYYY-MM-DD --end YYYY-MM-DD | --meeting-date YYYY-MM-DD] [--output-dir PATH] [--mr-file PATH] [--dry-run]` — сформировать отчёт по принятым MR в `stage` и QA-артефактам: `--week` — предыдущая рабочая неделя (Пн–Пт, выходные только при подтверждённой testing-активности), `--start`/`--end` — произвольный период включительно, `--meeting-date` (вторник–пятница) — срез к митингу с 16:00 предыдущего дня до 16:00 указанной даты по локальному времени ПК; во вторник период начинается в 16:00 предыдущей пятницы. По умолчанию пишет в `/home/qa/Documents/slider-weekly-reports/`. Готовые пользовательские промты — `../QA-REPORT-REQUEST.md`.
- `./scripts/check-accepted-qa-docs.sh` — канонический gate принятой QA-документации: сам разрешает пути `slider-qa-docs` и `slider-autotests`, запускает их cross-repo checker и структурный automation contract; каждый `TC-*` обязан иметь существующий pytest node либо явное решение пользователя.
- `git diff --check` — пробелы и формат patch-файлов; `shellcheck scripts/*.sh` — shell-скрипты.

Документируйте каждую новую команду в файле или runbook-е, где она вводится.
Сборки, deploy и merge в списке отсутствуют намеренно: их запускает пользователь
отдельной командой на конкретный candidate.
