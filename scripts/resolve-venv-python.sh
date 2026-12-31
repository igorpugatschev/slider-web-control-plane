#!/bin/sh
set -eu

PROJECT_DIR=${1:-.}
if [ ! -d "$PROJECT_DIR" ]; then
  echo "VENV BLOCKED: каталог репозитория не найден: $PROJECT_DIR" >&2
  exit 1
fi

PROJECT_DIR=$(cd "$PROJECT_DIR" && pwd -P)
# POSIX-раскладка venv (macOS/Linux): .venv/bin/python.
LOCAL_VENV_PYTHON="$PROJECT_DIR/.venv/bin/python"
if [ -x "$LOCAL_VENV_PYTHON" ]; then
  printf '%s\n' "$LOCAL_VENV_PYTHON"
  exit 0
fi
# Windows-раскладка venv (включая запуск из Git Bash/MSYS): .venv/Scripts/python.exe.
LOCAL_VENV_PYTHON_WIN="$PROJECT_DIR/.venv/Scripts/python.exe"
if [ -x "$LOCAL_VENV_PYTHON_WIN" ]; then
  printf '%s\n' "$LOCAL_VENV_PYTHON_WIN"
  exit 0
fi

GIT_COMMON_DIR=$(git -C "$PROJECT_DIR" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
if [ -n "$GIT_COMMON_DIR" ]; then
  REPOSITORY_ROOT=$(dirname "$GIT_COMMON_DIR")
  SHARED_VENV_PYTHON="$REPOSITORY_ROOT/.venv/bin/python"
  if [ -x "$SHARED_VENV_PYTHON" ]; then
    printf '%s\n' "$SHARED_VENV_PYTHON"
    exit 0
  fi
  SHARED_VENV_PYTHON_WIN="$REPOSITORY_ROOT/.venv/Scripts/python.exe"
  if [ -x "$SHARED_VENV_PYTHON_WIN" ]; then
    printf '%s\n' "$SHARED_VENV_PYTHON_WIN"
    exit 0
  fi
fi

echo "VENV BLOCKED: не найден .venv репозитория для $PROJECT_DIR" >&2
exit 1
