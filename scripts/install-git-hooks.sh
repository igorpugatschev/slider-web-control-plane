#!/bin/sh
set -eu

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(dirname "$SCRIPT_DIR")
cd "$REPO_ROOT"

chmod +x .githooks/pre-commit
git config core.hooksPath .githooks

ACTUAL=$(git config --get core.hooksPath || true)
if [ "$ACTUAL" != ".githooks" ]; then
  echo "GIT HOOKS: FAIL — core.hooksPath=$ACTUAL" >&2
  exit 1
fi

echo "GIT HOOKS: PASS — core.hooksPath=.githooks"
