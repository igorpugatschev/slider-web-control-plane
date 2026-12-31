#!/bin/sh
# Лончер Slider Context MCP (POSIX). Запускает stdio-сервер на python из .venv.
set -eu

ROOT="$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "VENV BLOCKED: не найден $PYTHON" >&2
  exit 78
fi

# Общая CA-подготовка с прямым Node → Python запуском.
exec "$PYTHON" "$ROOT/scripts/launch_slider_context_mcp.py"
