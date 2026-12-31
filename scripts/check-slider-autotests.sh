#!/bin/sh
set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
SLIDER_AUTOTESTS_ROOT=$("$SCRIPT_DIR/resolve-slider-autotests-path.sh")
SLIDER_QA_DOCS_DIR=$("$SCRIPT_DIR/resolve-qa-docs-path.sh")
case "$(uname -s)" in
  Darwin) DEFAULT_ALLURE_DIR=/private/tmp/slider-autotests-unified-gate-allure ;;
  *) DEFAULT_ALLURE_DIR=${TMPDIR:-/tmp}/slider-autotests-unified-gate-allure ;;
esac
ALLURE_DIR=${SLIDER_AUTOTESTS_ALLURE_DIR:-$DEFAULT_ALLURE_DIR}
COLLECT_LOG="$ALLURE_DIR/collect-only.log"

if [ ! -d "$SLIDER_AUTOTESTS_ROOT" ]; then
  echo "slider-autotests не найден: $SLIDER_AUTOTESTS_ROOT" >&2
  exit 1
fi

PYTHON_BIN="$("$SCRIPT_DIR/resolve-venv-python.sh" "$SLIDER_AUTOTESTS_ROOT")"
# UTF-8-режим Python (PEP 540): без него Windows читает исходники и YAML в
# локали cp1251 и падает на не-ASCII содержимом при сборе тестов.
export PYTHONUTF8=1

cd "$SLIDER_AUTOTESTS_ROOT"
mkdir -p "$ALLURE_DIR"

POLICY_DOCS="README.md
docs/dev_guide/tech_stack.md
docs/dev_guide/database_verification.md
docs/dev_guide/writing_tests.md
docs/dev_guide/troubleshooting.md
docs/dev_guide/allure_reporting.md
docs/ui/UI_Automation_Plan.md"

for policy_doc in $POLICY_DOCS; do
  if ! grep -F "BLOCKED BY ENV" "$policy_doc" >/dev/null; then
    echo "$policy_doc: нет актуального правила BLOCKED BY ENV" >&2
    exit 1
  fi
done

# Запрещённые формулировки содержат буквальные backticks; подстановка не требуется.
# shellcheck disable=SC2016
for forbidden_skip_rule in \
  "Скипает тест" \
  "скипается автоматически" \
  "скипаются автоматически" \
  "автоматически скипает" \
  '→ `pytest.skip()`' \
  "skip при 404/502/503" \
  "skip при 504" \
  "SKIP_ON_RATE_LIMIT=true" \
  "SKIP_ON_TIMEOUT=true" \
  'обрабатывают это через `pytest.skip()`' \
  "Обработать 404 через pytest.skip()" \
  "Тесты уже обрабатывают 429 через pytest.skip()"; do
  for policy_doc in $POLICY_DOCS; do
    if grep -n -F "$forbidden_skip_rule" "$policy_doc" >&2; then
      echo "$policy_doc: найдено запрещённое legacy SKIP-правило" >&2
      exit 1
    fi
  done
done

git diff --check
"$PYTHON_BIN" "$SCRIPT_DIR/check-test-automation-contract.py" \
  --qa-docs-dir "$SLIDER_QA_DOCS_DIR" --autotests-root "$SLIDER_AUTOTESTS_ROOT"
node scripts/codemap-generate.mjs --root . --check
"$PYTHON_BIN" scripts/build_impact_mapping.py --check
"$PYTHON_BIN" scripts/test_inventory.py --check-docs
"$PYTHON_BIN" -m pytest framework_tests/test_codemap_generator.py framework_tests/test_build_impact_mapping.py framework_tests/test_test_inventory.py \
  -q -p no:cacheprovider --alluredir="$ALLURE_DIR"
if ! "$PYTHON_BIN" -m pytest framework_tests/ tests/ --collect-only -q \
  -p no:cacheprovider --alluredir="$ALLURE_DIR" > "$COLLECT_LOG" 2>&1; then
  tail -n 80 "$COLLECT_LOG" >&2
  exit 1
fi
tail -n 1 "$COLLECT_LOG"
