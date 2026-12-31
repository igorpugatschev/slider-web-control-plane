# Agent layer bootstrap

## Назначение

Этот runbook описывает, как перенести или восстановить slider-web-control-plane agent layer для
Slider AI QA/SDET так, чтобы Codex Skills discovery, prompts,
roles, MCP policy и проверки работали одинаково в новом checkout.

Runbook не переносит секреты. Секреты остаются в локальном vault
`~/.codex/local-secrets.env` и не попадают в git.

## Минимальный состав

| Layer | Artifact | Назначение |
| --- | --- | --- |
| Repo rules | `AGENTS.md` | Русский язык, границы workspace, secrets policy, Graphify-first |
| Skills discovery | `.agents/skills/` | Official Agent Skills discovery: копии canonical skills, синхронизация `scripts/sync-codex-skill-discovery.js --write` |
| Canonical skills | `agents/slider-ai-qa/skills/` | Основные Slider AI QA/SDET workflows |
| Prompts/roles | `agents/slider-ai-qa/prompts/`, `roles/` | Режимы release, targeted, stage, skill-review |
| QA-control docs | `docs/slider-ai/slider-autotests/` | Roadmap, evidence contract, MCP policy, pilot playbook, reports |
| Validation scripts | `scripts/check-codex-skills.js`, `scripts/check-agent-prompt-regression.js`, `scripts/check-agent-layer.sh`, `scripts/check-slider-autotests.sh` | Локальные unified regression gates |

## Bootstrap check

Dry-run проверка agent layer:

```bash
./scripts/check-agent-layer-bootstrap.sh --dry-run
```

Минимальный локальный smoke:

```bash
./scripts/check-agent-layer.sh
```

Он проверяет только минимальную работоспособность slider-web-control-plane agent layer. Для
явной проверки согласованности трёх QA-control репозиториев используйте:

```bash
./scripts/check-agent-layer.sh --cross-repo
```

Только этот режим вызывает `scripts/check-slider-autotests.sh` и
`slider-qa-docs/scripts/check-qa-docs.js`. Для isolated worktree пути задаются
через `SLIDER_AUTOTESTS_ROOT` и `SLIDER_QA_DOCS_DIR`; ручной `--collect-file`
канонической команде не нужен.

Оба режима проверяют инфраструктурные контракты, но не дают product verdict.
Реальное покрытие Slider AI обеспечивают task-relevant pytest-сценарии
`slider-autotests`, запущенные против подтверждённого olddev runtime.

Оба gate используют `scripts/resolve-venv-python.sh`: сначала `.venv` текущей
рабочей копии, затем `.venv` основной копии того же Git-репозитория. Поэтому
каноническая команда работает и из linked worktree без symlink; отсутствие
обоих окружений остаётся fail-closed статусом `VENV BLOCKED`.

## Основной QA-контур

Регулярная задача выполняется одним task-isolated Codex-сеансом по
`agents/slider-ai-qa/skills/slider-qa-loop/SKILL.md`. Роли служат
логическими фазами анализа и не запускаются как отдельные процессы.

Каноническая последовательность:

```text
task context → deployment/source identity → contract/source analysis →
risk-based scenarios → API/UI runtime → triage → product verdict
```

Для подтверждённого бага обязательны воспроизводимый bug report и manual
package. Запись в `slider-autotests`, merge и обновление принятой QA-базы выполняются
только после соответствующего human approval.

## Acceptance criteria

- `.agents/skills` содержит discovery entries для canonical skills.
- `node scripts/check-codex-skills.js` проходит без ошибок.
- `node scripts/check-agent-prompt-regression.js` проходит без ошибок.
- `.venv/bin/python scripts/build_impact_mapping.py --check` проходит в
  `slider-autotests`.
- `.venv/bin/python scripts/test_inventory.py --check-docs` проходит в
  `slider-autotests` и не изменяет другие репозитории.
- `.venv/bin/python -m pytest tests/ --collect-only -q` проходит в `slider-autotests`
  с временным `--alluredir` вне репозитория.
- `git diff --check` не выводит ошибок.
- Product source repos остаются read-only.
- Human gate для `APPROVE/REJECT` и release verdict сохранён.
- Product verdict основан на task-relevant runtime-проверках Slider AI, а не на
  self-tests управляющего слоя.
