# Контракт Figma visual oracle

## STOP-GATE до verdict

Если у задачи есть Figma-макет, visual coverage обязательна до PASS. Функциональные
UI/E2E-прогоны визуал не закрывают. До verdiкта в matrix обязан присутствовать визуальный
узел либо зафиксированный typed gap с причиной; PASS по функциональным сценариям при
отсутствии визуального узла запрещён. Human review снимка обязателен, технический агент
его не заменяет. Урок 29086 (2026-11-23): вердикт 38/38 functional PASS был выдан до
визуальной сверки с макетом 15739:386575.

Применяй этот контракт для любой задачи, где карточка, Wiki, комментарий или
design review ссылаются на Figma. Макет обязателен как visual oracle, но не
является единственным источником бизнес-поведения и не вводит pixel-perfect
критерий.

## 1. Зафиксировать baseline

До проверки запиши:

- URL файла, page и точный node/frame ID;
- version history либо дату/время состояния макета;
- платформу, theme/mode, viewport и breakpoint;
- вариант и состояние компонента;
- тестовые данные и локаль;
- связанные requirement/acceptance criteria;
- согласованные исключения и известный design-system drift.

Без точного frame/version визуальная сверка имеет статус `DESIGN_BASELINE_UNKNOWN`,
а не PASS. Это не запрещает независимо подтверждённый продуктовый FAIL.

Ссылка из карточки или чата включает `figma-design-to-code`, даже если пользователь
не написал «Figma». Для testing и ретеста исполняемый gate проверяет фактическую
загрузку навыка, точную версию и узел, UI-результат текущего run/candidate/environment,
зону и состояние, привязанные source/runtime blobs. Поля и квитанции описаны в
контракте хранилища из корня репозитория:
`docs/slider-ai/slider-autotests/slider-context-storage.md#figma-перед-pass`.
Получение PNG без сверки, устаревшая версия, отсутствие доступа и функциональный
PASS не заменяют эту связь. Задача без Figma-источников не получает этот gate.

Разделяй три артефакта и не называй их одним baseline:

1. `figma_source_export` — неизменяемый экспорт exact frame с node ID,
   timestamp/version и hash;
2. `reviewed_browser_baseline` — browser-rendered снимок, который человек
   сверил с `figma_source_export` и явно одобрил как regression oracle;
3. `runtime_actual_and_diff` — результат обычного прогона относительно
   одобренного browser baseline.

Самостоятельно созданный runtime screenshot без source manifest и review
receipt не доказывает соответствие Figma и не разрешает visual PASS.

## 2. Разделить oracle

| Вопрос | Нормативный источник |
| --- | --- |
| Композиция, размеры, отступы, типографика, цвета, эффекты, visual states | Figma frame, Dev Mode, variables/tokens |
| Клик, сохранение, ошибка, permission, persistence и business transition | Wiki/specification/acceptance criteria |
| Намерение перехода и перечисленные interactive states | Figma Prototype/variants плюс requirement confirmation |
| Keyboard, name/role/value, focus, contrast и reflow | WCAG и browser semantics |
| Фактическая реализация | runtime DOM/computed style/accessibility tree/screenshot |

При конфликте источников фиксируй `REQUIREMENT_AMBIGUITY`; не выбирай удобный
oracle молча.

## 3. Построить модель

Инвентаризируй:

- structure: наличие, порядок, grouping и z-order;
- geometry: width/height, padding, gap, alignment, grid, clipping/overflow;
- typography: фактический font file/fallback, family, weight, size,
  line-height, letter-spacing, wrapping/ellipsis;
- color/effects: design token, background, text, border, icon, opacity,
  radius, shadow, blur, gradient stops;
- states: default, hover, focus, pressed, disabled, loading, success, error;
- responsive: explicit viewport, непосредственно до/на/после breakpoint,
  промежуточная и минимально поддерживаемая ширина, 200% zoom;
- data stress: empty, single, many, long text/word, multiline, large/negative
  values, missing media, alternate aspect ratio, RU/EN, slow/error response;
- accessibility: keyboard path, focus order/return/trap, semantic role/name,
  non-color state, contrast, target size и reflow.

Минимизируй комбинации risk-based pairwise, но обязательно сохрани seeds для
каждого явно показанного Figma state, breakpoint и высокорискового data class.

Для каждого frame веди строку `figma_evidence_v1`:

```yaml
frame_id:
group:
state:
variant:
source_export:
reviewed_browser_baseline:
critical_properties:
visual_test:
behavior_test:
accessibility_test:
manual_reason:
status: VISUAL_AUTOMATED | MANUAL_WITH_REASON | BLOCKED | UNCLASSIFIED
evidence: []
```

`critical_properties` содержит только визуально значимые свойства, заданные
макетом: применимые geometry/spacing, typography, fill/stroke/opacity,
radius/effects, clipping/overflow и wrapping. Полный `getComputedStyle()` не
является целью и создаёт ложную хрупкость.

## 4. Доказать наблюдение

Для каждого визуального кейса укажи:

- Figma frame/version;
- browser, OS, viewport, zoom и device pixel ratio;
- state и data fixture;
- expected visual properties;
- screenshot actual и при наличии approved expected/diff;
- DOM/computed-style evidence для спорного параметра;
- user-visible effect и классификацию.

Сначала стабилизируй fonts, images, layout и animations. Не считай дефектом
различие anti-aliasing, дробного округления или color profile без заметного
пользовательского эффекта.

## 5. Автоматизация

Автоматизируй стабильные контракты:

- semantic role/name/state и достижимость действия;
- critical dimensions, overflow и responsive transition;
- design tokens/computed styles критичных компонентов;
- небольшой component screenshot в фиксированном окружении;
- keyboard/focus и применимый accessibility scan.

Не используй как основной oracle координаты каждого элемента, full-page
pixel-perfect, широкие tolerance/masks, нестабильные CSS-классы или
автоматическое обновление baseline. Figma PNG служит первичной ручной
приёмкой; после неё browser-rendered baseline может стать regression oracle в
том же окружении.

Semantic/persistence test может быть связан с frame как behavior evidence, но
не увеличивает visual coverage. Считай отдельно по каждой группе:

```yaml
frames_total:
classified:
visual_automated:
behavior_automated:
accessibility_automated:
manual_with_reason:
blocked:
unclassified:
```

Завершение запрещено, пока сумма
`visual_automated + manual_with_reason + blocked` не равна `frames_total` либо
`unclassified != 0`. Каждый явно показанный frame обязан иметь собственный
visual test/parameter или конкретную manual/blocker reason.

## 6. Run receipt и review

До delivery независимый Reviewer проверяет frame inventory, раздельные
counters, baseline provenance, critical-property ledger, targeted run каждой
группы, один aggregate и согласованность receipt. Receipt хранит ровно один
`current_acceptance_run`; старые или инфраструктурно невалидные прогоны
переносятся в `historical_invalid_runs` и не участвуют в verdict.

Технический Independent Reviewer может быть агентом, но не заменяет человека,
одобряющего новый `reviewed_browser_baseline`. Уже одобренный baseline можно
переиспользовать при совпадении frame/version, состояния и окружения.
Автоматическое принятие нового снимка как ожидаемого запрещено.

При превышении visual threshold используй компактный candidate flow из
`agents/slider-ai-qa/references/bug-report-contract.md`: детерминированный
повтор одного node, expected/actual/diff/метрики, ручное решение и только
локальное изменение одобренного baseline либо порога. Массовое обновление
baseline и общее расширение tolerance по одному расхождению запрещены.

Отсутствующий review receipt или незавершённый visual gate сохраняет полную
приёмку `INCOMPLETE`, даже если semantic coverage прошло. Handoff с точными
gaps разрешён. Dirty owned diff до разрешённого delivery имеет статус
`AWAITING_DELIVERY_APPROVAL` и не отменяет QA evidence; clean-state требуется
после завершения delivery, а не до получения разрешения на commit.

## 7. Классификация

- `PRODUCT_BUG` — стабильное существенное нарушение утверждённого макета.
- `DESIGN_GAP` — отсутствует допустимый state/data/breakpoint.
- `DESIGN_SYSTEM_DRIFT` — расходятся component/token в макете и библиотеке.
- `REQUIREMENT_AMBIGUITY` — design и requirement противоречат друг другу.
- `TEST_DATA_ISSUE` — требуемое состояние нельзя получить на доступных данных.
- `ENVIRONMENT_ISSUE` — не загружен font/media/flag/resource.
- `ACCEPTABLE_RENDERING_VARIANCE` — несущественный raster/rounding noise.
- `ACCESSIBILITY_DEFECT` — visual match нарушает WCAG/browser semantics.
- `AUTOMATION_NOISE` — нестабильность baseline, animation или среды.

## Первичные источники

- Figma: Guide to inspecting; Variables in Dev Mode; Auto layout;
  Interactive components; Prototype triggers.
- Playwright: Visual comparisons; Locators; Best practices; Accessibility
  testing.
- W3C: WCAG 2.2 и Understanding Reflow.
