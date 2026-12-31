#!/usr/bin/env bash
# Регулярный запуск сессии владельца: ./scripts/open-opencode-controller-session.sh
# Открывает прежнюю сессию с GLM-5.3-Flash на 127.0.0.1:4096.
# Поручения агенту не отправляет; сборки и тесты автоматически не запускает.
set -euo pipefail

if (( $# != 0 )); then
  echo "Использование: $0 (без аргументов; сессия и модель закреплены владельцем)." >&2
  exit 64
fi

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$ROOT/scripts/launch-opencode-qa.sh" \
  --hostname 127.0.0.1 --port 4096 \
  --session ses_f03859aecffe3IN8NAToiYeV1f \
  --model ExampleOrg-Corporate/GLM-5.3-Flash
