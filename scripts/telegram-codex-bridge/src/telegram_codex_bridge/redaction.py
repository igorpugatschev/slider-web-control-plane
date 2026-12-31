from collections.abc import Iterable
import re


class Redactor:
    def __init__(self, values: Iterable[str]) -> None:
        self._values = tuple(
            sorted({value for value in values if value}, key=len, reverse=True)
        )
        self._bearer = re.compile(
            r"(?i)(Authorization:\s*Bearer\s+)([^\s]+)"
        )

    def redact(self, text: str) -> str:
        redacted = self._bearer.sub(r"\1[REDACTED]", text)
        for value in self._values:
            redacted = redacted.replace(value, "[REDACTED]")
        return redacted
