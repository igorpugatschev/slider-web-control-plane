#!/bin/sh
# Гейт: коммит в main control-plane требует удержания main-lease.
# Вызывается pre-commit хуком (.githooks/pre-commit); вне main — no-op.
# Правила: docs/slider-ai/parallel-writers.md («Доставка сериализуется main-lease»).
# Lease-каталог принадлежит основному checkout клона: main-claim пишет туда из
# любого linked worktree, а ветка main живёт только в основном checkout,
# поэтому гейт и claim всегда смотрят один каталог.
set -eu

ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
branch=$(git -C "$ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || true)
[ "$branch" = "main" ] || exit 0

LOCK_DIR="${QA_MAIN_LOCK_DIR:-$ROOT/.reports/main-lease}"
owner=""
if [ -d "$LOCK_DIR" ] && [ -f "$LOCK_DIR/owner" ]; then
  owner=$(cat "$LOCK_DIR/owner" 2>/dev/null || true)
fi
if [ -n "$owner" ]; then
  echo "MAIN LEASE GATE: OK (удерживает $owner)"
  exit 0
fi

echo "MAIN LEASE GATE BLOCKED: коммит в main без удержания main-lease." >&2
echo "Выполните: bash scripts/qa-orchestrator-lock.sh main-claim <writer>" >&2
exit 1
