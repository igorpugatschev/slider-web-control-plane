---
name: figma-design-to-code
description: "Получать корпоративный Figma REST context для QA и официальный design context, screenshot, variables/assets и Code Connect перед реализацией; использовать при Figma URL и визуальной сверке, но не как источник бизнес-требований. Используй этот навык, когда в задаче есть Figma URL или нужна визуальная сверка с design context, variables/assets и Code Connect."
metadata:
  source: https://github.com/figma/mcp-server-guide
  mcp: figma
---

# Figma design context для QA

В Codex и других клиентах общего `slider-context` вызови
`slider_context_load_skill` с `skill: figma-design-to-code` и текущим
`session_id`, затем прочитай полный возвращённый текст. Сервер сам читает канон
и сохраняет хеш выдачи для этой сессии; флаг в verdict этого не заменяет.
OpenCode также поддерживает квитанцию успешного штатного skill hook.

Для QA и visual review используй `slider_figma_get_node` с `image=true`: канал
читает `CORP_FIGMA_TOKEN` из проектного `.env` и возвращает свойства узла и PNG.
Для максимальной полноты контекста (документ целиком, styles, components,
variables, карта image-fills, комментарии, PNG одним проходом) используй
`slider_figma_get_file` — тот же корпоративный токен, без OAuth и приложения
Figma; документ берётся полностью (`depth=0`). Недоступный эндпоинт (например,
variables на другом плане) возвращается typed gap-ом, остальные артефакты
сохраняются.
Для реализации по макету нужен отдельно включённый официальный Figma MCP: этот
skill обязателен перед `get_design_context`, а REST evidence не заменяет полный
design context. Не включай OAuth-канал в обычной QA-сессии автоматически.

## До вызова

1. Извлеки из ссылки точные `fileKey` и `nodeId`. Для `/design/` не угадывай
   отсутствующий `node-id`: запроси node-specific URL. Только для `/make/`
   используй документированное Figma значение `0:1`.
2. Установи `clientFrameworks` и `clientLanguages` по уже доказанному стеку;
   при неизвестности передай `unknown`.
3. В `skillNames` укажи `figma-design-to-code`.
4. Не задавай `disableCodeConnect=true`, кроме прямой просьбы пользователя.
5. Не задавай `excludeScreenshot=true`: screenshot является visual target.

## Контекст и реализация

- Если ответ помечен sparse, получи контекст видимых дочерних nodes по их
  точным ID; не реализуй экран по неполному дереву.
- Если текущий клиент сообщает о truncation, не считай receipt полным: разбей запрос
  по видимым дочерним nodes и повтори bounded retrieval.
- Figma определяет композицию, размеры, spacing, typography, colors, effects
  и показанные visual states. Бизнес-переходы, persistence и permissions бери
  из требований; accessibility — из WCAG и browser semantics.
- Сначала найди в проекте существующие компоненты, design tokens и assets.
  Code Connect mapping имеет приоритет перед созданием аналога с нуля.
- Адаптируй reference code к стеку проекта. Не копируй абсолютное
  позиционирование, если проектная layout-модель выражает тот же дизайн.
- Используй все видимые static assets. Не подменяй SVG/изображение приблизительным
  аналогом и не оставляй временные Figma URL в исходниках.

## Проверка

В QA ссылка из карточки или комментариев включает этот навык независимо от слов
в пользовательском промте. Фактически загрузи навык, а не только укажи его имя.
Для `testing`, включая ретест, PNG и функциональный PASS не закрывают visual review:
перед PASS свяжи exact node/version/зону/состояние с UI-результатом текущего этапа,
candidate и окружения по исполняемому контракту из корня репозитория:
`docs/slider-ai/slider-autotests/slider-context-storage.md#figma-перед-pass`.
Неполный доступ или устаревшее evidence не разрешают PASS, но не мешают
зафиксировать независимо подтверждённый FAIL.

После реализации сравни только запрошенный экран или компонент с исходным
screenshot в фиксированном viewport/state/data. Отдельно укажи:

- visual evidence;
- behavior evidence;
- accessibility evidence;
- непроверенные states, breakpoints и assets.

Для Slider QA дополнительно следуй `slider-test-design` и его
`figma-visual-oracle-contract.md`: semantic test не считается visual coverage,
а Figma не заменяет requirement oracle.

Перед сравнением подтверди, что выбранный узел соответствует нужной зоне и состоянию
по его СОДЕРЖИМОМУ (вложенные подписи, размеры, позиция), а не только по имени.
Урок 29086 (2026-11-23): узел 15739:387126 «Input number» оказался полем шрифта
«Начертание»/«16» в правой панели, а не компактным полем угла во floating toolbar;
сравнение measurement дало ложные расхождения (TEST_DATA_ISSUE). Визуальный отчёт
обязан содержать node ID, version макета и proof соответствия зоны/состояния.

## Fallback

Для QA успешный `slider_figma_get_node` обязан иметь `image=true`,
`channel=figma-rest-api` и не иметь `typed_gap`. Для реализации REST/browser
допустимы только как неполное evidence после доказанного `tool-unavailable`,
`auth-required`, `access-denied` или `rate-limited`. Не выдавай fallback за
полный design context, Code Connect или визуальный PASS.
