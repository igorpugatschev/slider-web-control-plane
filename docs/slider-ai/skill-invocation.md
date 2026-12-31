# Явный вызов навыков

Роутер (`scripts/codex-skill-router.js` +
`configs/codex-skill-router.directions.json`) инжектит подсказку только для
направлений, которые перечислены в его конфиге. 15 навыков требуют явного
вызова по правилу `explicit_invocation_required: true` в реестре. Остальные 14 в роутер не входят.
`qa-bug-hunt` остаётся маршрутизируемым сигналом внутри testing, но запускается
только адресно у controllera.

Правило выбора режима задаёт `configs/skills-manifest.json`: поле
`explicit_invocation_required: true` означает, что клиентский манифест
(`agents/openai.yaml`) обязан объявлять `allow_implicit_invocation: false`.
Проверка — `node scripts/check-codex-skills.js`; она падает, если флаг в реестре
и в манифесте расходится или манифеста нет.

## Навыки вне роутера

| Навык | Как вызвать | Что нужно на входе | Ограничение |
| --- | --- | --- | --- |
| `$verify` | В OpenCode: `/verify проверь изменения в slider-autotests` или `/verify проверь автотест карточки 29364` | Изменения фреймворка либо ID карточки | Только явный вызов из control-plane; обычное «тестируй» не запускает навык |
| `$document-artifacts` | `$document-artifacts`: собери docx из <markdown> | Исходный текст/таблица и формат артефакта | Без плагинов клиента; структурная проверка обязательна |
| `$editor-assets-sdet` | `$editor-assets-sdet`: разбери build artifacts | Сборка редактора, sourcemap и runtime evidence | Только анализ артефактов, не product-правки |
| `$native-desktop` | `$native-desktop`: открой <файл> в PowerPoint | Тестовый документ, выходной путь, разрешения `agent-desktop` | Не читает личные окна; не заменяет DOM/CDP Редактора |
| `$qa-adversarial-audit` | `$qa-adversarial-audit`: аудит <scope> | Adversarial scope без destructive действий | Не запускать без адресного назначения |
| `$qa-agent-memory` | `$qa-agent-memory`: запиши урок <тема> | Task-neutral урок без product oracle и task provenance | Не хранит выводы о продукте и данные задачи |
| `$qa-frontend-scan` | `$qa-frontend-scan`: проверь <host/URL> | Доступный host, подтверждённая сборка и список страниц | Только frontend-слой; не заменяет runtime-сценарий и adversarial-аудит |
| `$qa-flaky-test-hunter` | `$qa-flaky-test-hunter`: разбери <тест> | История нестабильных прогонов и логи CI | Диагностика nondeterminism, не автоматический ретрай |
| `$qa-impact-analysis` | `$qa-impact-analysis`: проанализируй diff <MR> | Diff/MR, risk domains и существующие тесты | Приоритеты проверок, не product verdict |
| `$qa-test-coverage-analyzer` | `$qa-test-coverage-analyzer`: найди gaps <scope> | Endpoint map, тесты и бизнес-риски | План автоматизации, не доказательство покрытия |
| `$sdet-reverse-engineering-docs` | `$sdet-reverse-engineering-docs`: обнови docs <тема> | Source/runtime evidence и принятая QA-база | Не публиковать неподтверждённые находки |
| `$skill-review-loop` | `$skill-review-loop`: review по <evidence> | 3–5 задач или повторяющийся agent issue | Skills/prompts меняются только по явному review |
| `$slider-api-testing` | `$slider-api-testing`: напиши API-тест <endpoint> | Контракт endpoint, auth fixture и окружение | API-слой только для независимых от рендеринга контрактов |
| `$slider-qa-design-flow` | `$slider-qa-design-flow`: спроектируй <scope> | Требования, oracle и границы тест-дизайна | Приёмка дизайна отдельно от автоматизации |

Явный вызов этих навыков описан в их SKILL.md и в промптах QA-процесса.
Остальные неявные навыки попадают в подсказку по ключевым словам; это лишь
сигнал, а не разрешение и не замена обязательным gates.

## Локальные сигналы роутера

Кроме текста промпта и результата инструмента, роутер учитывает локальные
сигналы рабочего каталога: изменённые Git-файлы (`git status --porcelain`) и
фазу QA-задачи из имени task-state файла или явного `mode:/phase:` в промпте.
Сигналы добавляются только к тексту сопоставления с направлениями; в подсказку
попадают имена направлений, а не пути файлов и не содержимое task-state.
Роутер остаётся офлайн-подсказкой: он не вызывает навыки и инструменты, не
отправляет данные наружу и отключается через `CODEX_SKILL_ROUTER=off`.
Локальные сигналы отключаются отдельно через
`CODEX_SKILL_ROUTER_LOCAL_SIGNALS=off`.

## Проверка

```bash
node scripts/check-codex-skills.js          # реестр, манифесты, описания и этот документ
node scripts/codex-skill-router.js --self-test
node scripts/sync-codex-skill-discovery.js --check
```

Код возврата 0 у всех трёх команд означает, что расхождений между каноном
`agents/slider-ai-qa/skills/`, зеркалом `.agents/skills/`, клиентскими
манифестами и фактическим составом роутера нет.
