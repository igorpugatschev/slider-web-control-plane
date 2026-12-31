# Repo Codex Skills discovery layer

Этот каталог нужен для official Codex Skills discovery.

Canonical Slider AI QA/SDET skill content хранится в:

```text
agents/slider-ai-qa/skills/
```

Файлы и директории в `.agents/skills/` являются generated discovery mirror, а
не вторым владельцем skills. Реальные каталоги используются вместо symlink,
чтобы одинаково работать на macOS, Linux и Windows с `core.symlinks=false`.

- Codex видел repo skills через официальный `.agents/skills` путь;
- существующие README/prompts продолжали ссылаться на
  `agents/slider-ai-qa/skills/`;
- проверка manifest и SHA-256 не допускала drift generated mirror.

Редактировать нужно только canonical source. После изменения выполните:

```bash
node scripts/sync-codex-skill-discovery.js --write
node scripts/sync-codex-skill-discovery.js --check
node scripts/check-codex-skills.js
```

Developer Mode, права администратора и системная политика symlink на Windows
не требуются. Регулярные lifecycle flow Slider AI обнаруживаются в
`.agents/skills/slider-qa-loop` и запускаются короткими entrypoint-промтами из
`agents/slider-ai-qa/prompts/`.
