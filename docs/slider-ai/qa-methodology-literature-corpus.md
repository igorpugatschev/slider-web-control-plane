# Полнотекстовый корпус QA-литературы

## Назначение

Локальный корпус предоставляет постраничный поиск по первоисточникам
методологии тестирования. Он используется для исследования пробелов и проверки
provenance методологических карточек. Корпус не является product oracle и не
определяет ожидаемое поведение Slider AI.

## Хранение

- исходные PDF остаются в локальном каталоге пользователя;
- извлечённый текст создаётся в `.local-knowledge/qa-literature/`;
- `.local-knowledge/` игнорируется Git;
- tracked-репозиторий содержит только скрипт, библиографические метаданные,
  собственные краткие формулировки методик и метаданные корпуса;
- коммерческие книги и их полнотекстовые производные нельзя commit/push.

## Сборка

Из корня `slider-web-control-plane`:

```bash
./.venv/bin/python scripts/build-qa-literature-corpus.py
```

Если PDF находятся не в `~/Downloads`, передайте `--source-dir`. Скрипт
пересобирает корпус атомарно и создаёт `corpus-manifest.json` с SHA-256,
числом страниц и полнотой текстового слоя каждого источника.

## Индексация и retrieval

Каталог `qa-literature-catalog` хранит метаданные корпуса; для обычного
test-design сначала используется
компактный `qa-methodology-knowledge`. Полнотекстовый project подключается только
когда:

1. найден `methodology_gap`;
2. требуется проверить точный provenance карточки;
3. нужно сравнить несколько источников по спорному методологическому решению.

После пересборки корпуса запустите background `codebase_index` для
`.local-knowledge/qa-literature`, дождитесь 100% через `codebase_status`, затем
используйте `codebase_search` с тем же `projectPath`. Результаты разных книг
сопоставляются по `source_id`, SHA и маркерам `PDF-страница N`.
Ручной `codebase_context_index` не нужен, кроме восстановления после terminal
ошибки auto-index.

## Ограничения

- Каждая книга хранится одним индексируемым Markdown-документом, а все страницы
  разделены заголовками `PDF-страница N`; это уменьшает файловый overhead без
  потери постраничной адресации.
- Извлечение сохраняет текст каждой PDF-страницы, включая страницы без
  извлекаемого слоя с явной отметкой.
- OCR автоматически не выполняется. Если доля страниц с текстом неожиданно
  мала, источник требует отдельного OCR и повторной сборки.
- Ответы и tracked-карточки используют собственный пересказ; длинные цитаты и
  полнотекстовые фрагменты не публикуются.

## Результат ревизии методологической базы

Полнотекстово проверены 12 PDF: 3 624 страницы, 3 596 страниц с извлекаемым
текстом и 7 006 029 символов. Все 3 624 страницы представлены в корпусе; для
страниц без текстового слоя сохранена явная отметка.

| Направление решений | Основные источники | Состояние базы |
| --- | --- | --- |
| Requirements-first, expected result, test artifacts | Куликов, Канер, Савин | дополнено явной трассировкой requirement -> model -> case/gap |
| Домены, границы, decision tables, pairwise, states, use cases | Копланд, Куликов | покрыто существующими карточками |
| Oracle problem, defect investigation, recovery, regression | Канер, Куликов, Савин | покрыто существующими карточками |
| Unit test value, observable behavior, mocks и isolation | Хориков | покрыто существующими карточками |
| API contract, auth/authz, payload boundaries, retry | Jain | покрыто существующими карточками |
| Front-end layers, async, interaction, visual testing | Tang, Mohan | дополнено semantic Figma/design conformance без pixel-perfect |
| Cross-functional quality: performance, security, accessibility, usability | Mohan | покрыто CFR-per-feature; пороги остаются product-specific |
| Test sizes, pyramid, exploratory charters, testability | Whittaker, Arbon, Carollo | покрыто существующими карточками |
| Automation strategy, candidate selection, maintainability | Sambamurthy, Куликов | добавлены automation fit и maintainability cards |
| Pytest fixtures и parametrization | Okken | добавлены lifecycle и diagnostic identity cards |

После ревизии compact decision layer содержит 62 карточки из 12
зарегистрированных источников. Полнотекстовый corpus является research layer и
не подменяет карточки, актуальную документацию framework или product oracle.
