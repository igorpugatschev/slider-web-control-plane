# Контракт переносимости путей агентского слоя

## Назначение

Агентский слой (`slider-web-control-plane`) должен переноситься на машину другого
специалиста: клонируется этот репозиторий и связанные `slider-autotests` и
`slider-qa-docs`, после чего любая выбранная модель (Codex, OpenCode, Claude
Code) ведёт QA/SDET-цикл. Абсолютные пути конкретного ПК не должны быть
обязательным условием работы.

## Логические корни и их разрешение

| Логический корень | Как получить физический путь |
| --- | --- |
| control-plane | каталог текущего репозитория (cwd или `Path(__file__).parents[1]`) |
| slider-autotests | `scripts/resolve-slider-autotests-path.sh` (не угадывать по имени) |
| slider-qa-docs | задаётся локальным ignored-профилем / переменной окружения |
| секреты проекта | `.env` в корне текущего проекта (`Path(__file__).parents[1] / ".env"`) |

## Правила

1. **Runtime-скрипты не хардкодят абсолютные пути.** `scripts/**/*.py` (кроме
   локального моста `telegram-codex-bridge` и тестов) не содержат
   `/Volumes/SliderCS` и `/Users/<user>/`. Это защищено гейтом
   `scripts/tests/test_no_absolute_paths.py`.
2. **Пути к репозиториям** вычисляются от `__file__`/cwd либо через resolver,
   а не через абсолютную константу.
3. **Документация и конфиги** могут содержать абсолютные пути текущего ПК как
   примеры (`AGENTS.md`, `ENVIRONMENT.md`, `configs/mcp/*.json`). На другой
   машине они не авторитетны: путь берётся из resolver/локального профиля.
4. **MCP-настройки** рендерятся из источника истины
   (`configs/mcp/slider-context.json`) под
   локальные пути клиента, а не собираются вручную и не переносятся копипастой.
5. **Discovery навыков** общий для клиентов: канон
   `agents/slider-ai-qa/skills/`, зеркало `.agents/skills/` (подхватывается
   OpenCode и Codex). Никаких третьих копий под конкретный клиент.

## Проверка на новом ПК

```bash
./.venv/bin/python -m pytest scripts/tests/test_no_absolute_paths.py -q
./scripts/check-agent-layer.sh
```

Если путь к `slider-autotests` не совпадает со стандартным, resolver и
`docs/slider-ai/slider-autotests/compatibility-path.md` описывают допустимый
локальный fallback и критерий его удаления.
