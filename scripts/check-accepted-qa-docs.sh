#!/bin/sh
set -eu

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH='' cd -- "$SCRIPT_DIR/.." && pwd)
SLIDER_AUTOTESTS_ROOT=$("$SCRIPT_DIR/resolve-slider-autotests-path.sh")
SLIDER_QA_DOCS_ROOT=$("$SCRIPT_DIR/resolve-qa-docs-path.sh")
PYTHON_BIN=$("$SCRIPT_DIR/resolve-venv-python.sh" "$REPO_ROOT")
QA_DOCS_CHECK="$SLIDER_QA_DOCS_ROOT/scripts/check-qa-docs.js"

# Проверка собирает pytest из файлов checkout, поэтому нужен доставленный main.
if [ "$(git -C "$SLIDER_AUTOTESTS_ROOT" branch --show-current)" != main ] ||
   [ "$(git -C "$SLIDER_AUTOTESTS_ROOT" rev-parse HEAD)" != "$(git -C "$SLIDER_AUTOTESTS_ROOT" rev-parse --verify refs/remotes/origin/main)" ] ||
   [ -n "$(git -C "$SLIDER_AUTOTESTS_ROOT" status --porcelain)" ]; then
  echo "QA DOCS ACCEPTANCE GATE BLOCKED: для публикации нужен чистый slider-autotests/main, совпадающий с origin/main" >&2
  exit 2
fi

if [ ! -f "$QA_DOCS_CHECK" ]; then
  echo "QA DOCS ACCEPTANCE GATE BLOCKED: отсутствует $QA_DOCS_CHECK" >&2
  exit 2
fi

node "$QA_DOCS_CHECK" \
  --root "$SLIDER_QA_DOCS_ROOT" \
  --slider-autotests-path "$SLIDER_AUTOTESTS_ROOT"

"$PYTHON_BIN" "$SCRIPT_DIR/check-test-automation-contract.py" \
  --qa-docs-dir "$SLIDER_QA_DOCS_ROOT" \
  --autotests-root "$SLIDER_AUTOTESTS_ROOT"

echo "QA DOCS ACCEPTANCE GATE: PASS"
