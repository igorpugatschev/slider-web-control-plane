#!/bin/sh
# Перезапуск сборки Slider Web Editor через внутренний webhook.
set -eu

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <frontend-sha> <backend-sha> (только после разрешения пользователя на этот candidate)" >&2
  exit 64
fi
for sha in "$1" "$2"; do
  case "$sha" in *[!0-9a-fA-F]*|'') echo "Нужен полный commit SHA" >&2; exit 64;; esac
  [ "${#sha}" -eq 40 ] || { echo "Нужен полный commit SHA" >&2; exit 64; }
done

WEBHOOK_BASE_URL=${EDITOR_BUILD_WEBHOOK_URL:-http://193.168.3.106:8001}
WEBHOOK_TIMEOUT=${EDITOR_BUILD_WEBHOOK_TIMEOUT:-900}
endpoint="${WEBHOOK_BASE_URL%/}/bash/editor-build.sh?frontend_commit=$1&backend_commit=$2"

# Состояние конкретного запроса сохраняет Controller в task checkpoint.
# Глобальная резервация стенда запрещена; timeout не доказывает отмену Popen.

if ! response=$(curl --fail --silent --show-error \
  --max-time "$WEBHOOK_TIMEOUT" \
  --request POST "$endpoint"); then
  echo "DEPLOY_UNKNOWN: сохраните состояние запроса в checkpoint задачи; автоматический повтор запрещён" >&2
  exit 1
fi

case "$response" in
  *'"success":true'*)
    printf '%s\n' 'DEPLOY_REQUEST_ACCEPTED: дождитесь terminal build evidence и проверьте runtime SHA; общий QA-lock не используется'
    ;;
  *)
    printf '%s\n' 'DEPLOY_UNKNOWN: неожиданный ответ; сохраните checkpoint задачи, автоматический повтор запрещён' >&2
    exit 1
    ;;
esac
