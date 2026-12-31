import base64
import os
import subprocess

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class KeychainError(RuntimeError):
    """Не удалось получить локальный ключ шифрования."""


class KeychainKeyProvider:
    SERVICE = "com.formacepht.telegram-codex-bridge"
    ACCOUNT = "payload-key"

    def get_or_create(self) -> bytes:
        find = subprocess.run(
            [
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                self.SERVICE,
                "-a",
                self.ACCOUNT,
                "-w",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if find.returncode == 0:
            return self._decode(find.stdout.strip())

        key = os.urandom(32)
        encoded = base64.b64encode(key).decode("ascii")
        add = subprocess.run(
            [
                "/usr/bin/security",
                "add-generic-password",
                "-U",
                "-s",
                self.SERVICE,
                "-a",
                self.ACCOUNT,
                "-w",
                encoded,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if add.returncode != 0:
            raise KeychainError("Не удалось сохранить payload key в Keychain")
        return key

    @staticmethod
    def _decode(value: str) -> bytes:
        try:
            key = base64.b64decode(value, validate=True)
        except ValueError as exc:
            raise KeychainError("Некорректный payload key в Keychain") from exc
        if len(key) != 32:
            raise KeychainError("Payload key должен содержать 32 bytes")
        return key


class PayloadCipher:
    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("AES-256-GCM key must contain 32 bytes")
        self._aes = AESGCM(key)

    def encrypt(self, plaintext: bytes, *, aad: bytes) -> bytes:
        nonce = os.urandom(12)
        return b"\x01" + nonce + self._aes.encrypt(nonce, plaintext, aad)

    def decrypt(self, blob: bytes, *, aad: bytes) -> bytes:
        if len(blob) < 14 or blob[0] != 1:
            raise ValueError("Unsupported encrypted payload")
        nonce = blob[1:13]
        return self._aes.decrypt(nonce, blob[13:], aad)
