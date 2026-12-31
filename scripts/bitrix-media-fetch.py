#!/usr/bin/env python3
"""Медиа-контекст Bitrix-карточки: скачивание вложений, кадры видео, транскрипция звука.

Клиентонезависимый read-only канал: работает одинаково из Codex, OpenCode и любого
другого агента на любом ПК. Использует тот же авторизованный HTTP-транспорт, что и
`bitrix-task-read.py` (Chrome не запускается). Результаты складываются в ignored
каталог `.reports/bitrix-media/<task-id>/`:

- скачанные вложения (чат + файлы задачи) + `manifest.json`;
- `frames/` — кадры видео через ffmpeg (изображения читает модель напрямую);
- `transcripts/` — локальные транскрипты аудио/видео через faster-whisper (без внешних API).

Вложения карточки (`fileIds`, bb-code `[disk file id=NNN]`) скачиваются read-only
через `/bitrix/tools/disk/uf.php?attachedId=<id>&action=download&ncc=1`: `disk`-модуль
закрыт для сессии, поэтому имя файла и MIME-тип берутся из `Content-Disposition` и
`Content-Type` ответа.

Аутентификация: используется существующий secure storage state из
`bitrix-auth-bootstrap.py`. При протухшей сессии запустите
`bitrix-task-read.py <URL|ID>` для восстановления.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse

from slider_context_capture import SourceCapture
from slider_context_media import capture_media

from playwright.sync_api import Error as PlaywrightError

from bitrix_readonly_intake import DEFAULT_STATE_PATH, parse_task_url, resolve_task_id
from bitrix_rest_read import (
    PORTAL,
    BitrixRestError,
    BitrixRestSession,
    _messages,
    open_rest_session,
)

DEFAULT_MAX_FILE_MB = 200
DEFAULT_FRAME_INTERVAL_SEC = 10
DEFAULT_MAX_FRAMES = 15
DEFAULT_MAX_AUDIO_MIN = 30
DEFAULT_TRANSCRIBE_MODEL = "small"

# Ссылки на связанные чаты в описании задачи и сообщениях: /online/?IM_DIALOG=chat39072
LINKED_CHAT_PATTERN = re.compile(r"(?:IM_DIALOG|IM_TASK|IM_HISTORY)=chat(\d+)")

# Вложения карточки в описании: [disk file id=23474 width=600 height=338]
DISK_FILE_MARKER_PATTERN = re.compile(r"\[disk file id=(\d+)")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".m4v", ".3gp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".wma"}

# Запасное определение расширения, когда Content-Disposition не дал имени файла.
CONTENT_TYPE_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/heic": ".heic",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/ogg": ".ogg",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "text/markdown": ".md",
    "text/plain": ".txt",
}

_CONTENT_DISPOSITION_PARAM = re.compile(
    r"""(?P<key>filename\*?)\s*=\s*(?:"(?P<quoted>[^"]*)"|(?P<bare>[^;]+))""",
    re.IGNORECASE,
)

_MODEL_CACHE: dict[str, Any] = {}


def media_kind(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in IMAGE_EXTS:
        return "image"
    if suffix in VIDEO_EXTS:
        return "video"
    if suffix in AUDIO_EXTS:
        return "audio"
    return "doc"


def extract_linked_chat_ids(*texts: str | None) -> list[int]:
    """Chat-IDs из ссылок IM_DIALOG/IM_TASK/IM_HISTORY=chatNNNN, отсортированы, без дублей."""
    ids: set[int] = set()
    for text in texts:
        ids.update(int(match) for match in LINKED_CHAT_PATTERN.findall(str(text or "")))
    return sorted(ids)


def extract_disk_file_ids(*texts: str | None) -> list[str]:
    """ID вложений карточки из bb-code маркеров `[disk file id=NNN ...]`, без дублей."""
    ids: list[str] = []
    for text in texts:
        for match in DISK_FILE_MARKER_PATTERN.findall(str(text or "")):
            if match not in ids:
                ids.append(match)
    return ids


def chat_file_candidates(chat_files: list[dict[str, Any]], *, source: str, chat_id: int) -> list[dict[str, Any]]:
    """Кандидаты на скачивание из файлов одного чата."""
    candidates: list[dict[str, Any]] = []
    for item in chat_files:
        if item.get("id") and item.get("name"):
            candidates.append(
                {
                    "source": source,
                    "object_id": str(item["id"]),
                    "name": str(item["name"]),
                    "href": item.get("urlDownload") or item.get("urlShow"),
                    "chat_id": chat_id,
                }
            )
    return candidates


def safe_stem(name: str) -> str:
    """Безопасное имя файла: без путей и управляющих символов, с ограничением длины."""
    stem = Path(name).name
    stem = re.sub(r"[^\w.\- ]+", "_", stem, flags=re.UNICODE).strip(". ")
    if not stem.strip("_"):
        return "attachment"
    return stem[:100]


def uf_download_url(object_id: str) -> str:
    """Read-only ссылка скачивания attached object вложения карточки (uf.php).

    `disk`-модуль на портале закрыт для сессии: `disk.file.get` отдаёт пустой
    `data` без `DOWNLOAD_URL` (`403 denied` без CSRF), `disk.attachedObject.get` —
    code 22002. Имя и содержимое вложения карточки поэтому берутся из uf-обработчика:
    он отвечает байтами файла и `Content-Disposition`, как это делает интерфейс.
    """
    return f"{PORTAL}/bitrix/tools/disk/uf.php?attachedId={quote(str(object_id))}&action=download&ncc=1"


def _decode_rfc5987(value: str) -> str:
    """Percent-encoded значение `filename*=charset''value`."""
    charset, separator, encoded = value.partition("''")
    if not separator:
        return unquote(value)
    try:
        return unquote(encoded, encoding=charset or "utf-8", errors="replace")
    except LookupError:
        return unquote(encoded)


def parse_content_disposition(value: str | None) -> str | None:
    """Имя файла из `Content-Disposition`; предпочтение отдаётся `filename*` (UTF-8)."""
    if not value:
        return None
    plain: str | None = None
    encoded: str | None = None
    for match in _CONTENT_DISPOSITION_PARAM.finditer(str(value)):
        raw = (match.group("quoted") or match.group("bare") or "").strip()
        if not raw:
            continue
        if match.group("key").lower() == "filename*":
            encoded = _decode_rfc5987(raw)
        else:
            plain = unquote(raw)
    return encoded or plain


def content_type_suffix(content_type: str | None) -> str:
    """Расширение по MIME-типу, когда имя файла неизвестно."""
    mime = str(content_type or "").split(";")[0].strip().lower()
    return CONTENT_TYPE_SUFFIXES.get(mime, "")


def _json_error_reason(body: bytes) -> str | None:
    """Причина отказа из JSON-ответа Bitrix24; None, если это не error-ответ."""
    try:
        payload = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        return "unparsable_json"
    if not isinstance(payload, dict) or payload.get("status") != "error":
        return None
    messages = [
        str((item or {}).get("message") or "").strip() for item in payload.get("errors") or []
    ]
    reason = "; ".join(message for message in messages if message)
    return reason[:200] or "bitrix_error"


def download_attachment(
    session: BitrixRestSession, *, href: str, dest: Path, max_file_mb: int
) -> dict[str, Any]:
    """Скачивает вложение авторизованной сессией; возвращает typed-статус без исключений."""
    parsed = urlparse(href)
    if parsed.scheme not in {"http", "https"} or parsed.netloc != urlparse(PORTAL).netloc:
        return {"status": "blocked_foreign_host"}
    try:
        response = session.request.get(href, headers={"Referer": session.referer}, timeout=180_000)
    except PlaywrightError:
        return {"status": "failed_network"}
    content_type = str(response.headers.get("content-type") or "")
    if response.status in {401, 403}:
        return {"status": "access_denied", "http_status": response.status, "content_type": content_type}
    if response.status != 200:
        return {"status": "failed_http", "http_status": response.status}
    body = response.body()
    if "json" in content_type.lower():
        # Bitrix отвечает 200 и JSON-ошибкой, когда у сессии нет доступа к файлу.
        reason = _json_error_reason(body)
        if reason is not None:
            return {"status": "access_denied", "reason": reason, "content_type": content_type}
        if dest.suffix.lower() != ".json":
            return {"status": "failed_unexpected_json"}
    if "text/html" in content_type.lower():
        return {"status": "blocked_html_response"}
    if len(body) > max_file_mb * 1024 * 1024:
        return {"status": "skipped_oversize", "size_bytes": len(body)}
    if not body:
        return {"status": "failed_empty"}
    dest.write_bytes(body)
    return {
        "status": "downloaded",
        "size_bytes": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
        "content_type": content_type.split(";")[0].strip().lower(),
        "filename": parse_content_disposition(response.headers.get("content-disposition")),
    }


def resolve_task_files(session: BitrixRestSession, file_ids: list[str]) -> list[dict[str, Any]]:
    """Резолвит fileIds задачи через disk.file.get, иначе — вложение карточки через uf.php.

    `disk`-модуль на портале может быть закрыт для сессии: тогда имя и ссылка
    приходят только из uf-обработчика, а имя файла уточняется по
    `Content-Disposition` уже при скачивании.
    """
    entries: list[dict[str, Any]] = []
    for file_id in file_ids:
        try:
            data = session.json_action("disk.file.get", {"id": file_id})
        except BitrixRestError as error:
            entries.append(
                {
                    "object_id": file_id,
                    "name": None,
                    "href": uf_download_url(file_id),
                    "resolve_status": "uf_fallback",
                    "resolve_note": str(error)[:200],
                }
            )
            continue
        name = data.get("NAME")
        href = str(data.get("DOWNLOAD_URL") or data.get("URL_DOWNLOAD") or "")
        if href.startswith("/"):
            href = urljoin(PORTAL + "/", href)
        if not href:
            entries.append(
                {
                    "object_id": file_id,
                    "name": name,
                    "href": uf_download_url(file_id),
                    "resolve_status": "uf_fallback",
                    "resolve_note": "no_download_url",
                }
            )
            continue
        entries.append({"object_id": file_id, "name": str(name) if name else None, "href": href, "resolve_status": "ok"})
    return entries


def _find_tool(name: str) -> str | None:
    """Ищет бинарь в PATH и в установке winget (Gyan.FFmpeg), без зависимости от свежего PATH."""
    found = shutil.which(name)
    if found:
        return found
    packages = Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Packages"
    matches = sorted(packages.glob(f"Gyan.FFmpeg*/**/bin/{name}.exe"))
    if matches:
        return str(matches[-1])
    return None


def probe_media(path: Path) -> dict[str, Any] | None:
    """Метаданные медиафайла через ffprobe; None если ffprobe недоступен."""
    ffprobe = _find_tool("ffprobe")
    if ffprobe is None:
        return None
    try:
        result = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "probe_failed"}
    if result.returncode != 0:
        return {"status": "probe_failed"}
    data = json.loads(result.stdout.decode("utf-8", "replace"))
    streams = data.get("streams") or []
    duration = float((data.get("format") or {}).get("duration") or 0.0)
    return {
        "status": "ok",
        "duration_sec": round(duration, 2),
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "has_video": any(s.get("codec_type") == "video" for s in streams),
    }


def frame_step(duration_sec: float | None, interval_sec: int, max_frames: int) -> int:
    """Шаг кадров: не реже interval_sec, но чтобы уложиться в max_frames на всей длительности."""
    step = interval_sec
    if duration_sec and duration_sec / max_frames > step:
        step = max(1, int(duration_sec // max_frames))
    return step


def extract_frames(
    path: Path,
    out_dir: Path,
    *,
    stem: str,
    interval_sec: int,
    max_frames: int,
    duration_sec: float | None,
) -> list[str]:
    """Равномерные кадры видео через ffmpeg; возвращает имена созданных файлов."""
    ffmpeg = _find_tool("ffmpeg")
    if ffmpeg is None:
        return []
    out_dir.mkdir(parents=True, exist_ok=True)
    step = frame_step(duration_sec, interval_sec, max_frames)
    pattern = out_dir / f"{stem}__frame%02d.jpg"
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-i", str(path),
                "-vf", f"fps=1/{step}",
                "-frames:v", str(max_frames),
                "-q:v", "3",
                str(pattern),
            ],
            capture_output=True,
            timeout=900,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return sorted(p.name for p in out_dir.glob(f"{stem}__frame*.jpg"))


def transcribe_file(
    path: Path, *, model_size: str = DEFAULT_TRANSCRIBE_MODEL, language: str | None = None,
    max_audio_min: int = DEFAULT_MAX_AUDIO_MIN,
) -> dict[str, Any]:
    """Локальная транскрипция faster-whisper; внешние API не используются."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        return {"status": "transcriber_unavailable"}
    model = _MODEL_CACHE.get(model_size)
    if model is None:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        _MODEL_CACHE[model_size] = model
    segments, info = model.transcribe(str(path), language=language)
    duration = float(getattr(info, "duration", 0.0) or 0.0)
    if duration > max_audio_min * 60:
        return {"status": "skipped_audio_too_long", "duration_sec": round(duration, 1)}
    lines = [
        f"[{segment.start:07.1f}-{segment.end:07.1f}] {segment.text.strip()}"
        for segment in segments
    ]
    return {
        "status": "transcribed",
        "language": getattr(info, "language", None),
        "duration_sec": round(duration, 1),
        "text": "\n".join(lines),
    }


def _transcribe_to_file(
    local: Path, *, base: Path, model_size: str, language: str | None, max_audio_min: int
) -> dict[str, Any]:
    result = transcribe_file(local, model_size=model_size, language=language, max_audio_min=max_audio_min)
    if result.get("status") == "transcribed":
        out_dir = base / "transcripts"
        out_dir.mkdir(exist_ok=True)
        out = out_dir / f"{local.stem}.txt"
        out.write_text(result.pop("text") + "\n", encoding="utf-8")
        result["text_path"] = str(out.relative_to(base))
    return result


def prepare_media(
    manifest: dict[str, Any],
    *,
    frame_interval_sec: int = DEFAULT_FRAME_INTERVAL_SEC,
    max_frames: int = DEFAULT_MAX_FRAMES,
    extract_video_frames: bool = True,
    transcribe: bool = True,
    transcribe_model: str = DEFAULT_TRANSCRIBE_MODEL,
    language: str | None = None,
    max_audio_min: int = DEFAULT_MAX_AUDIO_MIN,
) -> dict[str, Any]:
    """Обогащает manifest: probe/кадры для видео, транскрипты для аудио и видео со звуком."""
    base = Path(manifest["output_dir"])
    producer_sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    for entry in manifest["files"]:
        if entry.get("status") != "downloaded":
            continue
        local = base / str(entry["local_path"])
        entry["processing"] = {"producer_sha256": producer_sha}
        if entry["media_kind"] == "video":
            probe = probe_media(local)
            entry["probe"] = probe
            probe_ok = bool(probe and probe.get("status") == "ok")
            if probe_ok and extract_video_frames:
                step = frame_step(probe.get("duration_sec"), frame_interval_sec, max_frames)
                entry["processing"]["frames"] = {
                    "engine": "ffmpeg", "version": ffmpeg_version(),
                    "requested_interval_sec": frame_interval_sec, "effective_interval_sec": step,
                    "filter": f"fps=1/{step}", "max_frames": max_frames, "jpeg_quality": 3,
                    # Это параметры выборки, а не PTS выбранных исходных кадров.
                    "source_timestamps": "NOT_CAPTURED"}
                entry["frames"] = extract_frames(
                    local,
                    base / "frames",
                    stem=Path(str(entry["local_path"])).stem,
                    interval_sec=frame_interval_sec,
                    max_frames=max_frames,
                    duration_sec=probe.get("duration_sec"),
                )
            if transcribe and probe_ok and probe.get("has_audio"):
                entry["processing"]["transcription"] = transcription_parameters(
                    transcribe_model, language, max_audio_min)
                entry["transcript"] = _transcribe_to_file(
                    local,
                    base=base,
                    model_size=transcribe_model,
                    language=language,
                    max_audio_min=max_audio_min,
                )
        elif entry["media_kind"] == "audio" and transcribe:
            entry["processing"]["transcription"] = transcription_parameters(
                transcribe_model, language, max_audio_min)
            entry["transcript"] = _transcribe_to_file(
                local,
                base=base,
                model_size=transcribe_model,
                language=language,
                max_audio_min=max_audio_min,
            )
    return manifest


def ffmpeg_version():
    executable = _find_tool("ffmpeg")
    if executable is None:
        return None
    try:
        result = subprocess.run([executable, "-version"], capture_output=True, text=True, timeout=10)
        parts = result.stdout.splitlines()[0].split() if result.returncode == 0 else []
        return parts[2] if len(parts) >= 3 and parts[:2] == ["ffmpeg", "version"] else None
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return None


def transcription_parameters(model, language, max_audio_min):
    try:
        engine_version = version("faster-whisper")
    except PackageNotFoundError:
        engine_version = None
    return {"engine": "faster-whisper", "version": engine_version, "model": model,
            "requested_language": language, "max_audio_min": max_audio_min,
            "device": "cpu", "compute_type": "int8"}


def write_manifest(manifest: dict[str, Any]) -> None:
    output = Path(manifest["output_dir"]) / "manifest.json"
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        os.chmod(output, 0o600)


def fetch_task_media(
    task_id: int,
    *,
    state_path: Path = DEFAULT_STATE_PATH,
    output_dir: Path,
    max_file_mb: int = DEFAULT_MAX_FILE_MB,
) -> dict[str, Any]:
    """Скачивает вложения чата и файлы задачи; возвращает manifest без медиа-обработки."""
    target = resolve_task_id(task_id)
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates: list[dict[str, Any]] = []
    with open_rest_session(task_id, state_path=state_path) as session:
        task = session.json_action("tasks.v2.Task.get", {"task": {"id": task_id}})
        if int(task.get("id") or 0) != task_id:
            raise BitrixRestError("BITRIX REST AUTH BLOCKED: task identity")
        own_chat_id = int(task.get("chatId") or 0)
        messages, chat_files = _messages(session, own_chat_id)
        candidates.extend(chat_file_candidates(chat_files, source="CHAT_FILE", chat_id=own_chat_id))
        for entry in resolve_task_files(session, [str(v) for v in task.get("fileIds") or []]):
            candidates.append({"source": "TASK_FILE", **entry})
        known_task_files = {str(item["object_id"]) for item in candidates if item["source"] == "TASK_FILE"}
        marker_files = [
            marker_id
            for marker_id in extract_disk_file_ids(str(task.get("description") or ""))
            if marker_id not in known_task_files
        ]
        for entry in resolve_task_files(session, marker_files):
            candidates.append({"source": "TASK_FILE", **entry})
        linked_ids = extract_linked_chat_ids(
            str(task.get("description") or ""), *(str(item.get("text") or "") for item in messages)
        )
        for linked_id in linked_ids:
            if linked_id == own_chat_id:
                continue
            try:
                _, linked_files = _messages(session, linked_id)
            except BitrixRestError:
                candidates.append(
                    {
                        "source": "LINKED_CHAT",
                        "object_id": f"chat{linked_id}",
                        "name": None,
                        "href": None,
                        "chat_id": linked_id,
                        "note": "chat_unavailable",
                    }
                )
                continue
            candidates.extend(
                chat_file_candidates(linked_files, source="LINKED_CHAT", chat_id=linked_id)
            )
        files: list[dict[str, Any]] = []
        used_names: set[str] = set()

        def unique_filename(stem: str, suffix: str, object_id: str) -> str:
            filename = stem + suffix
            if filename.lower() in used_names:
                filename = f"{stem}__{object_id}{suffix}"
            used_names.add(filename.lower())
            return filename

        for candidate in candidates:
            name = candidate.get("name")
            object_id = str(candidate["object_id"])
            entry: dict[str, Any] = {
                "name": name,
                "source": candidate["source"],
                "object_id": object_id,
                "media_kind": media_kind(str(name or "")),
            }
            if candidate.get("chat_id") is not None:
                entry["chat_id"] = candidate["chat_id"]
            for key in ("note", "resolve_status", "resolve_note"):
                if candidate.get(key) is not None:
                    entry[key] = candidate[key]
            href = candidate.get("href")
            if not href:
                entry.update({"status": "skipped_no_download_url", "local_path": None})
                files.append(entry)
                continue
            filename = (
                unique_filename(safe_stem(Path(str(name)).stem), Path(str(name)).suffix, object_id)
                if name
                else f"attachment_{object_id}"
            )
            dest = output_dir / filename
            entry["href"] = str(href)
            try:
                result = download_attachment(
                    session, href=str(href), dest=dest, max_file_mb=max_file_mb
                )
            except OSError as error:
                result = {"status": "failed_write", "error": type(error).__name__}
            downloaded_name = result.pop("filename", None)
            if result.get("status") == "downloaded":
                if not name:
                    # Имя вложения карточки приходит только в Content-Disposition.
                    discovered = str(downloaded_name or "")
                    suffix = Path(discovered).suffix or content_type_suffix(result.get("content_type"))
                    stem = safe_stem(Path(discovered).stem) if discovered else filename
                    filename = unique_filename(stem, suffix, object_id)
                    dest = dest.replace(output_dir / filename)
                entry["name"] = name or filename
                entry["media_kind"] = media_kind(str(entry["name"]))
                entry["local_path"] = filename
            else:
                entry["local_path"] = None
                if name:
                    used_names.discard(filename.lower())
                dest.unlink(missing_ok=True)
            entry.update(result)
            files.append(entry)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "task_id": task_id,
        "url": target.canonical_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "output_dir": str(output_dir),
        "files": files,
    }
    write_manifest(manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Скачивание и подготовка медиа-вложений Bitrix-карточки"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--task-url")
    group.add_argument("--task-id", type=int)
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--max-file-mb", type=int, default=DEFAULT_MAX_FILE_MB)
    parser.add_argument("--frame-interval-sec", type=int, default=DEFAULT_FRAME_INTERVAL_SEC)
    parser.add_argument("--max-frames", type=int, default=DEFAULT_MAX_FRAMES)
    parser.add_argument("--no-frames", action="store_true", help="не извлекать кадры видео")
    parser.add_argument("--skip-transcribe", action="store_true", help="не транскрибировать звук")
    parser.add_argument("--transcribe-model", default=DEFAULT_TRANSCRIBE_MODEL)
    parser.add_argument(
        "--language",
        default="ru",
        help="язык транскрипции (по умолчанию ru; auto — автоопределение)",
    )
    parser.add_argument("--max-audio-min", type=int, default=DEFAULT_MAX_AUDIO_MIN)
    parser.add_argument("--fetch-only", action="store_true", help="только скачать, без кадров и транскрипции")
    parser.add_argument("--context-home", type=Path)
    parser.add_argument("--scope", action="append")
    parser.add_argument("--session-id")
    args = parser.parse_args()
    if any((args.context_home, args.scope, args.session_id)) and not all((args.context_home, args.scope, args.session_id)):
        parser.error("Для сохранения контекста нужны --context-home, --scope и --session-id")

    task_id = args.task_id if args.task_id is not None else parse_task_url(args.task_url).task_id
    reports = (Path.cwd() / ".reports").resolve()
    output_dir = (
        args.output_dir.resolve() if args.output_dir else reports / "bitrix-media" / str(task_id)
    )
    if reports not in output_dir.parents:
        raise BitrixRestError("BITRIX OUTPUT BLOCKED: разрешён только .reports")

    capture = SourceCapture(args.context_home,
        f"bitrix:{urlparse(PORTAL).netloc}:task:{task_id}:media", args.scope, args.session_id) if args.context_home else None
    try:
        manifest = fetch_task_media(
            task_id, state_path=args.state_path, output_dir=output_dir, max_file_mb=args.max_file_mb
        )
    except (BitrixRestError, OSError):
        if capture:
            capture.failed("BITRIX_MEDIA_READ_FAILED")
        raise
    if not args.fetch_only:
        prepare_media(
            manifest,
            frame_interval_sec=args.frame_interval_sec,
            max_frames=args.max_frames,
            extract_video_frames=not args.no_frames,
            transcribe=not args.skip_transcribe,
            transcribe_model=args.transcribe_model,
            language=None if args.language == "auto" else args.language,
            max_audio_min=args.max_audio_min,
        )
        write_manifest(manifest)

    result_code = 0
    if capture:
        try:
            receipt, result_code = capture_media(capture, manifest)
        except (OSError, ValueError):
            capture.failed("BITRIX_MEDIA_ARTIFACT_INVALID")
            raise
        print(json.dumps(receipt, ensure_ascii=False))
    files = manifest["files"]
    downloaded = [f for f in files if f.get("status") == "downloaded"]
    transcripts = [f for f in files if (f.get("transcript") or {}).get("status") == "transcribed"]
    frames_total = sum(len(f.get("frames") or []) for f in files)
    print(
        "BITRIX MEDIA READY: "
        f"task={task_id}, "
        f"attachments={len(files)}, "
        f"downloaded={len(downloaded)}, "
        f"images={sum(1 for f in downloaded if f['media_kind'] == 'image')}, "
        f"videos={sum(1 for f in downloaded if f['media_kind'] == 'video')}, "
        f"audio={sum(1 for f in downloaded if f['media_kind'] == 'audio')}, "
        f"frames={frames_total}, "
        f"transcripts={len(transcripts)}"
    )
    print(f"MANIFEST: {Path(manifest['output_dir']) / 'manifest.json'}")
    return result_code


if __name__ == "__main__":
    raise SystemExit(main())
