#!/bin/sh

set -eu

LABEL="com.formacepht.telegram-codex-bridge"
REPO="/Volumes/SliderCS/slider/slider-web-control-plane"
PYTHON="$REPO/.venv/bin/python"
CODEX_BINARY="/Applications/ChatGPT.app/Contents/Resources/codex"
ENV_FILE="$REPO/.env"
TEMPLATE="$REPO/configs/telegram-codex-bridge/$LABEL.plist.template"
SUPPORT_DIR="/home/qa/Library/Application Support/TelegramCodexBridge"
TARGET_PLIST="/home/qa/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"
CONFIRMATION="UNINSTALL $LABEL"

usage() {
  echo "Использование: $0 --dry-run|--install|--uninstall" >&2
  exit 2
}

preflight() {
  test -x "$PYTHON" || {
    echo "Ошибка: отсутствует исполняемый $PYTHON" >&2
    exit 1
  }
  test -x "$CODEX_BINARY" || {
    echo "Ошибка: отсутствует совместимый Codex binary $CODEX_BINARY" >&2
    exit 1
  }
  test -f "$TEMPLATE" || {
    echo "Ошибка: отсутствует шаблон $TEMPLATE" >&2
    exit 1
  }
  plutil -lint "$TEMPLATE" >/dev/null
  "$PYTHON" -c "import telegram_codex_bridge" >/dev/null

  if [ -f "$ENV_FILE" ]; then
    mode=$(stat -f '%Lp' "$ENV_FILE")
    [ "$mode" = "600" ] || {
      echo "Ошибка: права $ENV_FILE должны быть 600" >&2
      exit 1
    }
  fi
}

[ "$#" -eq 1 ] || usage

case "$1" in
  --dry-run)
    preflight
    echo "Проверено: Python, import bridge, plist и права .env (если файл существует)."
    echo "При --install: создать каталог поддержки 700, установить plist 600,"
    echo "затем bootstrap и kickstart $DOMAIN/$LABEL."
    echo "effects=none"
    ;;
  --install)
    preflight
    mkdir -p "$SUPPORT_DIR"
    chmod 700 "$SUPPORT_DIR"
    install -m 600 "$TEMPLATE" "$TARGET_PLIST"
    launchctl bootstrap "$DOMAIN" "$TARGET_PLIST"
    launchctl kickstart -k "$DOMAIN/$LABEL"
    echo "LaunchAgent установлен: $DOMAIN/$LABEL"
    ;;
  --uninstall)
    printf 'Введите точно "%s": ' "$CONFIRMATION"
    IFS= read -r answer
    [ "$answer" = "$CONFIRMATION" ] || {
      echo "Отменено: подтверждение не совпало." >&2
      exit 1
    }
    launchctl bootout "$DOMAIN" "$TARGET_PLIST"
    echo "LaunchAgent остановлен. База, Keychain и plist сохранены."
    ;;
  *)
    usage
    ;;
esac
