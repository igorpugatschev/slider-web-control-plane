#!/bin/sh
# Нативный фронтенд Редактора на Apple Silicon; API задаётся в .env.local.
# Порт и рабочий клон задаются флагами: параллельные версии — отдельный клон на порт.
set -eu
ROOT=$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)
EDITOR=${SLIDER_EDITOR_ROOT:-"$ROOT/../slider-web-editor"}
RUNTIME="$ROOT/.reports/native-editor/runtime"
ARCHIVE=node-v22.22.0-darwin-arm64.tar.gz
NODE_HOME="$RUNTIME/node-v22.22.0-darwin-arm64"
ACTION=run
PORT=3010

usage() {
  cat >&2 <<'USAGE'
Использование: sh scripts/native-editor-mac.sh [setup|run] [--port N] [--editor PATH]

  setup         установить переносимый Node v22.22.0 и зависимости в рабочий клон
  run           запустить dev-сервер (по умолчанию, порт 3010)
  --port N      порт dev-сервера; для параллельных версий — свой порт на клон
  --editor PATH рабочий клон Редактора (по умолчанию SLIDER_EDITOR_ROOT или ../slider-web-editor)
USAGE
}

while [ "$#" -gt 0 ]; do
  case "${1:-}" in
    setup|run) ACTION=$1; shift ;;
    --port)
      [ "$#" -ge 2 ] || { echo '--port требует значение' >&2; exit 64; }
      PORT=$2; shift 2 ;;
    --editor)
      [ "$#" -ge 2 ] || { echo '--editor требует путь' >&2; exit 64; }
      EDITOR=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 64 ;;
  esac
done

case "$PORT" in
  ''|*[!0-9]*) echo 'Порт должен быть числом.' >&2; exit 64 ;;
esac
if [ "$PORT" -lt 1024 ] || [ "$PORT" -gt 65535 ]; then
  echo 'Порт должен быть в диапазоне 1024-65535.' >&2
  exit 64
fi

if [ "$(uname -s)/$(uname -m)" != Darwin/arm64 ]; then
  echo 'Этот launcher предназначен только для macOS arm64.' >&2
  exit 1
fi

case "$ACTION" in
  setup)
    mkdir -p "$RUNTIME"
    if [ ! -x "$NODE_HOME/bin/node" ]; then
      curl -fL --retry 2 "https://nodejs.org/dist/v22.22.0/$ARCHIVE" -o "$RUNTIME/$ARCHIVE"
      curl -fL --retry 2 https://nodejs.org/dist/v22.22.0/SHASUMS256.txt -o "$RUNTIME/SHASUMS256.txt"
      (cd "$RUNTIME" && grep " $ARCHIVE\$" SHASUMS256.txt | shasum -a 256 -c - && tar -xzf "$ARCHIVE")
    fi
    export PATH="$NODE_HOME/bin:$PATH"
    [ "$(node --version)" = v22.22.0 ]
    corepack enable
    corepack prepare yarn@1.22.22 --activate
    cd "$EDITOR"
    HUSKY=0 yarn install --frozen-lockfile --non-interactive
    ;;
  run)
    [ -x "$NODE_HOME/bin/node" ] || { echo 'Сначала выполните setup.' >&2; exit 1; }
    [ -f "$EDITOR/.env.local" ] || { echo 'Настройте .env.local по runbook.' >&2; exit 1; }
    export PATH="$NODE_HOME/bin:$PATH"
    echo "Редактор: $EDITOR; http://127.0.0.1:$PORT/ (прокси — PROXY_URL из .env.local)" >&2
    cd "$EDITOR"
    exec yarn dev --host 127.0.0.1 --port "$PORT"
    ;;
  *)
    usage; exit 2 ;;
esac
