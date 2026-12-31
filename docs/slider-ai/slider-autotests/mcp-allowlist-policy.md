# MCP allowlist policy для slider-autotests

## Назначение

Этот документ задаёт единый policy для MCP-инструментов, которые агенты Codex
и OpenCode используют при QA/SDET работе с `$SLIDER_AUTOTESTS_ROOT`.

Главное правило: MCP ускоряет исследование, анализ и сбор evidence, но не
заменяет автотесты, ручную приёмку и release-gate. MCP-находка не считается
закрытым покрытием, пока она не превращена в один из проверяемых артефактов:

- `pytest` или `pytest-playwright` тест;
- документированный manual-only сценарий;
- blocked-by-testability запись с evidence;
- rejected/noise запись с объяснением.

## Граница владения

Canonical policy живёт здесь, в `slider-web-control-plane`, потому что agent/operator layer для
Slider AI находится в `/Volumes/SliderCS/slider/slider-web-control-plane/agents/slider-ai-qa/`.

`$SLIDER_AUTOTESTS_ROOT` остаётся переносимым framework
автотестов: тесты, fixtures, runtime scripts, CI и техническая документация.
В `slider-autotests` допустимы только короткие ссылки на этот policy и инструкции,
нужные для запуска тестов/evidence tools.

## Allowlist MCP

| MCP | Статус | Для чего использовать | Граница |
| --- | --- | --- | --- |
| `e2e` | Разрешён, локальный stdio | Регулярное UI-исследование, действия, локаторы, screenshots и черновик шагов из Codex/OpenCode | Закреплённый launcher, изолированный Chrome/CDP; без собственных model API; task scope и независимый oracle обязательны. Настройка: `docs/e2e-local-mcp.md` |
| `agent-desktop` | Разрешён, локальный stdio и CLI | Нативный PowerPoint и системные диалоги в согласованном scope | Отдельный тестовый документ, OS permissions пользователем, без автоматического headed/clipboard; не браузерный oracle и не sandbox. Настройка: `docs/agent-desktop.md` |
| `chrome-devtools-headless` | Разрешён | Изолированное UI-исследование olddev, screenshots, console/network evidence | Не является release coverage сам по себе |
| `chrome-devtools-live` | Разрешён с осторожностью | Диагностика живой browser/CDP-сессии, поиск локаторов, runtime-проверки | Только QA-аккаунты и approved olddev/dev сценарии |
| `playwright` | Разрешён, локальный stdio | Авторинг и отладка UI-тестов: исследование DOM, подбор локаторов, snapshots, console/network evidence, быстрая проверка селекторов | Инструмент автора, а не release coverage; тесты остаются переносимыми pytest-playwright; находки конвертируются по разделу conversion |
| `graphify` | Основной source intelligence | Граф выбранного репозитория, символы и связи по `graphify-first` | Freshness receipt, реальный query и точные исходники; при сбое typed scoped fallback, без обязательного восстановления MCP |
| `slider-context` | Основной переносимый intake | Read-only Bitrix, Wiki, Figma и manifest контекста | Repo-owned REST-скрипты, явные typed gaps; наличие MCP не доказывает авторизацию и полноту источника |
| `qa-knowledge` | Разрешён, локальный stdio, repo-owned | Единый read-only facade: нормализованные факты `slider-context`, принятые test cases `slider-qa-docs`, каталог `slider-autotests`; только ID, статусы, SHA и указатели | Не новый источник истины и не оркестратор; без write-инструментов, сети, токенов и полных тел документов; канонические источники и human gate сохраняются. Настройка: `docs/slider-ai/qa-knowledge-mcp.md` |
| `context-mode` | Разрешён, локальный plugin + MCP stdio (`opencode plugin add context-mode`, `context-mode setup --agents opencode`) | Удержание крупного вывода инструментов вне контекста: локальный SQLite FTS5-индекс в `~/.context-mode`, инструменты `ctx_execute`/`ctx_search`/`ctx_resume` | Не source of truth, не sandbox (код исполняется на хосте от пользователя) и не замена `graphify`, `slider-context` или `qa-knowledge`; для критичных QA-evidence сырой вывод должен оставаться доступным через `ctx_search` либо плагин отключается на проект; версия фиксируется, данные локальные, телеметрии нет |
| `slider-telemetry` | Разрешён, локальный stdio, repo-owned | Оценка качества работы агентов: read-only агрегаты телеметрии (`telemetry_status`, `telemetry_chains`, `telemetry_report`) и локальный viewer `http://127.0.0.1:4867` | Только агрегаты контракта v2; сырые payload, тексты диалогов и команд не выдаются; не product oracle и не evidence вместо реального прогона; база телеметрии не изменяется |
| `context7` | Обязателен, если доступен в host и задача зависит от API библиотек/CLI/SDK | Актуальная документация библиотек и инструментов (`pytest`, `pytest-playwright`, `Playwright`, `HTTPX`, `Pydantic v2`, Allure, MCP/Codex/OpenAI SDK) | Только docs lookup; не project memory и не runtime evidence |
| `gitlab` | Разрешён с write-gate | Live GitLab evidence: project, branch/ref, commit diff, MR, discussions, pipeline, jobs и job logs для `slider-autotests` | Read-first; любые write-действия только после явного подтверждения человека |
| `figma` | Разрешён как opt-in, в обычном конфиге не подключён | Свойства узла и рендер фрейма для `FIGMA_DESIGN` задач (`https://mcp.figma.com/mcp`) | Только публичные файлы или файлы, доступные аккаунту владельца; OAuth-согласие даёт человек; write-инструменты не используются; базовый канал остаётся repo-owned (`scripts/slider-context` → `scripts/figma_read.py`) |

Новые MCP добавляются только после явного review. Каталоги MCP в интернете
используются как источник идей, а не как разрешение на установку.

Для агентской работы при написании и отладке UI-тестов дефолт — профильные
MCP-first: `playwright`, `chrome-devtools-*` и `e2e` из таблицы выше — основные
рабочие инструменты автора (директива владельца 2026-11-05). Базовый
переносимый evidence при этом не требует MCP: он собирается repo-скриптом
`scripts/ui_mcp_runner.py` (CDP-first, headless-фолбэк) по контракту навыка
`browser-runtime-evidence`; скрипт остаётся базой переносимости и фолбэком при
недоступности MCP. Отсутствие MCP — неудобство автора, а не блокер процесса.

## GitLab MCP

Корпоративный GitLab MCP подключается к `https://mcp.example.internal/gitlab` и
используется для подтверждения того, что реально находится в GitLab: remote
ветки, MR, commit diff, pipelines, jobs и очищенные job logs.

Пользовательский QA/SDET ownership allowlist состоит ровно из `slider-web-control-plane`,
`slider-qa-docs`, `slider-autotests` и `charts-autotests`. Доказанные GitLab
identity: `pugachevigor/slider-autotests` (`project_id: 32`) и
`pugachevigor/slider-qa-docs` (`project_id: 17`). Remote `slider-web-control-plane` —
`git@gitlab.example.internal:pugachevigor/slider-web-control-plane.git`; его числовой
project ID перед MCP write проверяется отдельно. GitLab identity `charts-autotests`
не видна текущему token и остаётся
`NOT_RESOLVED/NOT_VISIBLE`. Read tools разрешены для всех проектов, видимых
токену, если чтение относится к текущей задаче и не нарушает workspace
boundaries. Клонирование разрешено как локальная read-only подготовка, но не
расширяет remote write scope.

GitLab MCP не заменяет Graphify, `git diff`, runtime evidence, pytest и release
gate:

```text
Graphify = source intelligence выбранного репозитория/SHA с freshness receipt.
GitLab MCP = live refs/SHA, MR/commit/task attribution и optional CI evidence.
task diff = согласованный scope задачи; prod..stage — только назначенный release-анализ.
source SHA и deployed SHA подтверждаются раздельно; checkout ради gate не переключается.
direct reads = exact-content для changed files.
pytest/runtime = поведенческое доказательство.
```

### Разрешённые read-сценарии

- подтвердить `project_id`, `path_with_namespace` и default branch проекта
  `slider-autotests`;
- проверить remote branch/ref и SHA перед targeted QA;
- прочитать MR metadata, MR diff и discussions как intent/attribution;
- проверить pipeline/job status и найти failed jobs как optional diagnostics;
- подтвердить remote `stage` SHA до и после локального sync/index;
- подтвердить remote `prod` SHA для exact `prod..stage` tree diff;
- прочитать очищенный job log без токенов, cookies, приватных payloads и
  Authorization headers;
- прочитать remote файл через `get_file`, если нужен exact remote content.

Разрешённые read tools: `whoami`, `list_projects`, `get_project`, `get_file`,
`list_repo_tree`, `list_branches`, `list_commits`, `get_commit_diff`,
`list_merge_requests`, `get_merge_request`, `get_mr_diff`,
`list_mr_discussions`, `list_issues`, `get_issue`, `list_issue_notes`,
`list_pipelines`, `get_pipeline`, `list_pipeline_jobs`, `get_job_log`,
`search_code`, `search_projects_global`.

### Обязательный GitLab evidence channel

Для каждого QA run фиксируется один channel:

```yaml
gitlab_evidence_channel:
  channel: native-mcp|git-readonly-fallback
  fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable|mcp-auth-unavailable|mcp-project-preflight-failed
  preflight: pass|blocked|not-available-via-fallback
```

`native-mcp` — первичный канал. При доказанной недоступности MCP tools,
transport, авторизации (401/403) или identity/project preflight разрешён
`git-readonly-fallback` напрямую по SSH без обязательного JSON-RPC вызова.
До обращения проверьте точный SSH host/namespace/project; SSH-доступ проверяется
независимо от MCP. Ошибка MCP остаётся в evidence даже при успешном SSH.
Fallback ограничен remote refs, source sync и exact diff; остальные GitLab
evidence получают `not-available-via-fallback`. Он не даёт новых разрешений на
push, merge, build, deploy или authored edits в product source.

### Write-gate

Write tools считаются заблокированными по умолчанию и могут быть разрешены
только для проекта из QA/SDET ownership allowlist после доказанного exact
host/namespace/project ID: `create_branch`,
`create_or_update_file`, `create_merge_request`, `comment_on_mr`,
`approve_mr`, `merge_mr`, `create_issue`, `comment_on_issue`,
`update_issue`, `retry_pipeline`, `cancel_pipeline`.

Перед любым вызовом write tool агент обязан остановиться с gate
`GITLAB WRITE BLOCKED` и получить явное подтверждение человека с указанием:

- проекта и target ref;
- конкретного tool/action;
- ожидаемого payload без секретов;
- rollback/cleanup ожидания, если действие изменяет состояние.

Фразы общего вида «посмотри MR», «проверь пайплайн», «собери evidence» не дают
write approval.

Для product repositories и любых других GitLab projects write tools запрещены
независимо от прав токена. Допустимы только read tools и локальный clone;
наличие GitLab permission не расширяет QA/SDET ownership.

### Секреты

Токен хранится только как имя переменной `GITLAB_TOKEN` в локальном vault
`~/.codex/local-secrets.env` или в runtime окружении Codex. Значение токена,
`Authorization` header и plaintext PAT запрещено выводить в логи, Markdown,
коммиты и финальные ответы.

## Режимы использования

### exploratory

Разрешено:

- открыть olddev/dev страницу;
- воспроизвести симптом;
- найти устойчивые локаторы;
- проверить гипотезу по DOM, console, network, screenshot;
- исследовать source impact через `graphify-first`.

Результат: гипотеза, список наблюдений и следующий conversion target.

### docs-freshness

Context7 используется до проектирования или изменения тестов/helpers, если
задача зависит от актуального API внешней библиотеки, framework, CLI или SDK.

Разрешено:

- уточнить актуальный синтаксис API;
- проверить version-specific поведение;
- найти recommended pattern для fixture, locator, route mock, model validation,
  HTTP client behavior, Allure attachment или MCP/Codex SDK call;
- сравнить локальное предположение агента с официальной документацией.

Запрещено:

- отправлять секреты, токены, приватные payloads, email/password;
- считать ответ Context7 доказательством работы Slider AI;
- заменять Context7 project memory или Graphify source analysis.

Результат: короткая ссылка в reasoning/evidence на библиотеку и вопрос, затем
применение к локальному коду, тесту или documented gap.

### evidence

Разрешено собирать проверяемые артефакты:

- URL и окружение;
- дата/время;
- MCP и режим запуска;
- browser mode: headless, live, CDP;
- тип аккаунта без секретов;
- действия;
- console errors;
- network 5xx;
- screenshot/trace path;
- статус `PASS`, `FAIL`, `SKIP` или `BLOCKED BY ENV`.

Результат: `.reports` evidence, `reports/ui-mcp/...`, QA summary или ссылка в
QA-control docs.

### conversion

Каждая MCP-находка переводится в одно из состояний:

| Состояние | Что значит |
| --- | --- |
| `automated` | Есть deterministic `pytest`/`pytest-playwright` тест |
| `manual-only` | Есть ручной сценарий и причина, почему automation не подходит |
| `blocked-by-testability` | Нужны `data-testid`, debug hook, stable fixture, API contract или test data |
| `blocked-by-env` | Сценарий упёрся в sandbox/browser/network/environment limitation |
| `rejected-noise` | Наблюдение признано шумом, flaky эффектом или неподтверждённой гипотезой |

### release-gate

MCP может поддерживать `context bootstrap`, `source audit`, exploratory UI checks
и manual evidence. Он не закрывает сам по себе:

- `qa-test`;
- `qa-regress`;
- APPROVE/REJECT;
- release snapshot.

Release decision должен опираться на тесты, documented evidence и явные gaps.

## Запрещено

- Подключать нерассмотренные MCP из публичных каталогов.
- Давать агенту write-доступ к production.
- Давать MCP DB write-доступ.
- Подключать email/calendar/message sending без явного подтверждения человека.
- Писать комментарии или менять статусы в Bitrix24 без явного подтверждения.
- Подключать fintech, trading, web3, payments, banking или irreversible-action MCP.
- Коммитить токены, API keys или локальные секреты в MCP-конфиги.
- Называть MCP-наблюдение автоматизированным покрытием без conversion.

## Bitrix24

В проекте используется Bitrix24, а не Jira/Confluence. На текущий момент Bitrix24
не подключён через MCP.

Если появится интеграция, она должна проектироваться отдельно как read-first QA
handoff:

- читать задачу, комментарии, ссылку, ветку, критерии приёмки;
- связывать задачу с QA evidence и release summary;
- любые комментарии, статусы и назначения писать только после явного
  подтверждения человека.

## Evidence contract

Расширенный contract для агентских задач хранится в
`docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md`. Этот policy задаёт
минимум для MCP evidence; agent evidence contract задаёт полный формат
финального отчёта и pilot rollout.

Минимальный UI evidence:

```text
target_url:
environment:
timestamp:
mcp:
mode:
browser_mode:
account_type:
actions:
console_errors:
network_5xx:
screenshot_or_trace:
status:
conversion_target:
```

Минимальный source/context evidence:

```text
project_path:
branch_or_commit:
diff_scope:
files_inspected:
symbols_or_routes:
confidence:
linked_tests:
linked_docs:
source_projects_queried:
context7_libraries_queried:
context7_skip_reason:
fallback_reason:
conversion_target:
```

Минимальный GitLab evidence:

```text
gitlab_evidence:
  channel: native-mcp|git-readonly-fallback
  fallback_reason: null|mcp-tool-unavailable|mcp-transport-unavailable
  preflight: pass|blocked|not-available-via-fallback
  projects:
    - project:
      stage_sha_before_index:
      stage_sha_after_index:
      prod_sha:
      related_mrs:
      related_tasks:
      release_diff_range: prod_sha..stage_sha_after_index
  optional_pipeline_evidence:
  tools_used:
  write_actions: none|confirmed|blocked
  write_confirmation:
  secrets_redacted: yes
  conversion_target:
```

GitLab MCP evidence подтверждает remote state GitLab, но не считается test
evidence без conversion в automated/manual-only/blocked/rejected статус.

Секреты, JWT, пароли и plaintext токены в evidence не включаются.

## Связь с release QA

Policy применяется к текущей цепочке:

```text
context bootstrap -> source audit -> qa-test -> qa-regress -> manual checks -> approve/reject -> snapshot
```

MCP может помочь собрать контекст и evidence, но итоговый release gate должен
закрываться тестами, ручными проверками, `.reports`/QA summary и явно
зафиксированными gaps.

## Добавление нового MCP

Перед добавлением нового MCP агент обязан зафиксировать:

1. Зачем он нужен именно для QA/SDET.
2. Почему существующих `chrome-devtools-*`, `graphify`, `context7` мало.
3. Официальный источник или trusted maintainer.
4. Какие permissions нужны.
5. Какие write-действия запрещены.
6. Где будут храниться токены.
7. Какой evidence или тест будет подтверждать пользу.

Новый MCP не добавляется в рабочий config без review и отдельного решения.

## `qa-knowledge`: обоснование по семи пунктам

Решение пользователя 2026-11-25: разрешена полная реализация, включая правку
этого policy и клиентских конфигов. Прогон на реальных задачах ведёт сессия
`Тестировщик` (`ses_e2c258c19ffe3aN6Spbo6ElyQr`) в своей цепочке задач; этот
MCP не заменяет её операции и не меняет статусы Bitrix.

1. **Зачем именно для QA/SDET.** Один типизированный read-only вход вместо
   ручного обхода `slider-context`, `slider-qa-docs`, `slider-autotests` и
   `.reports/`. Снижает риск поднять устаревший finding как текущий oracle и
   уменьшает повторное чтение одних и тех же файлов.
2. **Почему существующих мало.** `graphify` не знает принятый статус записи;
   `slider-context` не индексирует QA-базу и каталог тестов как единый набор;
   `gitlab` — live-evidence, а не локальная память; браузерные MCP — authoring;
   `.reports/` остаётся сырой песочницей и не становится второй памятью.
3. **Источник и maintainer.** Repo-owned `scripts/qa_knowledge_query.py`, `scripts/slider_rag.py` и
   `scripts/qa_knowledge_mcp.py` в `slider-web-control-plane`; внешний каталог,
   hosted-сервисы и внешние пакеты не используются. Версия фиксируется git.
4. **Permissions.** Только локальное чтение SQLite в режиме `mode=ro`, tracked
   файлов `slider-qa-docs`, `slider-autotests` и собственных конфигов.
   `rag_explore` и `rag_affected` дополнительно читают локальные графы Graphify,
   Git-объекты редактора и Flask и проверяют наличие локальной разницы тестов.
   Изолированный редактор выбирается только по числовому ID в `.reports/qa-ID`.
   По явному `scip` читается локальный индекс ссылок `.reports/scip/<SHA256>.json`
   с проверкой версии и целостности. Запуск индексатора через MCP запрещён.
   Клиент не задаёт произвольный путь. Сеть не
   используется; Bitrix/Wiki/Figma остаются в repo-owned REST-скриптах.
5. **Запрещённые write-действия.** Нет write-инструментов в принципе: запрещены
   запись в `slider-context`, изменение файлов и `.reports/`, изменяющие Git-операции,
   build/deploy, смена статусов Bitrix, произвольные shell-команды и вызов
   внешних моделей. Любая подобная попытка — `DENIED` в контрактном тесте.
6. **Токены.** Не хранятся и не передаются. Доступ определяется правами
   файловой системы; значения секретов не попадают в ответ, логи и телеметрию.
7. **Evidence полезности.** Контрактные тесты схемы, read-only и отсутствия
   текстов/секретов; typed `FRESHNESS_STALE` и `HISTORICAL_NOT_CURRENT_ORACLE`;
   события `context.retrieval` с каналом `qa-knowledge`; сравнение числа
   повторных `context.read`, объёма токенов и wrong-oracle инцидентов на 2–3
   реальных задачах до решения о векторном advisor. Вектора в первой версии не
   реализуются, SocratiCode не восстанавливается.

## Ревизия

Allowlist пересматривается:

- при добавлении нового MCP;
- при изменении agent/operator layer;
- после серьёзного инцидента с evidence, секретами или ошибочной автоматизацией;
- планово раз в квартал.
