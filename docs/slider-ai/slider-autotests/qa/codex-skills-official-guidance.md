# Agent Skills official guidance для Slider AI QA

## Назначение

Документ фиксирует, как `slider-web-control-plane` применяет стандарт Agent
Skills (передан Anthropic в Linux Foundation) к Slider AI QA/SDET agent layer.

## Официальные источники

- `https://agentskills.io/specification` — формат skill, frontmatter и
  progressive disclosure.
- `https://agentskills.io/skill-creation/best-practices` — правила создания
  skill: реальный опыт, бюджет контекста, gotchas, калибровка строгости.
- `https://agentskills.io/skill-creation/evaluating-skills` — проверка качества
  на реальных задачах.
- `https://developers.openai.com/codex/skills` и
  `https://developers.openai.com/codex/plugins/build` — клиентская реализация
  Codex, не источник стандарта.

## Правила стандарта

- Skill — директория с обязательным `SKILL.md`.
- Frontmatter: `name` (≤ 64 символов, только строчные латинские буквы, цифры и
  дефисы, совпадает с именем каталога) и `description` (≤ 1024 символов).
- `description` описывает и что делает skill, и когда его использовать. Именно
  он читается на старте, поэтому триггер в описании решает, будет ли skill
  активирован.
- `SKILL.md` — примерно 5000 токенов; репозиторийный гейт — не более 540 строк
  (`scripts/check-codex-skills.js`, отклонение от официальных 500 закреплено
  директивой владельца 2026-11-05 — блок «Архитектура продукта» в
  slider-test-design). Детали выносятся в `references/`, причём для каждого
  файла указывается, когда его читать.
- Допустимые директории: `references/`, `scripts/`, `assets/`; ссылки на файлы
  держатся на один уровень от `SKILL.md`.
- Frontmatter должен быть валидным YAML: plain scalar с `: ` ломает парсер,
  значение берётся в кавычки.
- Gotchas — самая ценная часть skill. Каждая исправленная ошибка агента
  добавляется в список типичных ошибок.
- Для хрупких шагов даётся точная команда; там, где допустима вариативность,
  объясняется причина выбора. Вместо меню равноправных опций — один default.
- Skill создаётся из реально выполненной задачи, а не из общих знаний модели.

## Решение slider-web-control-plane

Canonical skill content остаётся в:

```text
agents/slider-ai-qa/skills/
```

Discovery layer для клиентов создаётся в:

```text
.agents/skills/
```

`.agents/skills/<skill-name>` — копия canonical skill directory, а не symlink.
Копии синхронизируются командой `node scripts/sync-codex-skill-discovery.js
--write`; drift проверяется режимом `--check`.

## Policy

- Один skill — одна QA/SDET задача или один устойчивый workflow.
- Descriptions на русском, кроме технических имён, API и tool names. Формат:
  `<что делает>. Используй этот навык, когда ...` с перечислением ситуаций
  активации, включая те, которые пользователь не называет напрямую.
- Лимиты: description ≤ 1024 символов, `SKILL.md` ≤ 540 строк (репозиторийный
  гейт; официальная рекомендация — 500, отклонение закреплено директивой
  владельца 2026-11-05). Подробности — в `references/` с явным условием чтения.
- Critical always-on skills могут иметь implicit invocation.
- Risky/adversarial/security skills должны иметь
  `policy.allow_implicit_invocation: false`.
- Scripts используются только для deterministic checks или повторяемой
  диагностики.
- `agents/openai.yaml` — необязательный клиентский артефакт; его отсутствие не
  делает skill неполным.
- Plugin packaging не выполняется, пока skills не стабилизированы в repo layer.

## Проверка

```bash
node scripts/check-codex-skills.js
node scripts/sync-codex-skill-discovery.js --check
git diff --check
```

`check-codex-skills.js` проверяет: имя и совпадение с каталогом, обязательный
`description`, лимит 1024 символа, наличие условия активации, валидность YAML
frontmatter, лимит 500 строк, discovery-зеркало, запись в
`configs/skills-manifest.json` и объявленные MCP-зависимости.

При наличии установленного `skills-ref` дополнительно выполняется
`skills-ref validate <skill-dir>`.
