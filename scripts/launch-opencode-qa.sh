#!/bin/sh
# Лончер OpenCode по прямому указанию пользователя.
# Читает проектный .env и экспортирует только нужные переменные, затем запускает opencode.
# Значения секретов не печатаются.
#
# Режимы запуска (порядок аргументов свободный, можно совмещать):
#   --port N [--hostname H]  запуск на выбранном порту; сессия выбирается вручную в UI;
#   --session ses_...        запуск сразу в указанной пользователем ранее сессии.
# Исключение по прямому решению владельца: закреплённая сессия с GLM-5.3-Flash.
# Прочий выбор модели через лончер запрещён (model_selection=user_manual); историю сессии
# при --session агент проверяет по сообщению пользователя до вызова лончера.
set -eu

if [ "$#" -eq 0 ]; then
  echo "OPENCODE QA: укажите --port N и/или --session ses_*; выбор модели запрещён." >&2
  exit 64
fi

port_seen=0
session_seen=0
session_id=
selected_model=
arg=
val=
i=1
while [ "$i" -le "$#" ]; do
  eval "arg=\${$i}"
  case "$arg" in
    --port)
      i=$((i + 1))
      if [ "$i" -gt "$#" ]; then
        echo "OPENCODE QA: после --port нужен номер порта." >&2
        exit 64
      fi
      eval "val=\${$i}"
      case "$val" in
        '' | *[!0-9]*)
          echo "OPENCODE QA: порт должен быть числом, получено: $val" >&2
          exit 64
          ;;
      esac
      port_seen=1
      ;;
    --hostname)
      i=$((i + 1))
      if [ "$i" -gt "$#" ]; then
        echo "OPENCODE QA: после --hostname нужно значение." >&2
        exit 64
      fi
      ;;
    --session)
      i=$((i + 1))
      if [ "$i" -gt "$#" ]; then
        echo "OPENCODE QA: после --session нужен ID вида ses_*." >&2
        exit 64
      fi
      eval "val=\${$i}"
      case "$val" in
        ses_?*) ;;
        *)
          echo "OPENCODE QA: требуется точный ID сессии ses_*." >&2
          exit 64
          ;;
      esac
      session_seen=1
      session_id="$val"
      ;;
    --model?*)
      echo "OPENCODE QA: выбор модели через лончер запрещён (model_selection=user_manual)." >&2
      exit 64
      ;;
    --model | -m)
      i=$((i + 1))
      if [ "$i" -gt "$#" ]; then
        echo "OPENCODE QA: после --model нужна модель." >&2
        exit 64
      fi
      eval "selected_model=\${$i}"
      ;;
    *)
      # Прочие флаги opencode передаются без изменений.
      ;;
  esac
  i=$((i + 1))
done

if [ -n "$selected_model" ]; then
  if [ "$session_id" != "ses_f03859aecffe3IN8NAToiYeV1f" ] ||
     [ "$selected_model" != "ExampleOrg-Corporate/GLM-5.3-Flash" ]; then
    echo "OPENCODE QA: модель разрешена только для закреплённой владельцем пары session/model." >&2
    exit 64
  fi
fi

if [ "$port_seen" -ne 1 ] && [ "$session_seen" -ne 1 ]; then
  echo "OPENCODE QA: нужен хотя бы один режим: --port N и/или --session ses_*." >&2
  exit 64
fi

ROOT="$(CDPATH="" cd -- "$(dirname -- "$0")/.." && pwd)"
ENV_FILE="${OPENCODE_QA_ENV_FILE:-$ROOT/.env}"

if [ ! -f "$ENV_FILE" ]; then
  echo "OPENCODE QA: не найден $ENV_FILE" >&2
  exit 78
fi

CR=$(printf '\r')
while IFS= read -r line || [ -n "$line" ]; do
  # .env с CRLF (Windows): CR не должен попадать в значения.
  line="${line%"$CR"}"
  case "$line" in
    ''|\#*) continue ;;
  esac
  key="${line%%=*}"
  value="${line#*=}"
  case "$key" in
    *[!A-Za-z0-9_]*|[0-9]*) continue ;;
  esac
  value="${value%\"}"
  value="${value#\"}"
  value="${value%\'}"
  value="${value#\'}"
  export "$key=$value"
done < "$ENV_FILE"

export GITLAB_TOKEN="${gitlab_token:-${GITLAB_TOKEN:-}}"
# MCP gitlab читает токен через {file:...} из конфигурации OpenCode,
# поэтому держим локальный ignored-файл в актуальном состоянии.
if [ -n "${GITLAB_TOKEN:-}" ] &&
   { [ "$ENV_FILE" = "$ROOT/.env" ] || [ -n "${OPENCODE_QA_TOKEN_FILE:-}" ]; }; then
  TOKEN_FILE="${OPENCODE_QA_TOKEN_FILE:-$ROOT/.opencode/gitlab-token}"
  TOKEN_TMP="$TOKEN_FILE.tmp.$$"
  if ! (umask 077; printf '%s' "$GITLAB_TOKEN" > "$TOKEN_TMP") ||
     ! mv -f "$TOKEN_TMP" "$TOKEN_FILE"; then
    echo "OPENCODE QA: не удалось обновить локальный token-файл." >&2
    exit 78
  fi
fi
export YANDEX_WIKI_OAUTH_TOKEN="${yandex_wiki_oauth_token:-${YANDEX_WIKI_OAUTH_TOKEN:-}}"
export YANDEX_WIKI_ORG_ID="${yandex_wiki_org_id:-${YANDEX_WIKI_ORG_ID:-}}"
export OPENCODE_SKILL_ROUTER="${OPENCODE_SKILL_ROUTER:-on}"

if [ -z "${GITLAB_TOKEN:-}" ]; then
  echo "OPENCODE QA: токен GitLab не найден (ожидается gitlab_token в $ENV_FILE)." >&2
  echo "OPENCODE QA: в боковом меню это отображается как 'gitlab SSE error: Non-200 status code (401)'." >&2
fi

cd "$ROOT"
case "$(opencode --version)" in
  *v2.* | 2.*) exec node "$ROOT/scripts/launch-opencode-qa-v2.mjs" "$@" ;;
esac
exec opencode "$@"
