#!/bin/sh
# Канонический путь к slider-qa-docs: явный override →_macOS-путь → соседний checkout.
set -eu

SCRIPT_DIR_QA_DOCS=$(cd "$(dirname "$0")" && pwd)

if [ -n "${SLIDER_QA_DOCS_DIR:-}" ]; then
  printf '%s\n' "$SLIDER_QA_DOCS_DIR"
  exit 0
fi

case "$(uname -s)" in
  Darwin) printf '%s\n' "/Volumes/SliderCS/slider/slider-qa-docs" ;;
  *)
    SLIDER_AUTOTESTS_ROOT=$("$SCRIPT_DIR_QA_DOCS/resolve-slider-autotests-path.sh")
    printf '%s\n' "$(dirname "$SLIDER_AUTOTESTS_ROOT")/slider-qa-docs"
    ;;
esac
