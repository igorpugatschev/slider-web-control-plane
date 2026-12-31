"""Загрузка только двух публичных файлов. Кодировщик не вызывает загрузчик."""

import hashlib
import os
from pathlib import Path
import shutil
import ssl
import sys
import tempfile
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".local-knowledge" / "e5-runtime"
sys.path.insert(0, str(RUNTIME))
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL = ROOT / ".local-knowledge" / "multilingual-e5-small" / REVISION
FILES = {
    "onnx/model.onnx": (470268510, "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665"),
    "tokenizer.json": (17082730, "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
}


def verify(path, expected):
    size, digest = expected
    if path.stat().st_size != size:
        raise ValueError(f"Не совпадает размер {path.name}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Не совпадает SHA256 {path.name}")


def install(name):
    import certifi

    path = MODEL / name
    if path.exists():
        verify(path, FILES[name])
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{REVISION}/{name}"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
    try:
        context = ssl.create_default_context(cafile=certifi.where())
        with urllib.request.urlopen(url, timeout=120, context=context) as response, temporary.open("wb") as stream:
            shutil.copyfileobj(response, stream, 1024 * 1024)
        verify(temporary, FILES[name])
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    for filename in FILES:
        install(filename)
        print(f"SHA256 PASS: {filename}", flush=True)
