#!/bin/sh
set -eu

CANONICAL_PATH=${SLIDER_AUTOTESTS_CANONICAL_PATH:-/Volumes/SliderCS/slider/slider-autotests}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --canonical)
      [ "$#" -ge 2 ] || {
        echo "SLIDER AUTOTESTS PATH BLOCKED: --canonical требует путь" >&2
        exit 2
      }
      CANONICAL_PATH=$2
      shift 2
      ;;
    *)
      echo "Использование: $0 [--canonical PATH]; неизвестный параметр: $1" >&2
      exit 2
      ;;
  esac
done

git_identity() {
  path=$1
  identity=$(git -C "$path" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || {
    echo "SLIDER AUTOTESTS PATH BLOCKED: $path не является git checkout" >&2
    exit 1
  }
  printf '%s\n' "$identity"
}

if [ ! -d "$CANONICAL_PATH" ]; then
  echo "SLIDER AUTOTESTS PATH BLOCKED: canonical path отсутствует: $CANONICAL_PATH" >&2
  exit 1
fi

git_identity "$CANONICAL_PATH" >/dev/null
printf '%s\n' "$CANONICAL_PATH"
