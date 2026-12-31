"""Общий адрес и эксклюзивный процесс сервиса для всех рабочих деревьев."""

import json
import os
from contextlib import contextmanager
from pathlib import Path


def default_home():
    return Path(os.environ.get("SLIDER_CONTEXT_HOME", Path.home() / ".local/state/slider-context")).expanduser()


@contextmanager
def service_lock(home):
    with file_lock(home, "service.lock", blocking=False):
        yield


@contextmanager
def maintenance_lock(home):
    """Короткая блокировка публикации файлов и очереди против offline GC."""
    with file_lock(home, "blob-maintenance.lock", blocking=True):
        yield


@contextmanager
def file_lock(home, name, *, blocking):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(home / name, "a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        # Закрытие дескриптора освобождает блокировку даже при аварийном завершении.
        yield


class ServiceStale(OSError):
    """Адрес сервиса опубликован, но процесс с указанным pid уже не существует."""


def discover_port(home):
    receipt = json.loads((home / "service.json").read_text())
    return receipt["port"]


def service_stale_detail(home):
    """Подсказка для диагностики: живой ли процесс из service.json."""
    try:
        receipt = json.loads((home / "service.json").read_text())
    except (OSError, ValueError):
        return None
    pid = receipt.get("pid")
    if type(pid) is not int or pid <= 0:
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return (f"Сервис slider-context с pid={pid} не запущен; "
                "перезапустите сервис из раздела 'Запуск и расположение'")
    except PermissionError:
        return None
    return None
