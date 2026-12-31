#!/bin/sh
set -eu

# Совместимый POSIX entrypoint; версия/аргументы принадлежат Node launcher.
# --default-launcher исключает повторное применение уже выбранного profile.script.
ROOT="$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)"
exec node "$ROOT/scripts/run-opencode-project-mcp.mjs" playwright --default-launcher
