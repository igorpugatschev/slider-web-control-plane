---
name: context-engineering
description: "Обязательный context gate для нетривиальных Slider AI QA/SDET задач: Graphify, Context7, AGENTS.md, QA memory, env/tests до правок или verdict. Используй этот навык, когда нетривиальная QA/SDET задача требует source-context, проверки свежести индекса и фиксации gate до правок или verdict."
---

# Context Engineering

## Overview

Правильная загрузка контекста критична для качества Codex-сеанса. Этот skill
является обязательным Context Intelligence Gate для нетривиальных Slider AI
QA/SDET задач: сначала постоянная проектная память через Graphify, затем
актуальная документация библиотек через Context7, затем точечные файлы и runtime
evidence.

## Когда использовать

- Любая нетривиальная QA/SDET задача по Slider AI.
- Начало новой сессии.
- Переключение между задачами.
- Перед добавлением или изменением автотестов в `slider-autotests`.
- Перед verdict `PASS`, `FAIL`, `APPROVE`, `REJECT`, `PASS WITH GAPS`.
- Когда задача затрагивает продуктовые исходники Slider AI как read-only source feed.
- Когда задача зависит от актуального API библиотек или инструментов:
  `pytest`, `pytest-playwright`, `Playwright`, `HTTPX`, `Pydantic v2`, Allure,
  MCP/Codex/OpenAI SDK.
- Когда качество ответов Codex-сеанса снизилось.
- Когда Codex-сеанс начал делать неверные предположения о проекте.

## Context Sources

На входе восстанови текущий этап и разрешения из общего slider-context по разделу
«Контракт QA: вход, работа навыка и выход» в
`docs/slider-ai/slider-autotests/slider-context-storage.md` от корня control-plane.
Сохраняй источник/SHA, выводы gate и gaps с квитанцией по мере получения; process
memory ниже не заменяет рабочую БД, а БД не заменяет Graphify, oracle и свежесть.

### Source 0: QA process memory
```
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python \
  scripts/slider_ai_qa_memory.py context "{task keywords}" --limit 5
```
Содержит только task-neutral process rules, gates, decisions и tooling lessons.
Product requirements, expected results, task provenance и defects брать из
current run evidence, `slider-autotests` и `slider-qa-docs`, не из QA memory.
Не заменяет Graphify и исходники для code impact.

Если репозиторный `.venv/bin/python` отсутствует, зафиксировать `VENV BLOCKED`;
системный Python не использовать.

### Source 1: AGENTS.md (всегда)
```
cat AGENTS.md
```
Содержит: архитектуру, фикстуры, gotchas, команды, окружение.

### Source 2: Codex Slider AI QA структура
Проверить наличие:
```
ls agents/slider-ai-qa/skills/ agents/slider-ai-qa/roles/ agents/slider-ai-qa/prompts/ 2>/dev/null
```
Содержит: доступные skills, roles, prompts и references.

### Source 3: Локальный Graphify

Канонический маршрут — `../graphify-first/SKILL.md`. Выбери граф по
центральному реестру, проверь исходный SHA и выполни graph_stats/query_graph.
`local_head == indexed_source_sha` необходимо вместе с совпадением content
fingerprint Git-visible входов; условия и oracle проверяй diff/чтением. При недоказанной
свежести — `WAITING_INDEX_FRESHNESS`, scoped refresh либо заранее
записанный direct fallback. Не обновляй все графы ради одной задачи.

Заполни `context_gate_v1` по фактическим tool receipts: source SHA,
project_path, timestamps, dirty-state и ограничения. Модель без MCP может
использовать переносимый CLI/stdio канал или переданное hash-bound evidence.
`BLOCKED_CONTEXT_GATE` — только если и fallback не даёт необходимых данных.
Graphify не требует дополнительных watcher/context-artifact API; подготовкой
служит `--ensure` выбранного репозитория и реальный query с receipts.

Для принятой QA-базы `slider-qa-docs` используй отдельный граф и точное
чтение выбранных документов. Сохрани `knowledge_retrieval_v1`, docs SHA,
selected/rejected stable IDs, причины NO_MATCH и oracle gaps. Структурный
Markdown-граф не заменяет полный текст принятой QA-базы.

`QA_RUN_PREPARATION` выполняется только для затронутого scope и доказанных
зависимостей. Путь к autotests — через `resolve-slider-autotests-path.sh`.
Графы неизменных репозиториев с подходящим evidence используются повторно.
Exact Git/GitLab diff, attribution branch/SHA, deploy receipts и разрешения
на build/merge остаются самостоятельными фактами. SHA сверяется до и после
анализа; при гонке evidence обновляется. Product repositories только читаются.

### Source 4: Context7 docs freshness gate

Context7 используется для актуальной документации библиотек, framework API, CLI
и SDK. Он не хранит project memory и не заменяет Graphify. Он обязателен,
когда агент проектирует или меняет код/тесты, зависящие от API библиотек или
инструментов, где устаревшее знание может привести к ложному тесту или
нерабочему helper.

Использовать Context7 перед реализацией или ревью кода, если задача касается:

- `pytest`, fixtures, marks, hooks, `pytest-playwright`;
- Playwright locator/assertion/network mocking/trace APIs;
- HTTPX clients, timeouts, retries, exceptions;
- Pydantic v2 models, validation, serialization;
- Allure attachments/steps/results;
- MCP/Codex/OpenAI SDK при задачах agent layer.

Не отправлять в Context7 секреты, приватные payloads, токены, email/password или
полные proprietary snippets. Запрос должен быть коротким и описывать API-вопрос,
например: `Playwright Python route mock fulfill JSON response`.

Для операций на TanStack Query/Suspensive после source gate выбрать раздел
[справочника React Query](../slider-runtime-characterization/references/react-query-reference.md).
Это версионированная справка, не product oracle и не разрешение устанавливать
пакеты. Наличие TanStack Query не доказывает наличие Suspensive; для прочих
операций справочник не загружать.

### Source 5: .env и окружение
Проверь имена требуемых переменных по `.env.example` и загрузчику настроек.
Значения `.env` не выводи: фильтр по словам `pass`, `secret`, `token` не защищает
ключи, DSN и другие секреты. Для диагностики используй штатный preflight канала,
который возвращает только наличие настройки и статус доступа, без её значения.
Если такого preflight нет, зафиксируй пробел диагностики; не печатай `.env`
целиком или после фильтрации. Наличие переменной не доказывает исправность канала.

### Source 6: QA-control и technical docs

Перед обращением к framework один раз получи его текущий физический root:

```bash
SLIDER_AUTOTESTS_ROOT=$(
  /Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh
)
```

Canonical logical identity — `slider-autotests`; deprecated fallback и
conflicting git identity классифицирует только resolver.

```
ls /Volumes/SliderCS/slider/slider-qa-docs/docs 2>/dev/null
ls docs/slider-ai/slider-autotests/qa/*.md 2>/dev/null
ls "$SLIDER_AUTOTESTS_ROOT"/docs/ui/*.md 2>/dev/null
ls "$SLIDER_AUTOTESTS_ROOT"/docs/dev_guide/*.md 2>/dev/null
```

Принятая командная QA-база живёт в
`/Volumes/SliderCS/slider/slider-qa-docs/docs/`. В
`docs/slider-ai/slider-autotests/qa/` остаются только agent/control-plane contracts,
Skill Review summary, QA memory и pilot artifacts; туда нельзя возвращать
требования, чек-листы, тест-кейсы, traceability, task reports или backlog.
`$SLIDER_AUTOTESTS_ROOT/docs/` используется только как technical
framework-facing слой: запуск тестов, fixtures/config, UI/MCP runner notes и
короткие ссылки на canonical docs.

### Source 7: Существующие тесты (для новых тестов)
Посмотреть существующий тест в той же категории как образец стиля.

## Context Packing

Для сложных задач формируй контекстный пакет:
1. Цель задачи (одна строка).
2. QA process memory relevant entries.
3. AGENTS.md relevant sections.
4. Freshness gate для затронутых product repos до source query.
5. Graphify query/node/neighbors results for impacted behavior.
6. Context7 docs lookup results for touched libraries/API, or explicit `SKIP`
   reason if no external library/API knowledge is involved.
7. Пример существующего теста или helper в той же категории.
8. QA-control doc или technical framework doc, если нужен.
9. Fallback reads with reason: `missing`, `unavailable`, `stale`,
   `exact-content`, `branch-specific`.

## File Discovery Rules

| Нужно | Инструмент |
|-------|-----------|
| Найти файл по имени | glob **/name* |
| Найти текст в проекте | После freshness gate: Graphify query_graph; `grep/rg` только fallback |
| Понять импорты/зависимости | Graphify get_neighbors; для branch-specific diff — git diff + точечный Read как fallback |
| Понять символ (функция/класс) | Graphify get_node |
| Структура директории | Graphify / ls только fallback |
| Содержимое файла | read только fallback, если данных нет в Graphify или нужен exact content |

## Повторное использование контекста

В `context-review` новой карточки Slider AI по умолчанию после Graphify
используй `rag_explore` через `qa-knowledge` до широкого поиска. Передай
`query`, `task_id` и свой `session_id`. Сверь версии и пробелы, затем прочти
первоисточники. При `RAG: OFF` пропусти RAG. При продолжении соблюдай режим
карточки из checkpoint по `docs/slider-ai/qa-knowledge-mcp.md`.

Не загружай полный пакет повторно, если задача, source SHA, содержимое файлов и
требования не изменились. При продолжении проверь delta и сохрани ссылки на
существующие receipts в текущем checkpoint, без нового отчёта на каждое чтение.
Простой вопрос вне source analysis не требует полного QA-контекста. Изолированная
правка требует только применимых правил, исходника и затронутых зависимостей;
размер diff сам по себе не отменяет source gate.

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Я помню этот проект» | Память ненадёжна. Загрузи контекст. |
| «Один файл — значит зависимостей нет» | Проверь затронутые зависимости, не весь workspace. |
| «Я уже загружал контекст» | Проверь delta; неизменный контекст используй повторно. |

## Red Flags

- Агент использует несуществующие фикстуры/переменные
- Агент пишет тесты в стиле, отличном от существующих
- Агент не знает про auth_token / second_auth_token
- Агент предполагает URL, отличный от settings

## Verification

- AGENTS.md и применимые skills прочитаны; QA memory проверена либо имеет SKIP.
- Graphify выбран по реестру, source SHA и фактические tool receipts сохранены.
- Dirty contents проверены точным diff/чтением; graph status не выдан за freshness.
- Typed fallback записан до чтения; product oracle и runtime evidence отдельны.
- Context7 использован для актуального API библиотек либо явно SKIP.
- Product source остаётся read-only; build/deploy требуют отдельного разрешения.

## Выбор инструмента поиска

query_graph → точный node ID → get_node/get_neighbors; путь — shortest_path.
Exact identifier/error string и пробелы графа — scoped rg/read.
Ограничения и gotchas — `../graphify-first/SKILL.md`.
