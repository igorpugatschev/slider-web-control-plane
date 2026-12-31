from pathlib import Path

import pytest

from telegram_codex_bridge.config import BridgeConfig, ConfigError
from telegram_codex_bridge.redaction import Redactor


def test_config_rejects_missing_allowed_user_id() -> None:
    with pytest.raises(ConfigError, match="TELEGRAM_ALLOWED_USER_ID"):
        BridgeConfig.from_env({"TELEGRAM_BOT_TOKEN": "test-token"})


def test_symlink_cannot_escape_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (allowed / "escape").symlink_to(outside, target_is_directory=True)
    config = BridgeConfig(
        bot_token="test-token",
        allowed_user_id=7,
        allowed_chat_id=7,
        allowed_roots=(allowed,),
    )

    assert config.is_path_allowed(allowed / "inside.txt")
    assert not config.is_path_allowed(allowed / "escape" / "secret.txt")


def test_redactor_masks_configured_secrets_and_bearer_tokens() -> None:
    redactor = Redactor(["bot-secret", "key-secret"])

    assert redactor.redact(
        "bot-secret Authorization: Bearer key-secret"
    ) == "[REDACTED] Authorization: Bearer [REDACTED]"
