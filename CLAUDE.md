# Вход для Claude Code

Прочитай корневой `AGENTS.md`, затем `docs/agent-execution-policy.md` и
nested contract выбранного проекта. Это ссылки на единый процесс; отдельной
копии QA-правил здесь нет. Общие правила не ограничивают выбор основного клиента.

Делегирование — только native subagents; прямые API-вызовы других моделей запрещены. Текущие инструкции в
`agents/slider-ai-qa/` сохраняются как работающая реализация; не считай
клиентские команды, IAB и MCP автоматически доступными в Claude Code.
Перед зависимым этапом проверь capabilities и `context_gate_v1`; отсутствие
source evidence требует `BLOCKED_CONTEXT_GATE`. Не обходи browser/auth gates.
Полный QA-цикл Claude Code пока не подтверждён отдельным пилотом.
