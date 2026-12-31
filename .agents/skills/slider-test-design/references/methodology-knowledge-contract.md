# Контракт QA Methodology Knowledge

## Граница истины

Методология не является product oracle. Карточки помогают выбрать технику,
критерий покрытия и обнаружить пробел модели. Expected product result берётся
только из explicit task requirement, accepted product contract/accepted QA
truth либо доказанного независимого invariant/read-back. Source/current
implementation/test/methodology не являются нормативным oracle.

Фиксируй `registry_fingerprint`.

## Graphify-first retrieval

Основной маршрут — `graphify-first`: `--ensure slider-web-control-plane`,
Graphify query по `qa-methodology-knowledge`, затем чтение найденного registry
и выбранных cards для точных IDs/provenance. Фиксируй `registry_fingerprint`,
source SHA/content и реальные tool receipts в `context_gate_v1`.
Если граф не содержит нужных карточек, запиши `result-missing` до scoped
retrieval по известному registry.
`query_count` считает запросы фактически выбранного канала.

## Выбор методики

1. Собери `risk_fingerprint`: поверхность, risk tags, состояния, события,
   oracle gaps и ограничения.
2. Построй 2–4 непустые query groups и объедини их в один Graphify query.
3. Выбери кандидатов по `qa-methodology-knowledge`, затем проверь точные cards
   и provenance. Максимум один уточняющий запрос необходим только при явном
   `methodology_gap`.
4. Получи 5–8 candidate карточек и классифицируй каждый candidate ровно один
   раз:
   `selected_knowledge_ids` или `rejected_knowledge_ids`.
5. Для selected ID укажи применимый risk/model row/case и взятые
   technique/coverage criteria. Для rejected ID укажи конкретную причину.
6. Если применимой карточки нет, добавь `methodology_gap`; не подставляй
   наиболее похожую карточку.
   Для исследования gap используй scoped чтение доступных первоисточников.
   Каталог `qa-literature-catalog`
   связывает source IDs, SHA и страницы; project содержит постраничный текст
   первоисточников и используется только для source research/exact provenance.
   Результат не становится карточкой автоматически: сформулируй собственный
   paraphrase, проверь ограничения и добавь карточку через отдельный review.
`query_count` — число реальных Graphify query вызовов: обычно `1`, максимум
`2` при уточнении gap.

Полнотекстовый corpus не загружается в обычную задачу без `methodology_gap`:
компактные карточки остаются основным decision layer. Коммерческий fulltext
локален, не коммитится и не цитируется длинными фрагментами.

## Direct fallback

Точное чтение cards и provenance после Graphify разрешено и необходимо.
При неполном или недоступном графе до scoped чтения зафиксируй typed
`fallback_reason` по `graphify-first`; широкий файловый поиск не требуется.

```yaml
methodology_selection:
  context_channel: graphify|direct-fallback
  artifact: qa-methodology-knowledge
  query_count:
  fallback_reason:
  risk_fingerprint:
    surface: []
    risk_tags: []
    states: []
    events: []
    oracle_gaps: []
    constraints: []
  methodology_queries: []
  candidate_knowledge_ids: []
  selected_knowledge_ids:
    - id:
      applies_to: []
      technique_ids: []
      coverage_criteria: []
  rejected_knowledge_ids:
    - id:
      reason:
  methodology_gaps: []
  registry_fingerprint:
  freshness_evidence:
```

## Анти-подмена

- Число cards не доказывает coverage.
- Source locator карточки подтверждает provenance методики, но не поведение
  Slider AI.
- Outdated/non-normative guidance не выбирается.
- Metamorphic technique применима только при доказанной `relation-proven`.
- Методика не создаёт `PASS|FAIL` и не заменяет runtime evidence.
