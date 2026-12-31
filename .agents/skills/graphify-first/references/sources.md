# Источники и границы адаптации

Официальный upstream-навык существует:
https://github.com/Graphify-Labs/graphify/blob/main/skills/graphify/skill.md
Он предназначен для построения мультимодального графа и содержит команды
установки, семантическую обработку и клиентские действия. Здесь адаптирован
маршрут запросов к уже установленному локальному MCP, а не скопирована вся
upstream-инструкция. Системный pip, cloud API и обязательные subagents из
upstream в этот маршрут не перенесены.

Контракты проверены по официальным источникам 26.10.2026:

- Репозиторий и CLI/MCP: https://github.com/Graphify-Labs/graphify
- Локальные MCP tools: https://graphiffy.com/docs/mcp-tools
- Стандарт формата: https://agentskills.io/specification
- Правила создания: https://agentskills.io/skill-creation/best-practices

Достоверность конкретных tool name/args устанавливается схемой подключённого
MCP. Hosted Graphify и локальный Graphify не смешиваются.

Проверенные в этой сессии действия: `graph_stats`, `query_graph`,
`get_neighbors`, уточнение source paths по графу и точное чтение исходников.
Обнаруженная ошибка — уже запущенный MCP сохранял старый `GRAPHIFY_OUT` и
добавлял старый относительный путь к новому центральному `project_path`.
Поэтому проверка свежего stdio-подключения включена в evals, а не заменена
наличием конфигурации. Остальные ограничения выведены из репозиторных
launcher/registry и официальных схем, а не объявлены результатами runtime.
