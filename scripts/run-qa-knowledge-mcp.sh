#!/bin/sh
# Лончер qa-knowledge MCP (POSIX). Запускает stdio-сервер на python из .venv.
set -eu

ROOT="$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "VENV BLOCKED: не найден $PYTHON" >&2
  exit 78
fi

exec "$PYTHON" "$ROOT/scripts/qa_knowledge_mcp.py"
