#!/bin/sh
# Подготавливает отдельный linked worktree писателя (codex|opencode) в этом
# control-plane только по явному запросу. Изоляция не обязательна для сессий;
# доставка в main сериализуется коротким main-lease.
set -eu

usage() {
  echo "Usage: $0 [--dry-run] <writer> | [--dry-run] --prepare-existing <worktree>" >&2
  exit 2
}

dry_run=false
if [ "${1:-}" = "--dry-run" ]; then
  dry_run=true
  shift
fi
existing=
if [ "${1:-}" = "--prepare-existing" ]; then
  [ "$#" -eq 2 ] || usage
  existing=$(CDPATH="" cd -- "$2" && pwd -P)
  shift 2
else
  [ "$#" -eq 1 ] || usage
fi

writer=${1:-existing}
# Явный список символов вместо диапазона [a-z]: в bash 3.2 на macOS диапазон
# зависит от collation локали и пропускает заглавные буквы.
case "$writer" in
  ''|*[!abcdefghijklmnopqrstuvwxyz0123456789-]*) echo "writer должен состоять из строчных букв, цифр и дефиса" >&2; exit 2 ;;
esac

repo=$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)
common=$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)
# Окружение принадлежит основному checkout, даже при запуске из linked worktree.
repo=$(dirname "$common")
workspace_root=$(dirname -- "$repo")
worktrees_root=${SLIDER_CONTROL_WORKTREES_ROOT:-"$workspace_root/.worktrees"}
branch="writers/$writer"
target="$worktrees_root/slider-web-control-plane-$writer"

git -C "$repo" rev-parse --git-dir >/dev/null
git -C "$repo" show-ref --verify --quiet refs/remotes/origin/main || {
  echo "origin/main недоступен; сначала синхронизируйте remote" >&2
  exit 1
}

link_runtime_files() {
  worktree_path=$1
  if $dry_run; then
    printf 'status=WOULD_PREPARE\nworktree=%s\n' "$worktree_path"
    return
  fi
  for name in .venv .env; do
    source_path="$repo/$name"
    link_path="$worktree_path/$name"
    [ -e "$source_path" ] || continue
    if [ -e "$link_path" ] || [ -L "$link_path" ]; then
      continue
    fi
    ln -s "$source_path" "$link_path"
  done

  # Токен GitLab MCP читается из {file:.opencode/gitlab-token}; в worktree
  # нужен тот же локальный файл, но он не попадает в git.
  token_src="$repo/.opencode/gitlab-token"
  token_dst="$worktree_path/.opencode/gitlab-token"
  if [ -f "$token_src" ] && [ ! -e "$token_dst" ] && [ ! -L "$token_dst" ]; then
    mkdir -p "$worktree_path/.opencode"
    ln -s "$token_src" "$token_dst"
  fi

  # Локальный ignored-overlay клиента (mcp-local, permissions, references).
  # Он не tracked, поэтому в новом worktree его нужно скопировать отдельно;
  # без mcp-local.json штатный MCP-профиль писателя не поднимается.
  for overlay in opencode.jsonc .opencode/mcp-local.json; do
    overlay_src="$repo/$overlay"
    overlay_dst="$worktree_path/$overlay"
    [ -f "$overlay_src" ] || continue
    if [ -e "$overlay_dst" ] || [ -L "$overlay_dst" ]; then
      continue
    fi
    mkdir -p "$(dirname -- "$overlay_dst")"
    cp "$overlay_src" "$overlay_dst"
  done

  # MCP-лаунчеры и локальные инструменты ищут runtime-каталоги относительно
  # cwd сессии; в linked worktree связываем их с основным checkout.
  for runtime in .opencode/llm .opencode/node_modules \
    tools/playwright-mcp-runtime/node_modules tools/e2e-runtime/node_modules \
    tools/agent-desktop-runtime/node_modules; do
    runtime_src="$repo/$runtime"
    runtime_dst="$worktree_path/$runtime"
    [ -e "$runtime_src" ] || continue
    if [ -e "$runtime_dst" ] || [ -L "$runtime_dst" ]; then
      continue
    fi
    mkdir -p "$(dirname -- "$runtime_dst")"
    ln -s "$runtime_src" "$runtime_dst"
  done

  mkdir -p "$worktree_path/.reports"
}

if [ -n "$existing" ]; then
  target_common=$(git -C "$existing" rev-parse --path-format=absolute --git-common-dir)
  target_root=$(git -C "$existing" rev-parse --show-toplevel)
  target_root=$(CDPATH="" cd -- "$target_root" && pwd -P)
  [ "$target_common" = "$common" ] && [ "$existing" != "$repo" ] && [ "$existing" = "$target_root" ] || {
    echo "нужен linked worktree того же репозитория" >&2
    exit 1
  }
  link_runtime_files "$existing"
  if ! $dry_run; then
    printf 'status=PREPARED_EXISTING\nworktree=%s\n' "$existing"
  fi
  exit 0
fi

registered=$(git -C "$repo" worktree list --porcelain | awk -v ref="refs/heads/$branch" '
  $1 == "worktree" { path=$2 }
  $1 == "branch" && $2 == ref { print path }
')

if [ -n "$registered" ]; then
  comparable_target=$target
  if [ -d "$target" ]; then
    comparable_target=$(CDPATH="" cd -- "$target" && pwd -P)
  fi
  [ "$registered" = "$comparable_target" ] || {
    echo "ветка $branch уже закреплена за другим worktree: $registered" >&2
    exit 1
  }
  link_runtime_files "$registered"
  printf 'status=REUSED\nwriter=%s\nrepo=%s\nbranch=%s\nworktree=%s\n' \
    "$writer" "$repo" "$branch" "$registered"
  exit 0
fi

if [ -e "$target" ]; then
  echo "целевой путь существует, но не зарегистрирован как worktree: $target" >&2
  exit 1
fi

if $dry_run; then
  status=WOULD_ATTACH
  if ! git -C "$repo" show-ref --verify --quiet "refs/heads/$branch"; then
    status=WOULD_CREATE
  fi
  printf 'status=%s\nwriter=%s\nrepo=%s\nbranch=%s\nworktree=%s\nbase=origin/main\n' \
    "$status" "$writer" "$repo" "$branch" "$target"
  exit 0
fi

mkdir -p "$worktrees_root"
if git -C "$repo" show-ref --verify --quiet "refs/heads/$branch"; then
  git -C "$repo" worktree add "$target" "$branch"
else
  git -C "$repo" worktree add --no-track -b "$branch" "$target" origin/main
fi

link_runtime_files "$target"

printf 'status=CREATED\nwriter=%s\nrepo=%s\nbranch=%s\nworktree=%s\nhead=%s\n' \
  "$writer" "$repo" "$branch" "$target" "$(git -C "$target" rev-parse HEAD)"
