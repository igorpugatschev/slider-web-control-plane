from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

ALLOWED_ROOTS = (
    Path("/Volumes/SliderCS/slider/slider-web-control-plane"),
    Path("/Volumes/SliderCS/slider/slider-autotests"),
    Path("/Volumes/SliderCS/slider/slider-qa-docs"),
)


class ConfigError(ValueError):
    """Ошибка безопасной конфигурации bridge."""


@dataclass(frozen=True)
class BridgeConfig:
    bot_token: str = field(repr=False)
    allowed_user_id: int
    allowed_chat_id: int
    allowed_roots: tuple[Path, ...]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "BridgeConfig":
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise ConfigError("TELEGRAM_BOT_TOKEN is required")

        raw_user_id = env.get("TELEGRAM_ALLOWED_USER_ID", "").strip()
        if not raw_user_id:
            raise ConfigError("TELEGRAM_ALLOWED_USER_ID is required")
        try:
            user_id = int(raw_user_id)
        except ValueError as exc:
            raise ConfigError("TELEGRAM_ALLOWED_USER_ID must be numeric") from exc
        if user_id <= 0:
            raise ConfigError("TELEGRAM_ALLOWED_USER_ID must be positive")

        raw_chat_id = env.get("TELEGRAM_ALLOWED_CHAT_ID", raw_user_id).strip()
        try:
            chat_id = int(raw_chat_id)
        except ValueError as exc:
            raise ConfigError("TELEGRAM_ALLOWED_CHAT_ID must be numeric") from exc

        return cls(
            bot_token=token,
            allowed_user_id=user_id,
            allowed_chat_id=chat_id,
            allowed_roots=ALLOWED_ROOTS,
        )

    def is_path_allowed(self, path: Path) -> bool:
        resolved = path.resolve(strict=False)
        return any(
            resolved.is_relative_to(root.resolve(strict=False))
            for root in self.allowed_roots
        )
