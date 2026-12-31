---
name: qa-test-coverage-analyzer
description: "QA coverage analyzer Slider AI: искать API coverage gaps, endpoint mapping gaps, business-risk priorities и automation improvement plan. Используй этот навык, когда ищешь пробелы API-покрытия, endpoint mapping gaps и составляешь план автоматизации."
---

# QA Test Coverage Analyzer

Риск-взвешенный анализ покрытия API тестами для Slider AI. Использует
принятые traceability/gaps из `slider-qa-docs` и текущие pytest
collection/runtime результаты.
Canonical `docs/models/state-machines/catalog.md` является обязательным
источником transition-based test design. Исторические и архивные PUML можно
читать только как reference evidence; они не являются активным источником
покрытия.

## Когда использовать

- Покрытие ниже порога, но непонятно с чего начать
- Перед релизом: найти критические пути без тестов
- Аудит: какие эндпоинты Slider AI не покрыты тестами
- Sprint planning: приоритизация тестов по бизнес-риску

## Источники покрытия

- `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/functional-checklist.md`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/regression-checklist.md`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/test-cases/test-cases-and-data.md`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/automation-backlog.md`
- `/Volumes/SliderCS/slider/slider-qa-docs/docs/models/state-machines/catalog.md`
- `pytest --collect-only`, targeted pytest runs и `.reports` evidence

`$SLIDER_AUTOTESTS_ROOT/docs/` использовать только для technical
framework-facing инструкций запуска и runner notes.

## Рабочий процесс

### 1. Построить transition-based scope

До coverage ledger найти flow по functional layer, endpoint, handler и
requirement, построить exact source behavior map и сравнить все применимые
transition branches с accepted diagram. Расхождение сохранять как candidate
PUML delta только в ignored `.reports/`; accepted diagram обновляется только
после human product decision.

Каждый позитивный, негативный, boundary, race, retry, recovery и cleanup
сценарий связывать с transition ID и disposition
`AUTOMATED|MANUAL|TESTABILITY_GAP|OUT_OF_SCOPE_WITH_REASON`. Coverage verdict
запрещён при `unclassified_transitions > 0`. Одна находка или gap не
останавливает классификацию остальных применимых переходов. Diagram
syntax/self-test не является product evidence.

### 2. Собрать coverage из `slider-qa-docs` и pytest collection

```python
import re
from pathlib import Path

def parse_checklist_coverage(checklist_file: str) -> list[dict]:
    text = Path(checklist_file).read_text()
    results = []
    for match in re.finditer(r'\|\s*([A-Z]+-\d+)\s*\|([^|]+)\|', text):
        results.append({
            'id': match.group(1),
            'summary': match.group(2).strip(),
        })
    return results

coverage = parse_checklist_coverage(
    '/Volumes/SliderCS/slider/slider-qa-docs/docs/checklists/functional-checklist.md'
)
```

### 3. Риск-взвешенный анализ

```python
PRIORITY = {
    'auth': 5, 'payment': 5, 'user': 5,
    'editor': 4, 'dashboard': 4,
    'template': 3, 'notification': 3,
    'admin': 2, 'internal': 2,
    'health': 1,
}

def risk_score(endpoint: str, marker: str) -> int:
    domain = endpoint.split('/')[1] if endpoint.startswith('/') else endpoint
    business_risk = PRIORITY.get(domain, 3)
    missing = 'MISSING' in marker or marker == 'NONE'
    return business_risk * (5 if missing else 1)
```

### 4. Отчёт

```markdown
## Coverage Gap Report

### P0 — Critical (должны быть 100%)
| Endpoint | Marker | Risk Score | Status |
|----------|--------|-----------|--------|
| /api/v1/auth/login | P0 | 25 | ✅ |
| /api/v1/auth/refresh | P0_MISSING | 25 | ❌ — написать тесты |
| /api/v1/user | P0 | 25 | ✅ |

### P1 — Important
| Endpoint | Marker | Risk Score | Status |
|----------|--------|-----------|--------|
| /api/v1/editor/slides | P1 | 16 | ✅ |
| /api/v1/editor/presentation | P1_MISSING | 16 | ❌ |

### P2/P3 — Secondary
...

### NONE — Needs Decision
| Endpoint | Risk Score | Action |
|----------|-----------|--------|
| /api/v1/analytics/track | 15 | Обсудить с командой |
```

### 5. Coverage Improvement Roadmap

```markdown
## Sprint 1 (P0 Gaps)
- [ ] /api/v1/auth/refresh — тесты refresh token flow (est. 2h)
- [ ] /api/v1/editor/presentation — CRUD тесты на презентации (est. 4h)

## Sprint 2 (P1 Gaps)
- [ ] /api/v1/dashboard/notification — тесты уведомлений (est. 3h)

## Continuous
- [ ] После `APPROVE` обновлять traceability/gaps в `slider-qa-docs`
- [ ] Проверять coverage перед каждым релизом
```

## Quick Reference

```bash
# Запустить тесты с coverage
.venv/bin/python -m pytest tests/ --cov=. --cov-report=term-missing

# Собрать статический coverage report из impact_mapping.json
.venv/bin/python scripts/coverage_report.py

# Проверить mapping/docs/test gaps через slider-web-control-plane watchdog
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python \
  scripts/qa_coverage_watchdog.py \
  --docs /path/to/openapi.yaml /path/to/postman.json

# Явно добавить найденные gap items в QA-control backlog
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python \
  scripts/qa_coverage_watchdog.py --update-backlog
```

Отсутствие `/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python` означает
`VENV BLOCKED`; системный Python не использовать.

## Coverage Watchdog

Используйте `scripts/qa_coverage_watchdog.py`, когда нужно сверить:

- `impact_mapping.json`;
- OpenAPI/Postman-style документацию;
- наличие тестовых файлов в `$SLIDER_AUTOTESTS_ROOT`;
- P0/P1 risk domains;
- тесты без endpoint mapping.

По умолчанию watchdog пишет только Markdown/JSON report в
`.reports/qa-harness/`. Канонический владелец
`/Volumes/SliderCS/slider/slider-qa-docs/docs/gaps/automation-backlog.md`
обновляется через `--update-backlog` только после `APPROVE`.

## Gotchas

- Line coverage ≠ business coverage — endpoint может быть вызван, но не проверен
- Принятая coverage/traceability обновляется в `slider-qa-docs` после
  `APPROVE`
- Задокументированный применимый endpoint с 404 остаётся failure/known issue,
  а не автоматически переводится в `skip`

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Line coverage = business coverage» | Эндпоинт может быть вызван, но не проверен по бизнес-логике. |
| «QA docs не обновлял — неважно» | Устаревшие traceability и gaps в `slider-qa-docs` дают неверную картину покрытия. |
| «Все P0 уже проверены» | P0 нужно перепроверять при каждом релизе. |

## Red Flags

- Line coverage 100% но бизнес-пути не покрыты (endpoint tested, but not validated)
- Traceability/gaps в `slider-qa-docs` не проверялись более месяца
- Risk score не рассчитан — приоритеты неясны
- P0_MISSING есть, но план не составлен
- endpoint есть в OpenAPI/Postman docs, но отсутствует в `impact_mapping.json`
- тест есть в mapping, но не связан ни с одним endpoint

## Verification

- [ ] Traceability/gaps в `slider-qa-docs` актуальны и сверены с тестами
- [ ] Coverage Watchdog запущен для P0/P1 audit или перед backlog update
- [ ] Risk score рассчитан для каждого uncovered эндпоинта
- [ ] Все применимые transition ID имеют disposition;
      `unclassified_transitions: 0`
- [ ] Coverage improvement roadmap составлен (P0 → P1 → P2)
- [ ] Отчёт сгенерирован
