"""Сохранить подготовленные медиа без транспортных URL и ложного visual verdict."""

import hashlib
from pathlib import Path

from slider_context_blobs import put_blob


def capture_media(capture, manifest):
    base = Path(manifest["output_dir"]).resolve()
    hashes, files, gaps = set(), [], []

    def pin(relative):
        path = (base / relative).resolve()
        if base not in path.parents:
            raise ValueError("MEDIA_PATH_OUTSIDE_ROOT")
        receipt = put_blob(capture.client.home, path)
        hashes.add(receipt["sha256"])
        return receipt

    for original in manifest["files"]:
        entry = {key: original[key] for key in
                 ("object_id", "name", "source", "chat_id", "media_kind", "status") if key in original}
        entry["semantic_review"] = "NOT_REVIEWED"
        if original.get("status") != "downloaded":
            gaps.append("ATTACHMENT_NOT_DOWNLOADED")
        else:
            receipt = pin(original["local_path"])
            if original.get("sha256") != receipt["sha256"]:
                raise ValueError("MEDIA_HASH_MISMATCH")
            entry.update(sha256=receipt["sha256"], size_bytes=receipt["size"])
            processing = original.get("processing") or {}
            entry["processing"] = {"parent_sha256": receipt["sha256"],
                                   "producer_sha256": processing.get("producer_sha256")}
            for kind, keys in (
                ("frames", ("engine", "version", "requested_interval_sec", "effective_interval_sec",
                            "filter", "max_frames", "jpeg_quality", "source_timestamps")),
                ("transcription", ("engine", "version", "model", "requested_language", "max_audio_min",
                                   "device", "compute_type")),
            ):
                if kind in processing:
                    entry["processing"][kind] = {key: processing[kind][key]
                                                 for key in keys if key in processing[kind]}
            entry["frames"] = [pin(str(Path("frames") / name))["sha256"]
                               for name in original.get("frames", [])]
            if original.get("media_kind") == "video":
                entry["frame_coverage"] = "SAMPLED" if entry["frames"] else "NOT_PREPARED"
            transcript = original.get("transcript") or {}
            entry["transcript"] = {key: transcript[key] for key in
                                   ("status", "language", "duration_sec") if key in transcript}
            if transcript.get("status") == "transcribed":
                receipt = pin(transcript["text_path"])
                path = (capture.client.home / receipt["path"])
                text = path.read_text(encoding="utf-8")
                if hashlib.sha256(path.read_bytes()).hexdigest() != receipt["sha256"]:
                    raise ValueError("MEDIA_HASH_MISMATCH")
                entry["transcript"].update(text=text, sha256=receipt["sha256"])
            if entry["frames"] or transcript.get("status") == "transcribed":
                if not processing.get("producer_sha256") or any(
                    not processing.get(kind, {}).get("version") for kind, needed in
                    (("frames", bool(entry["frames"])),
                     ("transcription", transcript.get("status") == "transcribed")) if needed
                ):
                    gaps.append("MEDIA_PROCESSOR_PROVENANCE_MISSING")
            if original.get("media_kind") == "audio" and transcript.get("status") != "transcribed":
                gaps.append("AUDIO_NOT_TRANSCRIBED")
            if original.get("media_kind") == "video":
                probe = original.get("probe") or {}
                if probe.get("status") != "ok" or not entry["frames"]:
                    gaps.append("VIDEO_NOT_PREPARED")
                if probe.get("has_audio") and transcript.get("status") != "transcribed":
                    gaps.append("AUDIO_NOT_TRANSCRIBED")
        files.append(entry)
    content = {"task_id": manifest["task_id"], "files": files,
               "gaps": sorted(set(gaps)), "coverage": {"semantic_review": "NOT_REVIEWED"}}
    provenance = {"provider": "bitrix-media", "channel": "bitrix-rest",
                  "source_id": capture.source_id, "attempt_id": capture.attempt_id}
    if gaps:
        observation = capture.write("append", {"item_id": "source-observation:" + capture.attempt_id,
            "content": content, "provenance": provenance, "scopes": capture.scopes,
            "blob_hashes": sorted(hashes)})
        return {"context_receipt": capture.failed("BITRIX_MEDIA_PARTIAL"),
                "observation_receipt": observation}, 2
    return {"context_receipt": capture.success(content, provenance, sorted(hashes))}, 0
