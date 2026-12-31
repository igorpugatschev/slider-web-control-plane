# QA Agent Methodology

Переносимая персональная методологическая база для QA-агентов. Репозиторий не
содержит правил, окружений, тестовых данных или продуктовых решений конкретного
проекта.

## Состав

- `skills/qa-test-design/` — Codex skill проектирования и ревью тестов;
- `knowledge/qa-methodology/` — карточки методик, taxonomy, conflicts и evals;
- `scripts/export-from-codexcli.mjs` — одностороннее обновление переносимой
  проекции из локального `slider-web-control-plane`;
- `scripts/validate.mjs` — schema, leakage, relations, retrieval и portability
  gate;
- `scripts/install.mjs` — установка skill в персональный каталог Codex;
- `docs/codex-installation-and-usage.md` — инструкция для Codex по установке,
  настройке и регулярному применению методологии;
- `templates/project-adapter/` — минимальный профиль отдельного проекта;
- `docs/codemap/` — синхронная интерактивная карта репозитория.

## Подготовка окружения

1. Установить Git, Node.js 20+ и Codex.
2. Клонировать **приватный личный** репозиторий.

Секреты, коммерческие PDF и проектные исходники в этот репозиторий не входят.

## Проверка

```bash
npm test
```

Команда проверяет структуру plugin, skill, 62 knowledge cards, связи taxonomy,
evaluation corpus, отсутствие project leakage и согласованность codemap.

## Установка в Codex

```bash
node scripts/install.mjs
```

По умолчанию автономный bundle копируется в
`${CODEX_HOME:-~/.codex}/skills/qa-test-design`. В него входят skill, 62
карточек методологии, taxonomy/conflicts/evaluation corpus и Codex runbook.
Для проверки без записи:

```bash
node scripts/install.mjs --dry-run
```

После установки откройте новую задачу Codex, чтобы discovery перечитал skill.

Полный порядок для чистого ПК, включая personal plugin marketplace и
ежедневный QA-цикл: [docs/codex-installation-and-usage.md](docs/codex-installation-and-usage.md).

## Подключение к проекту

Скопируйте `templates/project-adapter/` в выбранный проект и заполните только
проектные сведения: repositories, environments, terminology и evidence policy.
Универсальные методики не копируются в проект.

## Обновление из slider-web-control-plane

Исходная методология остаётся в `slider-web-control-plane` и не изменяется этим репозиторием.
При её развитии обновите переносимую проекцию:

```bash
node scripts/export-from-codexcli.mjs \
  --source-dir /path/to/authoritative/qa-methodology \
  --redaction-map /path/to/local-redaction-map.json
npm test
```

Экспорт разрешает только утверждённый набор source paths, удаляет project-only
example links, нейтрализует несколько явно известных project phrases и затем
fail-closed проверяет весь результат. Обратная синхронизация автоматом не
выполняется.

## Приватность

Репозиторий предназначен только для личного приватного GitHub namespace.
Добавление корпоративного remote запрещено policy-тестом.
