---
name: qa-flaky-test-hunter
description: "Flaky test hunter Slider AI: диагностировать nondeterministic pytest/CI failures, quarantined tests и root cause для стабильного remediation. Используй этот навык, когда диагностируешь нестабильные pytest/CI-прогоны, quarantined tests и их root cause."
---

# QA Flaky Test Hunter

Перед shell-командами получи физический root:
`SLIDER_AUTOTESTS_ROOT="$(/Volumes/SliderCS/slider/slider-web-control-plane/scripts/resolve-slider-autotests-path.sh)"`.

Системный подход к обнаружению, диагностике и устранению flaky-тестов в Slider AI.

## Когда использовать

- Тесты проходят локально, но падают в CI
- Тесты падают случайно без изменений кода
- Растёт список quarantined/skipped тестов
- PR checks ненадёжны (требуют перезапуска)

## Core Rules

1. **Всегда исследовать root cause перед фиксом** — никогда не лечить симптомы
2. Никогда не использовать `time.sleep()` или `page.wait_for_timeout()` как основное решение
3. Отключать тесты только с tracking issue и документированной причиной
4. Верифицировать фикс 10+ последовательными прогонами в CI

## Известные flaky-паттерны в Slider AI

| Паттерн | Где | Симптом |
|---------|-----|---------|
| PPTX oversized | `tests/test_pptx*.py` | 502/413/400/200 — непредсказуемый ответ сервера |
| Rate limit | `tests/test_auth*.py` | HTTP 429 или timeout требуют contract/runtime triage; не являются доказательством flaky |
| Session-scoped fixtures | `conftest.py` | Несовместимость с pytest-xdist |
| PPTX polling | `utils/wait_for_status.py` | 3-step polling timeout |
| DB tests | `tests/test_db*.py` | Отсутствие обязательного `DB_HOST` даёт `BLOCKED BY ENV`, а не доказательство flaky |

## Рабочий процесс

### Step 0: Собрать triage из JUnit history

```bash
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/qa_flaky_triage.py \
  --history-dir "$SLIDER_AUTOTESTS_ROOT/.history-junit"
```

Если `/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python` отсутствует, вернуть
`VENV BLOCKED`; системный Python не использовать.

Классы triage: `product_bug`, `test_bug`, `env`, `data`, `flaky_infra`.
Запрещено заявлять `product_bug` без evidence в отчёте. Если класс `test_bug`,
следующий шаг — предложить узкий patch в `slider-autotests`.

### Step 1: Воспроизвести flakiness

```bash
# Запустить конкретный тест 20 раз
for i in {1..20}; do .venv/bin/python -m pytest tests/test_pptx.py::test_pptx_convert -v --tb=short 2>&1 | tail -5; done

# С подсчётом проходов
.venv/bin/python -c "
import subprocess
passed = sum(
    1 for _ in range(20)
    if subprocess.run(['python', '-m', 'pytest', 'tests/test_pptx.py::test_pptx_convert', '-x'],
                     capture_output=True).returncode == 0
)
print(f'Pass rate: {passed}/20 ({passed*5}%)')
"
```

### Step 2: Изолировать причину

```python
# Воспроизвести изолированно (без параллельных тестов)
.venv/bin/python -m pytest tests/test_pptx.py -v -p no:xdist

# С трейсингом (для UI-тестов)
.venv/bin/python -m pytest tests/ui/ --tracing=retain-on-failure -v
```

### Step 3: Классифицировать по таксономии

1. **Race condition / timing** — `time.sleep()`, `wait_for_timeout()` в коде?
2. **External dependency** — PPTX сервер, внешние API?
3. **Shared state pollution** — session-scoped fixtures, порядок тестов?
4. **Resource cleanup** — порты заняты, БД заблокирована?

### Step 4: Фикс + верификация

```bash
# 10+ прогонов после фикса
.venv/bin/python -m pytest tests/test_pptx.py -v --count=10  # если установлен pytest-repeat
```

### Протокол карантина

```python
@pytest.mark.quarantine
def test_pptx_large_file():
    ...
```

Требования к карантину:
- Создан issue с описанием и шагами воспроизведения
- В lifecycle registry указаны issue, evidence, owner и `fix_by`
- Тест запускается отдельным слоем `quarantine`, а не выключается через `skip`
- Пересмотр в течение 1 спринта

## Gotchas

- `pytest-xdist` несовместим с `session-scoped` auth tokens — документировано в AGENTS.md
- PPTX oversized файлы дают непредсказуемый ответ сервера — это проблема сервера, не тестов
- HTTP 429 и timeout требуют проверки контракта и runtime; неизвестный результат
  остаётся `FAILED`, а доказанный инфраструктурный blocker — `BLOCKED BY ENV`

## Anti-Rationalization Table

| Отговорка | Реальность |
|-----------|-----------|
| «Тест просто flaky — пропущу» | Flaky-тесты маскируют реальные баги. |
| «20 прогонов достаточно» | Для верификации нужно 10+ последовательных проходов. |
| «time.sleep() решит проблему» | sleep — костыль. Нужен web-first wait или retry. |

## Red Flags

- Фикс без идентифицированного root cause
- Тест выключен (skip/pass) без BUG-ID в tracking issue
- Один прогон вместо 10+ для верификации фикса
- sleep() как основное решение
- Product bug заявлен только по flaky symptom, без payload/response/env evidence

## Verification

- [ ] `scripts/qa_flaky_triage.py` использован, если есть JUnit history
- [ ] Root cause идентифицирован и задокументирован
- [ ] Тест проходит 10/10 последовательных прогонов
- [ ] Quarantine protocol соблюдён (если тест не чинится), тест не выключен через `skip`
- [ ] Нет time.sleep() в финальном решении
