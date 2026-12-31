# Контракт PowerPoint Reference Knowledge

## Граница истины

Artifact `powerpoint-reference-knowledge` содержит reference contracts
PowerPoint/PPTX для сравнения моделей, переходов, persistence и export
editability. Он не описывает текущее поведение Slider AI и не выносит product
verdict.

Роли источников:

- `normative-behavior` — официальное пользовательское поведение Microsoft;
- `normative-api` — официальный PowerPoint object model;
- `normative-standard` — ECMA/ISO и Microsoft Open Specifications;
- `official-implementation` — официальный SDK для structural evidence;
- `analog-implementation` — реализация-аналога, только гипотезы и edge cases;
- `secondary-implementation` — дополнительный parser/renderer signal;
- `research-evaluation` — метод оценки, не behavior oracle.

Аналоговая реализация никогда не является PowerPoint oracle. PptxGenJS имеет
ограничение `same-export-chain-not-independent-oracle`. Pixel/renderer evidence
требует PowerPoint ground truth; editability проверяется отдельно.

## Graphify-first retrieval

Основной маршрут — `graphify-first`: `--ensure slider-web-control-plane`,
Graphify query по `powerpoint-reference-knowledge`, затем чтение найденного registry
и выбранных cards для точных IDs/provenance. Фиксируй `registry_fingerprint`,
source SHA/content и реальные tool receipts в `context_gate_v1`.
Если граф не содержит нужных карточек, запиши `result-missing` до scoped
retrieval по известному registry.
`query_count` считает запросы фактически выбранного канала.

## Выбор reference

Применяй этот контракт, когда задача затрагивает Editor, templates,
presentation-from-template, PPT/PPTX, canvas elements, import/export или
сравнение с PowerPoint.

1. Зафиксируй `powerpoint-reference-knowledge` и `registry_fingerprint`.
2. Сформируй один объединённый запрос из entities, operations, states,
   comparison axes и platform/environment рисков.
3. Выполни один Graphify query по
   `powerpoint-reference-knowledge`. Максимум один дополнительный запрос
   разрешён при явном `reference_gap`.
4. Выбери только применимые `reference_id` и source roles. Отклонённые cards
   перечисли с причиной.
5. Для каждого comparison row укажи `parity_status: UNKNOWN|CANDIDATE`.
   `PASS|FAIL` в reference selection запрещены.
6. Проверь точные cards и provenance чтением. При неполном или недоступном
   графе до scoped fallback зафиксируй `fallback_reason` по `graphify-first`.

```yaml
powerpoint_reference_selection:
  context_channel: graphify|direct-fallback
  artifact: powerpoint-reference-knowledge
  query_count:
  registry_fingerprint:
  query_groups: []
  selected_reference_ids: []
  rejected_reference_ids:
    - id:
      reason:
  selected_source_roles: []
  comparison_rows:
    - reference_id:
      entities: []
      operations: []
      states: []
      parity_status: UNKNOWN|CANDIDATE
      oracle_channels: []
  reference_gaps: []
  fallback_reason:
```

## Анти-подмена

- Reference contract не заменяет Bitrix/Yandex/Figma requirement.
- Source/current implementation Slider AI объясняет фактическую цепочку, но не
  доказывает parity с PowerPoint.
- Research benchmark выбирает rubric, но не задаёт expected product result.
- Structural read-back, visual ground truth и реальный PowerPoint runtime
  являются отдельными evidence channels.
- Недоказанная parity остаётся `UNKNOWN` или `CANDIDATE`, а не product bug.
