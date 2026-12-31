# Память QA-процесса Slider AI

Лёгкий memory layer для QA-команды Slider AI. Он дополняет Graphify, но не
заменяет его.

## Назначение

Graphify отвечает за code intelligence: структура, связи и точки чтения;
символы, impact-анализ и граф зависимостей. QA memory отвечает за
долговременную операционную память:

- устойчивые правила проекта;
- SOP, gates и повторяемые сценарии QA-процесса;
- проблемы tooling и правила flaky-triage;
- решения и обоснования;
- переиспользуемые task-neutral наблюдения о QA-процессе.

Product oracle, требования, test data, runtime/manual verdict, product defects и
task provenance здесь не хранятся. Они принадлежат run evidence, `slider-autotests` и
принятой базе `slider-qa-docs`.

## Слои памяти

Модель реализована локально без Docker:

| Слой | Тип записи | Что хранить |
|------|------------|-------------|
| L1 Atom | `atom` | короткий факт или наблюдение |
| L2 Scenario | `scenario` / `workflow` | повторяемый сценарий QA-процесса |
| L3 Project Persona | `persona` | устойчивые правила пользователя/проекта |
| Decisions | `decision` | почему выбран подход |
| Known Issues | `known_issue` | проблемы QA tooling/process, не product defects |

Raw evidence остаётся локально в `.reports/` и не коммитится. В memory store
попадают только очищенные записи без секретов и персональных данных.

## Команды

Команды выполняются только через `.venv` репозитория slider-web-control-plane. Если
`/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python` отсутствует, остановитесь со
статусом `VENV BLOCKED`; системный Python не используйте.

```bash
# Найти релевантную память перед задачей
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/slider_ai_qa_memory.py search "pptx polling auth"

# Сжать найденное в короткий QA-контекст
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/slider_ai_qa_memory.py context "devtools js security storage"

# Проверить покрытие детекторов и получить evidence
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/slider_ai_qa_memory.py detect

# Повторить детектор на входе после исправления
/Volumes/SliderCS/slider/slider-web-control-plane/.venv/bin/python scripts/slider_ai_qa_memory.py recheck --id workflow-20261220-001 --input .reports/post-fix.json

```

Детектор сбоя процесса хранится в той же записи: необязательные поля `detector`
и `coverage`. `detector` описывает наблюдаемый сигнал: `format` (`json` или
`text`), группы `all`, `any`, `none`, предикаты `path` и `regex`. `coverage`
ссылается на входные файлы в `docs/slider-ai/slider-autotests/qa/memory/cases/`,
каждый с закреплённым `sha256` и ожиданием `match` или `no_match`.
Покрытие принимается только при наличии положительного и отрицательного
случая, без несовпадений хешей. `recheck` возвращает `STILL_PRESENT`,
`FIXED_CANDIDATE` или `DETECTOR_DRIFT`. `FIXED_CANDIDATE` не закрывает запись
автоматически: закрытие выполняется reviewed Git change после human review.

Прямая команда `add` и public Python surface `write_entries()` намеренно
fail-closed и не изменяют permanent store. Отдельного программного writer-а для
permanent memory нет. `load`, `search` и `context` валидируют каждую
существующую entry до возврата результатов. Если историческая или вручную
добавленная запись содержит task ID, product behavior, runtime/manual verdict
или task test data, чтение всего store завершается понятной fail-closed ошибкой
с ID записи; silent skip запрещён. Исправление выполняется отдельным reviewed
Git change, который удаляет task/product evidence и сохраняет только reusable
process knowledge.
Новая process-запись сначала оформляется как proposal в
`.reports/skill-review/`, проходит human review и затем попадает сюда обычным
проверяемым Git change с тестом.

## Правила

- Не хранить JWT, cookies, passwords, raw Authorization, персональные email.
- Не переносить raw traces, screenshots и полные логи.
- Входы детекторов — очищенные выходы инструментов без секретов; они не
  заменяют product oracle и принятую QA-документацию.
- Не сохранять task ID, task source, product behavior, expected result,
  product test data и runtime/manual verdict.
- Записи должны быть короткими и проверяемыми.
- Если process rule устарел, добавляй новую `decision`, не переписывай историю
  молча.
- Перед release/SDET задачами с высоким риском запускай `scripts/slider_ai_qa_memory.py context` или `search`.
- После APPROVE или важного REJECT предлагай только task-neutral process
  learning через Skill Review; автоматическая запись запрещена.
