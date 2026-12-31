#!/bin/sh
# Обычная ветка в текущем проекте; ранее созданные рабочие деревья не переносим.
set -eu

die() { echo "$*" >&2; exit 1; }
usage() { echo "Использование: $0 [--dry-run] [--park] <task-id>" >&2; exit 2; }

dry_run=false
park=false
while [ "$#" -gt 1 ]; do
  case "$1" in
    --dry-run) dry_run=true ;;
    --park) park=true ;;
    *) usage ;;
  esac
  shift
done
[ "$#" -eq 1 ] || usage
case "$1" in ''|*[!0-9]*) echo "task-id должен состоять из цифр" >&2; exit 2 ;; esac
branch=codex/qa-$1
ref=refs/heads/$branch
remote=refs/remotes/origin/$branch
scripts=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ -n "${SLIDER_AUTOTESTS_ROOT:-}" ]; then
  repo=$("$scripts/resolve-slider-autotests-path.sh" --canonical "$SLIDER_AUTOTESTS_ROOT")
else
  repo=$("$scripts/resolve-slider-autotests-path.sh")
fi
repo=$(CDPATH='' cd -- "$repo" && pwd -P)

# Сериализуем только короткое переключение Git в одном клоне.
if ! $dry_run; then
  lock=$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)/qa-branch-switch.lock
  mkdir "$lock" || die "Другая подготовка ветки ещё не завершена: $lock"
  trap 'rmdir "$lock"' EXIT
  trap 'exit 1' HUP INT TERM
fi

target=$(git -C "$repo" for-each-ref --format='%(worktreepath)' "$ref")
target=${target:-$repo}
current=$(git -C "$repo" branch --show-current)
case "$current" in main|"$branch") ;; *) die "Сначала сохраните и освободите текущую ветку: ${current:-detached HEAD}" ;; esac
git_task() { git -C "$target" "$@"; }
clean() {
  changes=$(git_task status --porcelain --untracked-files=normal)
  [ -z "$changes" ] || die "В $target есть незакоммиченные изменения; сохраните их перед переключением или слиянием"
  for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply sequencer; do
    [ ! -e "$(git_task rev-parse --path-format=absolute --git-path "$state")" ] || die "В $target не завершена операция Git: $state"
  done
}
report() { printf 'status=%s\nrepo=%s\nbranch=%s\nworktree=%s\n' "$1" "$repo" "$branch" "$target"; }

if $park; then
  [ "$(git_task branch --show-current)" = "$branch" ] || die "Для сохранения нужна текущая ветка $branch"
  clean
  if $dry_run; then report WOULD_PARK; exit 0; fi
  git_task push -u origin "$ref:$ref"
  published=$(git_task ls-remote --exit-code origin "$ref")
  [ "${published%%[[:space:]]*}" = "$(git_task rev-parse HEAD)" ] || die "GitLab не подтвердил HEAD $branch"
  if [ "$target" = "$repo" ]; then git_task switch --no-overwrite-ignore main; fi
  report PARKED
  exit 0
fi

published=$(git_task ls-remote --heads origin "$ref")
if git_task show-ref --verify --quiet "$ref"; then
  status=REUSED
elif [ -n "$published" ]; then
  status=RESTORED
else
  status=CREATED
fi
if $dry_run; then
  case "$status" in
    CREATED) report WOULD_CREATE ;;
    RESTORED) report WOULD_RESTORE ;;
    REUSED) report WOULD_REUSE ;;
  esac
  exit 0
fi

set -- refs/heads/main:refs/remotes/origin/main
if [ -n "$published" ]; then set -- "$@" "$ref:$remote"; fi
git_task fetch --no-tags origin "$@"
if [ "$current" = main ] && [ "$target" = "$repo" ]; then
  clean
  git_task merge-base --is-ancestor HEAD origin/main || die "Локальный main содержит неопубликованные коммиты"
  git_task merge --ff-only --no-overwrite-ignore origin/main
fi
case "$status" in
  CREATED) git_task switch --no-overwrite-ignore --no-track -c "$branch" origin/main ;;
  RESTORED) git_task switch --no-overwrite-ignore --track -c "$branch" "$remote" ;;
  REUSED)
    if [ "$(git_task branch --show-current)" != "$branch" ]; then
      clean
      git_task switch --no-overwrite-ignore "$branch"
    fi ;;
esac
if [ -n "$published" ] && ! git_task merge-base --is-ancestor "$remote" HEAD; then
  clean
  git_task merge --ff-only --no-overwrite-ignore "$remote" || die "Локальная и опубликованная $branch разошлись; согласуйте коммиты в этой ветке"
fi
if ! git_task merge-base --is-ancestor origin/main HEAD; then
  clean
  git_task merge --no-edit --no-overwrite-ignore origin/main
fi
report "$status"
printf 'head=%s\n' "$(git_task rev-parse HEAD)"
