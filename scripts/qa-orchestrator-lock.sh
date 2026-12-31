#!/bin/sh
# Только короткий main-lease для Git-доставки; задачи/стенд не резервируются.
# Старые task-команды совместимы с прежними клиентами, но ничего не блокируют
# и не изменяют устаревшее состояние чужих задач. QA_MAIN_LOCK_DIR — override.
set -eu

ROOT="$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)"
# Общий корень клона: из linked worktree git-common-dir указывает на .git
# основного checkout. Вне git-репозитория fallback — корень скрипта.
common_dir="$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || common_dir=""
if [ -n "$common_dir" ]; then
  LOCK_ROOT="$(dirname -- "$common_dir")"
else
  LOCK_ROOT="$ROOT"
fi
MAIN_LOCK_DIR="${QA_MAIN_LOCK_DIR:-$LOCK_ROOT/.reports/main-lease}"
MAIN_OWNER_FILE="$MAIN_LOCK_DIR/owner"
MAIN_META_FILE="$MAIN_LOCK_DIR/meta"

usage() {
  echo "usage: $0 status | claim <orchestrator> <task[,task]> | release <orchestrator> | begin-build <orchestrator> <scope> | end-build <orchestrator> <scope> <evidence-ref>" >&2
  echo "       $0 main-status | main-claim <writer> | main-release <writer>" >&2
  exit 64
}

main_current_writer() {
  if [ -f "$MAIN_OWNER_FILE" ]; then
    /usr/bin/tr -d '\n' < "$MAIN_OWNER_FILE"
  fi
}

case "${1:-}" in
  status)
    echo "QA TASK LOCK: DISABLED — глобальной резервации задач и стенда нет; legacy-файлы игнорируются"
    exit 0
    ;;
  claim)
    orchestrator="${2:-}"
    task="${3:-}"
    [ -n "$orchestrator" ] && [ -n "$task" ] || usage
    echo "QA TASK LOCK: DISABLED — task=$task client=$orchestrator; claim не требуется и не резервирует стенд"
    exit 0
    ;;
  release)
    orchestrator="${2:-}"
    [ -n "$orchestrator" ] || usage
    echo "QA TASK LOCK: DISABLED — release не требуется; чужое legacy-состояние не изменено"
    exit 0
    ;;
  main-status)
    if [ ! -d "$MAIN_LOCK_DIR" ]; then
      echo "MAIN LEASE: FREE"
      exit 0
    fi
    writer="$(main_current_writer)"
    if [ -z "$writer" ]; then
      echo "MAIN LEASE: STALE (каталог есть, owner отсутствует)"
      exit 0
    fi
    echo "MAIN LEASE: HELD by $writer"
    [ ! -f "$MAIN_META_FILE" ] || /usr/bin/sed 's/^/  /' "$MAIN_META_FILE"
    exit 0
    ;;
  main-claim)
    writer="${2:-}"
    case "$writer" in
      # Явный список символов вместо [a-z]: в bash 3.2 на macOS диапазон
      # зависит от collation локали и пропускает заглавные буквы.
      ''|*[!abcdefghijklmnopqrstuvwxyz0123456789-]*) usage ;;
    esac
    if [ -d "$MAIN_LOCK_DIR" ]; then
      owner="$(main_current_writer)"
      if [ "$owner" = "$writer" ]; then
        echo "MAIN LEASE: ALREADY HELD by $writer"
        exit 0
      fi
      echo "MAIN LEASE: BLOCKED — уже удерживает '${owner:-unknown}'" >&2
      exit 1
    fi
    /bin/mkdir -p "$(dirname "$MAIN_LOCK_DIR")"
    if /bin/mkdir "$MAIN_LOCK_DIR" 2>/dev/null; then
      printf '%s' "$writer" > "$MAIN_OWNER_FILE"
      {
        echo "writer=$writer"
        echo "claimed_at=$(/bin/date -u +%Y-%m-%dT%H:%M:%SZ)"
        echo "pid=$$"
        echo "branch=$(git -C "$ROOT" branch --show-current 2>/dev/null || true)"
        echo "worktree=$ROOT"
        echo "head=$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || true)"
      } > "$MAIN_META_FILE"
      echo "MAIN LEASE: CLAIMED by $writer"
      exit 0
    fi
    echo "MAIN LEASE: BLOCKED — гонка за lease" >&2
    exit 1
    ;;
  main-release)
    writer="${2:-}"
    [ -n "$writer" ] || usage
    if [ ! -d "$MAIN_LOCK_DIR" ]; then
      echo "MAIN LEASE: FREE (release не требуется)"
      exit 0
    fi
    owner="$(main_current_writer)"
    if [ -z "$owner" ]; then
      /bin/rm -rf "$MAIN_LOCK_DIR"
      echo "MAIN LEASE: RELEASED STALE by $writer"
      exit 0
    fi
    if [ "$owner" != "$writer" ]; then
      echo "MAIN LEASE: RELEASE DENIED — держит '$owner', запрошено '$writer'" >&2
      exit 1
    fi
    /bin/rm -rf "$MAIN_LOCK_DIR"
    echo "MAIN LEASE: RELEASED by $writer"
    exit 0
    ;;
  begin-build|end-build)
    action="$1"; orchestrator="${2:-}"; task="${3:-}"
    [ -n "$orchestrator" ] && [ -n "$task" ] || usage
    if [ "$action" = end-build ]; then [ -n "${4:-}" ] || usage; fi
    echo "QA TASK LOCK: DISABLED — $action task=$task; build evidence хранится в checkpoint задачи, не в глобальном lock"
    ;;
  *)
    usage
    ;;
esac
