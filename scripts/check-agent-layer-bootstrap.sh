#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

DRY_RUN=false
if [ "${1:-}" = "--dry-run" ]; then
  DRY_RUN=true
fi

check_path() {
  if [ ! -e "$1" ]; then
    echo "FAIL: missing $1" >&2
    exit 1
  fi
  echo "OK: $1"
}

check_path "AGENTS.md"
check_path ".agents/skills"
check_path "agents/slider-ai-qa/README.md"
check_path "agents/slider-ai-qa/skills"
check_path "agents/slider-ai-qa/prompts"
check_path "agents/slider-ai-qa/roles"
check_path "docs/slider-ai/slider-autotests/mcp-allowlist-policy.md"
check_path "docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md"
check_path "docs/slider-ai/slider-autotests/qa/agent-layer-bootstrap.md"
check_path "scripts/check-codex-skills.js"
check_path "scripts/check-agent-prompt-regression.js"

node scripts/check-codex-skills.js
node scripts/check-agent-prompt-regression.js

if [ "$DRY_RUN" = true ]; then
  echo "DRY-RUN: bootstrap structure is ready; no changes applied."
else
  echo "Bootstrap structure is ready."
fi

echo "Manual-only MCP checks, run only after explicit user request:"
echo "  codebase_context(projectPath=\"/Volumes/SliderCS/slider/slider-web-control-plane\")"
echo "  codebase_context_index(projectPath=\"/Volumes/SliderCS/slider/slider-web-control-plane\")"
echo "  codebase_watch(action=\"stop\", projectPath=\"/Volumes/SliderCS/slider/slider-web-control-plane\")"
