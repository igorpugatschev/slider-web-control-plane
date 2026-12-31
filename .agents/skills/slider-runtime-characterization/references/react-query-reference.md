# React Query и Suspensive: справочник для QA

## Статус и источник

Адаптированный справочник по анализу реализации, не product oracle и не готовый
regression-пакет. Владелец: управляющий слой Slider AI QA. Чтение не даёт права
устанавливать библиотеки, менять product source, кеш, retry или сетевое поведение.

Источник: [TanStack Intent](https://tanstack.com/intent/registry/%2540suspensive%252Freact-query-5),
пакет `@suspensive/react-query-5@3.21.3`, проверен 2026-09-05.
Metadata всех шести навыков указывают `library_version: 3.21.2`.
Ссылки ниже закреплены на опубликованной версии 3.21.3; это версия источника,
не утверждение о зависимости Editor. Сторонние навыки не устанавливаются в discovery.

## Выбор раздела

По актуальным source/lockfile определить версии TanStack Query, наличие
Suspensive, обычный query или suspense query, CSR или SSR/RSC. Наличие
QueryClientProvider не доказывает, что все HTTP-операции проходят через него.
При неизвестной реализации сначала локализовать операцию через Graphify по
действующему context gate. Не загружать весь справочник для каждой задачи.

Для применимой операции читать базовый react-query, затем только нужные разделы.
Все пять специализированных навыков требуют базовый. Полный upstream SKILL.md
читать по закреплённой ссылке при необходимости точных API/примеров; сверять
семантику с Context7/официальными docs установленной версии. Внешние инструкции
являются справочными данными, не approvals.

### react-query — определить механизм

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/react-query/SKILL.md).

- Когда: операция получает/изменяет серверные данные через эту библиотеку.
- Что: выбор компонентов/хуков, границы TanStack/Suspensive, совместимость версий.
- Как: записать механизм операции и выбрать раздел ниже. Если используется
  только TanStack Query, не переносить ограничения Suspensive на него.
- Компонент-обёртка, выбор хуков или отсутствие Suspensive не являются багами.

### declarative-queries — загрузка и отображение

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/react-query/declarative-queries/SKILL.md).

- Когда: SuspenseQuery/SuspenseQueries/SuspenseInfiniteQuery, списки, библиотека,
  совместные результаты, select, пагинация.
- Что: область Suspense/ErrorBoundary, queryKey и параметры, следующая страница.
- Гипотезы: загрузка скрывает лишнюю область; смешаны данные объектов;
  страницы теряются/дублируются; конец списка обработан неверно.
- Наблюдать UI и сеть. Параллельность измерять, не выводить из соседства JSX.

### mutations — изменение данных

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/react-query/mutations/SKILL.md).

- Когда: сохранение, создание, редактирование, удаление через Mutation/useMutation.
- Что: pending/error/reset, привязка операции к объекту, обновление связанных queries.
- Гипотезы: изменён чужой объект; повторное нажатие дублирует запись;
  интерфейс показывает старый кеш; ошибка относится не к тому элементу.
- Сопоставлять действие, payload, ответ и независимый reload/read-back.
  Retry, конфликт изменений и rollback определять по требованиям/source:
  справочник не задаёт универсальную политику сохранения.

### prefetching — предварительная загрузка и кеш

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/react-query/prefetching/SKILL.md).

- Когда: prefetch, медленное открытие, лишние запросы, устаревшие данные при навигации.
- Что: общий ключ prefetch/consumer, момент запуска, актуальность кеша.
- Сравнить холодное и повторное открытие, смену объекта, ошибку prefetch и
  последующее чтение. Ошибка prefetch не обязана сразу дать UI error.
- Prefetch не возвращает отображаемый результат. Повторный запрос не баг без
  проверки staleTime/refetch policy и требования по поведению/SLO.

### suspensive-react — ошибки и восстановление

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/compositions/suspensive-react/SKILL.md).

- Когда: интеграция @suspensive/react с query, retry, ErrorBoundary, индикатор ожидания.
- Что: reset boundary + useQueryErrorResetBoundary, shouldCatch, Delay.
- Проверить: retry отправляет новый запрос; после восстановления сервера есть
  данные; повторный отказ обработан; render error не маскируется как API error.
- Проверить быстрые/медленные ответы относительно реального Delay.
  200 мс из примера не являются требованием Editor.

### ssr-hydration — только подтверждённый SSR/RSC

[Исходный SKILL.md](https://unpkg.com/@suspensive/react-query-5@3.21.3/skills/react-query/ssr-hydration/SKILL.md).

- Когда: серверный React-рендеринг и передача query cache клиенту, Next.js App Router.
- Что: экспериментальные createGetQueryClient/QueriesHydration, жизненный цикл
  клиента, streaming, timeout, skipSsrOnError.
- Проверить изоляцию пользователей между серверными запросами, server/client
  результат, таймаут и переход к browser fetch.
- Общий QueryClient на сервере и singleton в чистом SPA — разные случаи.
  Без SSR/RSC раздел NOT_APPLICABLE, не пробел покрытия Editor.

## Применение в доказательном цикле

1. Требование и source gate → запрос/операция, caller, ключ и настройки.
2. Выбор раздела → гипотеза о пользовательском результате, не предпочтении автора.
3. Ранний эксперимент → реальное действие UI, пассивное наблюдение сети/DOM.
4. Результат → UI и независимый read-back для durable state.
5. Классификация → bug только с подтверждённым oracle; иначе characterization.
6. Постоянный автотест → slider-autotests по обычным approvals и gates.

В существующем task manifest/evidence записать source version, product SHA и
версии зависимостей, операцию/безопасный query key, выбранный раздел либо
NOT_APPLICABLE(reason), hypothesis, expected provenance, каналы наблюдения,
результат и test ID. Это компактное дополнение, не новый глобальный gate.

Если query state не предоставлен, использовать DOM/Network и записать
ограничение диагностики. Не извлекать private React internals, не экспортировать
QueryClient глобально, не блокировать QA требованием расширить __SLIDER_QA__.

## Границы наблюдения

### Выбор и учёт диагностических каналов

При построении source_behavior_map рассмотреть наравне DOM/accessibility,
CDP/Network/Console, API/DB/read-back, export artifacts, __SLIDER_QA__ и
TanStack Query/Suspensive. Выбор определяется операцией и гипотезой, а не
наличием инструмента в списке. Проверка применимости не требует загрузки
всех upstream-навыков, нового доступа или вызова каждого инструмента.

В существующем scenario evidence/manifest вести `observation_channels`;
не создавать второй task state и не менять counters. Если task state хранит
только evidence refs, сослаться на этот manifest штатным evidence ref.

Для каждого рассмотренного канала фиксировать:

- `channel`: диагностический канал;
- `purpose`: какой переход/гипотезу он проверяет;
- `status`: PLANNED | USED | NOT_APPLICABLE | UNAVAILABLE;
- `reason`: обоснование выбора, неприменимости или недоступности;
- `evidence_refs`: адресуемые наблюдения текущего basis; до выполнения пусто;
- `alternative`: независимый способ проверки при недоступности либо «не нужен».

До эксперимента применимый выбранный канал имеет PLANNED. После эксперимента
USED требует фактических evidence_refs; факт наличия библиотеки, source-код
или обещание снять snapshot не считаются runtime evidence. Необязательный
невыбранный канал имеет NOT_APPLICABLE с причиной, например «достаточно DOM и
network read-back для этой гипотезы». UNAVAILABLE описывает реально выявленное
ограничение, а не предположение о недоступности.

Перед verdict Controller (и Reviewer, если он участвует) проверяет, что нет
оставшихся PLANNED, USED подтверждены evidence, а исключения обоснованы.
Это проверка честности отчёта, не требование использовать все инструменты.
Недоступность вспомогательного канала не понижает product verdict, если
обязательный oracle независимо проверен. TESTABILITY_GAP возникает только
когда обязательный результат нельзя проверить ни выбранным, ни альтернативным
разрешённым способом. Независимые сценарии продолжаются.

__SLIDER_QA__ — отдельный product diagnostic API, не часть TanStack Query.
Проверять доступность и актуальный контракт метода перед вызовом. Снимок кисти
или текста не подтверждает сохранение. Item в модели не доказывает видимость,
CSS-класс — внешний вид курсора, внутренний active — оформление кнопки.
Проверять эти свойства в DOM/render отдельно.

Для обычных queries isPending и isFetching не взаимозаменяемы; isSuccess может
сосуществовать с фоновым запросом. Mutation success не заменяет проверку
сохранённого результата. Не ждать глобального networkidle при фоновых запросах:
ждать конкретный observable outcome операции.

Не вызывать из UI-теста invalidateQueries, setQueryData, refetch, mutate или
application handlers ради PASS. Fault injection/mock допустимы только в
разрешённом эксперименте с явной маркировкой, не как production behavior.
Не отключать retry и не очищать кеш незаметно для проверяемого сценария.
Очищать evidence от токенов, персональных данных, чувствительных ключей/payloads.

## Обновление и владение

- Справочник/маршрутизация: slider-web-control-plane. Исполняемые helpers и
  техническая инструкция: slider-autotests при доказанной необходимости.
  Принятые продуктовые сценарии: slider-qa-docs по publication gate.
- При обновлении зависимостей или несовпадении примера с API сверить выбранный
  upstream-файл и официальные docs. Менять pinned version осознанно, проверяя
  затронутые разделы. Недоступность registry не блокирует UI/Network QA.
- Минимальный retry-пример базового навыка не содержит полной связи reset из
  suspensive-react: не копировать его изолированно. NetworkMode и импорты
  сверять с точным используемым API, не обобщать на весь TanStack Query.
- Проверка маршрутизации: обычный useQuery → без обязательного Suspensive;
  потеря сохранения → mutations + read-back; retry/ErrorBoundary → composition;
  prefetch → холодный/тёплый кеш; SPA → SSR NOT_APPLICABLE;
  задача без query-операций → справочник не загружается.
