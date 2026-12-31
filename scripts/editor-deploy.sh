#!/bin/sh
# Деплой кандидата на этапе testing. Вариант деплоя обязателен:
#   local  — собственный локальный стенд (native-local, evidence deployment.target=local)
#   olddev — сборка стенда через webhook (evidence deployment.target=olddev)
# Команда пользователя без варианта не является разрешением на деплой.
set -eu
ROOT=$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)

TARGET=
FRONTEND_SHA=
BACKEND_SHA=
TASK_ID=
PORT=3010
BASE_CLONE=${SLIDER_EDITOR_ROOT:-"$ROOT/../slider-web-editor"}
APPLY=0
START=0
DRY_RUN=0

usage() {
  cat >&2 <<'USAGE'
Использование: sh scripts/editor-deploy.sh --target local|olddev [параметры]

  --target local|olddev  обязательный вариант деплоя этапа testing
  --frontend-sha SHA     полный SHA фронтенда Редактора (обязателен для обоих вариантов)
  --backend-sha SHA      полный SHA бэкенда (обязателен для olddev)
  --task-id ID           ID задачи Bitrix; worktree готовится в .reports/qa-editor/<ID>/editor
  --port N               порт локального стенда (local, по умолчанию 3010)
  --base-clone PATH      клон-источник node_modules и .env.local (по умолчанию SLIDER_EDITOR_ROOT)
  --apply                local: выполнить подготовку клона; без флага печатается только план
  --start                local: запустить dev-сервер после подготовки (требует --apply)
  --dry-run              olddev: показать запрос к webhook без отправки
  -h, --help             эта справка

Варианты не смешиваются: локальный receipt (native-local / docker-sandbox) допустим
только в testing и не доказывает сборку стенда; olddev receipt не подменяет
локальный. Evidence фиксирует deployment.target вместе с режимом.
USAGE
}

require_sha() {
  label=$1
  value=$2
  case "$value" in
    ''|*[!0-9a-fA-F]*) echo "$label: нужен полный commit SHA" >&2; exit 64 ;;
  esac
  if [ "${#value}" -ne 40 ]; then
    echo "$label: нужен полный commit SHA" >&2
    exit 64
  fi
}

while [ "$#" -gt 0 ]; do
  case "${1:-}" in
    --target|--frontend-sha|--backend-sha|--task-id|--port|--base-clone)
      [ "$#" -ge 2 ] || { echo "$1 требует значение" >&2; exit 64; }
      case "$1" in
        --target) TARGET=$2 ;;
        --frontend-sha) FRONTEND_SHA=$2 ;;
        --backend-sha) BACKEND_SHA=$2 ;;
        --task-id) TASK_ID=$2 ;;
        --port) PORT=$2 ;;
        --base-clone) BASE_CLONE=$2 ;;
      esac
      shift 2 ;;
    --apply) APPLY=1; shift ;;
    --start) START=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 64 ;;
  esac
done

if [ -z "$TARGET" ]; then
  echo 'Не указан вариант деплоя: --target local|olddev. Без варианта деплой не выполняется (WAITING_DEPLOY).' >&2
  exit 64
fi
case "$TARGET" in
  local|olddev) ;;
  *) echo 'Неизвестный --target: допустимо local или olddev.' >&2; exit 64 ;;
esac
require_sha '--frontend-sha' "$FRONTEND_SHA"

if [ "$TARGET" = olddev ]; then
  require_sha '--backend-sha' "$BACKEND_SHA"
  if [ "$APPLY" -eq 1 ] || [ "$START" -eq 1 ]; then
    echo '--apply и --start относятся только к --target local.' >&2
    exit 64
  fi
  echo "deploy_target: olddev"
  echo "candidate: frontend=$FRONTEND_SHA backend=$BACKEND_SHA"
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '%s\n' "DEPLOY_DRY_RUN: POST ${EDITOR_BUILD_WEBHOOK_URL:-http://193.168.3.106:8001}/bash/editor-build.sh?frontend_commit=$FRONTEND_SHA&backend_commit=$BACKEND_SHA"
    exit 0
  fi
  sh "$ROOT/scripts/editor-build-webhook.sh" "$FRONTEND_SHA" "$BACKEND_SHA"
  echo 'evidence: deployment.mode=editor-build deployment.target=olddev deployment.receipt=build:<terminal id>'
  exit 0
fi

case "$PORT" in
  ''|*[!0-9]*) echo 'Порт должен быть числом.' >&2; exit 64 ;;
esac
if [ "$PORT" -lt 1024 ] || [ "$PORT" -gt 65535 ]; then
  echo 'Порт должен быть в диапазоне 1024-65535.' >&2
  exit 64
fi
if [ "$DRY_RUN" -eq 1 ]; then
  APPLY=0
  START=0
fi
if [ "$START" -eq 1 ] && [ "$APPLY" -eq 0 ]; then
  echo '--start требует --apply: сначала подготовка клона.' >&2
  exit 64
fi

WORK_ID=${TASK_ID:-$FRONTEND_SHA}
WORK_ROOT="$ROOT/.reports/qa-editor/$WORK_ID"
EDITOR="$WORK_ROOT/editor"
SHORT_SHA=$(printf '%s' "$FRONTEND_SHA" | cut -c1-8 | tr 'A-F' 'a-f')
RECEIPT="local:$PORT-$SHORT_SHA"

echo "deploy_target: local"
echo "candidate: frontend=$FRONTEND_SHA backend=${BACKEND_SHA:-olddev-current}"
echo "worktree: $EDITOR (disposable-клон от $BASE_CLONE)"
echo "port: $PORT"
echo "receipt: $RECEIPT"
echo 'evidence: deployment.mode=native-local (или docker-sandbox) deployment.target=local deployment.receipt='"$RECEIPT"

if [ "$APPLY" -eq 0 ]; then
  echo 'DEPLOY_PLAN: подготовка не выполнена; повторите с --apply (и --start для запуска dev-сервера).'
  exit 0
fi

mkdir -p "$WORK_ROOT"
if [ -d "$EDITOR/.git" ]; then
  HEAD_SHA=$(git -C "$EDITOR" rev-parse HEAD)
  if [ "$HEAD_SHA" != "$FRONTEND_SHA" ]; then
    echo "Существующий клон на другом SHA ($HEAD_SHA): не переключаю чужой candidate." >&2
    exit 1
  fi
else
  git clone --quiet "$BASE_CLONE" "$EDITOR"
  git -C "$EDITOR" -c advice.detachedHead=false checkout --quiet --detach "$FRONTEND_SHA"
fi
if [ ! -d "$EDITOR/node_modules" ] && [ -d "$BASE_CLONE/node_modules" ]; then
  cp -Rc "$BASE_CLONE/node_modules" "$EDITOR/node_modules" 2>/dev/null ||
    cp -R "$BASE_CLONE/node_modules" "$EDITOR/node_modules"
fi
if [ ! -f "$EDITOR/.env.local" ] && [ -f "$BASE_CLONE/.env.local" ]; then
  cp "$BASE_CLONE/.env.local" "$EDITOR/.env.local"
fi
if [ ! -f "$EDITOR/.env.local" ]; then
  echo "Нужен .env.local в $EDITOR (PROXY_URL на olddev) — см. runbook нативного стенда." >&2
  exit 1
fi
if command -v lsof >/dev/null 2>&1 && lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Порт $PORT уже занят: выберите другой --port." >&2
  exit 1
fi

if [ "$START" -eq 1 ]; then
  exec sh "$ROOT/scripts/native-editor-mac.sh" run --port "$PORT" --editor "$EDITOR"
fi
echo "DEPLOY_READY: клон подготовлен; запуск — sh scripts/native-editor-mac.sh run --port $PORT --editor $EDITOR"
