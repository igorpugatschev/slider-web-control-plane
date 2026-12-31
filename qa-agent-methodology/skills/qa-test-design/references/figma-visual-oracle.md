# Figma visual oracle

Используй при наличии Figma/design baseline. Макет определяет существенное
визуальное намерение без pixel-perfect требования; требования определяют
бизнес-поведение, а WCAG/browser semantics — доступность.

## Baseline identity

Зафиксируй URL, page, node/frame ID, version/date, platform, theme, viewport,
breakpoint, component state, data и locale. Без точного frame/version пометь
`DESIGN_BASELINE_UNKNOWN`.

## Матрица

Проверь и свяжи с кейсами:

- structure и z-order;
- geometry, spacing, alignment, clipping и overflow;
- фактическую typography, включая font fallback и line-height;
- tokens/colors/borders/radius/shadow/opacity/blur/gradient stops;
- default/hover/focus/pressed/disabled/loading/error states;
- explicit viewport и значения до/на/после breakpoint, 200% zoom;
- empty/single/many/long/multiline/missing-media/error data;
- keyboard, focus, semantic role/name, contrast и reflow.

Используй risk-based pairwise, не исключая ни одного явно показанного state,
breakpoint и критичного data class.

## Evidence и automation

Фиксируй browser/OS/viewport/zoom/DPR, state/data, expected properties,
actual screenshot и computed-style/DOM evidence спорных параметров.

Автоматизируй semantic state, critical dimensions/overflow, responsive
transitions, design tokens, небольшие component screenshots и keyboard/focus.
Не основывай verdict на full-page pixel-perfect, координатах каждого элемента,
широких masks/tolerances или автообновлении baseline. После ручной сверки с
Figma используй browser-rendered baseline в стабильном окружении.

Разделяй `figma_source_export`, одобренный человеком
`reviewed_browser_baseline` и `runtime_actual_and_diff`. Для каждого frame веди
`figma_evidence_v1` с critical properties, visual/behavior/accessibility tests
и status. Semantic test не увеличивает visual coverage.

По каждой группе считай `frames_total`, `classified`, `visual_automated`,
`behavior_automated`, `accessibility_automated`, `manual_with_reason`,
`blocked`, `unclassified`. Завершение запрещено при `unclassified != 0` либо
если visual/manual/blocked accounting не равен `frames_total`.

## Классификация

`PRODUCT_BUG`, `DESIGN_GAP`, `DESIGN_SYSTEM_DRIFT`,
`REQUIREMENT_AMBIGUITY`, `TEST_DATA_ISSUE`, `ENVIRONMENT_ISSUE`,
`ACCEPTABLE_RENDERING_VARIANCE`, `ACCESSIBILITY_DEFECT` или
`AUTOMATION_NOISE`.

Первичные справочные источники: официальные руководства Figma по Inspect,
Variables, Auto Layout, variants/prototypes; Playwright по visual comparisons,
locators и accessibility; W3C WCAG 2.2/Reflow.
