#!/bin/sh
set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(dirname "$SCRIPT_DIR")
cd "$REPO_ROOT"

MODE=smoke
case "${1:-}" in
  "")
    ;;
  --cross-repo)
    MODE=cross-repo
    ;;
  *)
    echo "Использование: $0 [--cross-repo]" >&2
    exit 2
    ;;
esac

PYTHON_BIN="$("$SCRIPT_DIR/resolve-venv-python.sh" "$REPO_ROOT")"
SLIDER_AUTOTESTS_ROOT=$("$SCRIPT_DIR/resolve-slider-autotests-path.sh")
SLIDER_QA_DOCS_DIR=$("$SCRIPT_DIR/resolve-qa-docs-path.sh")
QA_KNOWLEDGE_MIGRATION_MANIFEST=${QA_KNOWLEDGE_MIGRATION_MANIFEST:-}
REQUIRE_QA_KNOWLEDGE_MIGRATION=${REQUIRE_QA_KNOWLEDGE_MIGRATION:-0}
export SLIDER_AUTOTESTS_ROOT

node scripts/check-codemap.js
node scripts/check-control-plane-secrets.mjs
node scripts/generate-qa-launch-guide.mjs --check
node scripts/validate-prompt-flow-registry.mjs
node scripts/validate-prompt-state-contracts.mjs
node scripts/check-agent-flow-codemap.mjs
node scripts/generate-agent-docgraph.mjs --check

CANONICAL_PROMPTS="
agents/slider-ai-qa/prompts/slider-qa-stage-coverage-audit.md
agents/slider-ai-qa/prompts/slider-qa-verified-audit.md
agents/slider-ai-qa/prompts/slider-qa-released-sync.md
"

for prompt in $CANONICAL_PROMPTS; do
  NORMALIZED_PROMPT=$(tr '\n\t' '  ' < "$prompt" | awk '{$1=$1; print}')

  for marker in \
    "diagram_impact:" \
    "status: CURRENT | CANDIDATE_UPDATED | ACCEPTED_UPDATED | NEEDS_REFRESH | SKIP" \
    "matched_flow_ids: []" \
    "affected_transition_ids: []" \
    "candidate_artifact: null" \
    "acceptance_evidence: null" \
    "slider-qa-docs/docs/models/state-machines/catalog.md" \
    "source_behavior_map_sha256" \
    "transition branches" \
    "unclassified_transitions=0" \
    "Одна находка не останавливает остальные" \
    "Diagram syntax/self-test не является product evidence."
  do
    if ! printf '%s\n' "$NORMALIZED_PROMPT" | grep -F "$marker" >/dev/null; then
      echo "AGENT CONTRACT BLOCKED: $prompt не содержит marker: $marker" >&2
      exit 1
    fi
  done

  case "$prompt" in
    *slider-qa-stage-coverage-audit.md)
      for marker in \
        "До scenario ledger выполни обязательный diagram gate" \
        "candidate PUML delta" \
        "\`.reports/\`" \
        "accepted diagram не обновляй до явного human product decision"
      do
        if ! printf '%s\n' "$NORMALIZED_PROMPT" | grep -F "$marker" >/dev/null; then
          echo "AGENT CONTRACT BLOCKED: stage audit не содержит marker: $marker" >&2
          exit 1
        fi
      done
      ;;
    *slider-qa-verified-audit.md)
      for marker in \
        "До regression ledger выполни обязательный diagram gate" \
        "NEEDS_REFRESH" \
        "Accepted diagram обновляется только после явного human product decision"
      do
        if ! printf '%s\n' "$NORMALIZED_PROMPT" | grep -F "$marker" >/dev/null; then
          echo "AGENT CONTRACT BLOCKED: verified audit не содержит marker: $marker" >&2
          exit 1
        fi
      done
      ;;
    *slider-qa-released-sync.md)
      for marker in \
        "До release conversion ledger выполни обязательный diagram gate" \
        "ACCEPTED_UPDATED" \
        "доказанном release" \
        "явном human product decision" \
        "ничего не публикуй"
      do
        if ! printf '%s\n' "$NORMALIZED_PROMPT" | grep -F "$marker" >/dev/null; then
          echo "AGENT CONTRACT BLOCKED: released sync не содержит marker: $marker" >&2
          exit 1
        fi
      done
      ;;
  esac
done

EVIDENCE_CONTRACT=docs/slider-ai/slider-autotests/qa/agent-evidence-contract.md
NORMALIZED_EVIDENCE_CONTRACT=$(
  tr '\n\t' '  ' < "$EVIDENCE_CONTRACT" | awk '{$1=$1; print}'
)

# Маркеры содержат буквальные backticks; подстановка не требуется.
# shellcheck disable=SC2016
for marker in \
  'source_behavior_map_sha256: "<sha256>"' \
  'diagram_impact:' \
  'status: CURRENT' \
  'matched_flow_ids:' \
  'affected_transition_ids:' \
  'unclassified_transitions: 0' \
  'candidate_artifact:' \
  'acceptance_evidence:' \
  '`CANDIDATE_UPDATED` требует' \
  '`ACCEPTED_UPDATED` требует' \
  '`SKIP` требует' \
  'Пустые applicable lists'
do
  if ! printf '%s\n' "$NORMALIZED_EVIDENCE_CONTRACT" |
    grep -F "$marker" >/dev/null; then
    echo "AGENT CONTRACT BLOCKED: evidence contract не содержит marker: $marker" >&2
    exit 1
  fi
done

node scripts/check-codex-skills.js
"${PYTHON_BIN}" scripts/check_agent_metadata.py
node scripts/codex-skill-router.js --self-test
node scripts/check-agent-execution-policy.js
PYTHON_BIN="$PYTHON_BIN" node --test scripts/tests/test-agent-telemetry.mjs scripts/tests/test-agent-telemetry-retrieval.mjs
node --test scripts/tests/test-agent-execution-policy.mjs
node --test scripts/tests/test-qa-execution-ledger.mjs
node --test scripts/tests/test-opencode-project-mcp.mjs
node --test scripts/tests/test-graphify-workspace.mjs scripts/tests/test-graphify-mcp.mjs scripts/tests/test-graphify-locks.mjs
node --test scripts/tests/test-opencode-figma-context-gate.mjs
node scripts/check-agent-prompt-regression.js
node --test scripts/tests/test-agent-prompt-regression.mjs
node --test scripts/tests/codex-hooks/*.test.js
node --test scripts/tests/test-bitrix-iab-auth.mjs
node --test scripts/tests/test-qa-methodology-knowledge.mjs
node --test scripts/tests/test-powerpoint-reference-knowledge.mjs
node --test scripts/tests/test-slider-qa-task-state.mjs
node --test scripts/tests/test-slider-qa-active-records.mjs
node --test scripts/tests/test-prepare-slider-autotests-task-worktree.mjs scripts/tests/test-run-slider-qa-task-tests.mjs
node --test scripts/tests/test-knowledge-review-ledger.mjs
node --test scripts/tests/test-slider-qa-gate-status.mjs
node --test scripts/tests/test-skills-manifest.mjs
node --test scripts/tests/test-control-plane-secrets.mjs
node --test scripts/tests/test-qa-launch-guide.mjs
node --test scripts/tests/test-qa-batch.mjs
node --test scripts/tests/test-prompt-flow-registry.mjs
node --test scripts/tests/test-prompt-state-contracts.mjs
node --test scripts/tests/test-agent-flow-codemap.mjs
node --test scripts/tests/test-agent-docgraph.mjs
node --test scripts/tests/test-finalize-control-plane-change.mjs
node --test scripts/tests/test-isolated-control-plane-delivery.mjs
node --test scripts/tests/test-codemap-untracked-dir.mjs
git diff --check
"$PYTHON_BIN" -m pytest \
  scripts/tests/test_bitrix_readonly_intake.py \
  scripts/tests/test_bitrix_rest_read.py \
  scripts/tests/test_linked_context.py \
  scripts/tests/test_codex_skill_router.py \
  scripts/tests/test_configure_codex_support_mcp.py \
  scripts/tests/test_agent_client_environment.py \
  scripts/tests/test_codex_toml_writer.py \
  scripts/tests/test_bitrix_chat_read.py \
  scripts/tests/test_context_fetch.py \
  scripts/tests/test_document_artifacts.py \
  scripts/tests/test_figma_read.py \
  scripts/tests/test_font_coverage.py \
  scripts/tests/test_retrieval_telemetry.py \
  scripts/tests/test_qa_knowledge_query.py \
  scripts/tests/test_slider_rag.py \
  scripts/tests/test_slider_rag_impact.py \
  scripts/tests/test_slider_rag_explore.py \
  scripts/tests/test_slider_rag_affected.py \
  scripts/tests/test_slider_rag_scip.py \
  scripts/tests/test_slider_e5.py \
  scripts/tests/test_slider_context_qa_lifecycle.py \
  scripts/tests/test_qa_knowledge_mcp.py \
  scripts/tests/test_qa_knowledge_measure.py \
  scripts/tests/test_slider_ai_qa_memory_retrieval.py \
  scripts/tests/test_slider_ai_qa_memory_detectors.py \
  scripts/tests/test_slider_context_mcp.py \
  scripts/tests/test_slider_context_completion_review.py \
  scripts/tests/test_main_lease_gate.py \
  scripts/tests/test_editor_deploy_sh.py \
  scripts/tests/test_repository_venv_resolver.py \
  scripts/tests/test_qa_helper_preflight.py \
  scripts/tests/test_tools_requirements.py \
  scripts/tests/test_unified_slider_autotests_gate.py \
  scripts/tests/test_qa_task_watchdog.py \
  -q

if [ "$MODE" = "smoke" ]; then
  echo "AGENT LAYER SMOKE: PASS"
  echo "PRODUCT TESTS: run task-relevant pytest scenarios in $SLIDER_AUTOTESTS_ROOT"
  exit 0
fi

if [ ! -f "$SLIDER_QA_DOCS_DIR/scripts/check-qa-docs.js" ]; then
  echo "QA DOCS BLOCKED: не найден $SLIDER_QA_DOCS_DIR/scripts/check-qa-docs.js" >&2
  exit 1
fi

scripts/check-slider-autotests.sh
node "$SLIDER_QA_DOCS_DIR/scripts/check-qa-docs.js" \
  --root "$SLIDER_QA_DOCS_DIR" \
  --slider-autotests-path "$SLIDER_AUTOTESTS_ROOT"
if [ -n "$QA_KNOWLEDGE_MIGRATION_MANIFEST" ]; then
  if [ ! -f "$QA_KNOWLEDGE_MIGRATION_MANIFEST" ]; then
    echo "KNOWLEDGE MIGRATION BLOCKED: не найден $QA_KNOWLEDGE_MIGRATION_MANIFEST" >&2
    exit 1
  fi
  "$PYTHON_BIN" scripts/qa_knowledge_sync.py \
    --migration-manifest "$QA_KNOWLEDGE_MIGRATION_MANIFEST" \
    --docs-root "$SLIDER_QA_DOCS_DIR"
  echo "KNOWLEDGE MIGRATION CHECK: PASS"
else
  if [ "$REQUIRE_QA_KNOWLEDGE_MIGRATION" = "1" ]; then
    echo "KNOWLEDGE MIGRATION BLOCKED: обязательный manifest не передан" >&2
    exit 1
  fi
  echo "KNOWLEDGE MIGRATION CHECK: SKIP(reason=manifest not supplied)"
fi
echo "KNOWLEDGE SYNC CHECK: PASS"
echo "CROSS-REPO CONTROL CHECK: PASS"
