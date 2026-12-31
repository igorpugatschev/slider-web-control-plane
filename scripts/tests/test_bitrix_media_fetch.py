import contextlib
import hashlib
import importlib.util
import sys
from pathlib import Path


SCRIPTS = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPTS))
MODULE = SCRIPTS / "bitrix-media-fetch.py"
SPEC = importlib.util.spec_from_file_location("bitrix_media_fetch", MODULE)
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(module)

PORTAL_HOST = "tracker.example.internal"


class FakeResponse:
    def __init__(self, status=200, headers=None, body=b""):
        self.status = status
        self.headers = headers or {}
        self._body = body

    def body(self):
        return self._body


class FakeRequest:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class FakeSession:
    def __init__(self, response):
        self.request = FakeRequest(response)
        self.referer = f"https://{PORTAL_HOST}/"


def test_media_kind_classification():
    assert module.media_kind("screen shot.PNG") == "image"
    assert module.media_kind("demo.MP4") == "video"
    assert module.media_kind("voice.Mp3") == "audio"
    assert module.media_kind("requirements.pdf") == "doc"
    assert module.media_kind("archive.zip") == "doc"


def test_safe_stem_strips_paths_and_special_chars():
    for raw in ("..\\..\\evil<script>.mp4", "../../report final?.docx"):
        stem = module.safe_stem(raw)
        assert stem
        for banned in ("/", "\\", "<", ">", "?", "|"):
            assert banned not in stem
    assert module.safe_stem("???") == "attachment"
    assert module.safe_stem("video.mp4") == "video.mp4"


def test_fetch_filename_keeps_single_extension():
    raw = Path("Скринкаст 2026-10-06 в14.05.56-min.mp4")
    suffix = raw.suffix
    stem = module.safe_stem(raw.stem)
    filename = stem + suffix
    assert filename.endswith(".mp4")
    assert not filename.endswith(".mp4.mp4")


def test_download_attachment_rejects_foreign_host(tmp_path):
    session = FakeSession(FakeResponse())
    result = module.download_attachment(
        session, href="https://evil.example.com/file.png",
        dest=tmp_path / "file.png", max_file_mb=10,
    )
    assert result["status"] == "blocked_foreign_host"
    assert session.request.calls == []
    assert not list(tmp_path.iterdir())


def test_download_attachment_skips_oversize_without_write(tmp_path):
    big = b"x" * (2 * 1024 * 1024)
    session = FakeSession(FakeResponse(body=big))
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/big.bin",
        dest=tmp_path / "big.bin", max_file_mb=1,
    )
    assert result["status"] == "skipped_oversize"
    assert result["size_bytes"] == len(big)
    assert not list(tmp_path.iterdir())


def test_download_attachment_writes_file_with_sha256(tmp_path):
    payload = b"png-bytes"
    session = FakeSession(
        FakeResponse(body=payload, headers={"content-type": "image/png"})
    )
    dest = tmp_path / "shot.png"
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/shot.png", dest=dest, max_file_mb=10
    )
    assert result["status"] == "downloaded"
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert dest.read_bytes() == payload


def test_download_attachment_blocks_html_login_page(tmp_path):
    session = FakeSession(
        FakeResponse(body=b"<html>auth</html>", headers={"content-type": "text/html"})
    )
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/login",
        dest=tmp_path / "x.png", max_file_mb=10,
    )
    assert result["status"] == "blocked_html_response"


def test_resolve_task_files_falls_back_to_uf_url_on_disk_denied():
    class ErrorSession:
        def json_action(self, action, payload):
            raise module.BitrixRestError("BITRIX REST ACTION BLOCKED: disk.file.get, codes=[]")

    entries = module.resolve_task_files(ErrorSession(), ["23474"])
    assert entries[0]["object_id"] == "23474"
    assert entries[0]["resolve_status"] == "uf_fallback"
    assert entries[0]["name"] is None
    assert entries[0]["href"] == module.uf_download_url("23474")
    assert "disk.file.get" in entries[0]["resolve_note"]


def test_uf_download_url_targets_attached_object():
    assert module.uf_download_url("23474") == (
        f"https://{PORTAL_HOST}/bitrix/tools/disk/uf.php?attachedId=23474&action=download&ncc=1"
    )


def test_resolve_task_files_keeps_disk_download_url_when_allowed():
    class DiskSession:
        def json_action(self, action, payload):
            assert action == "disk.file.get"
            return {"NAME": "shot.png", "DOWNLOAD_URL": f"https://{PORTAL_HOST}/disk/download/1"}

    entries = module.resolve_task_files(DiskSession(), ["7"])
    assert entries[0]["resolve_status"] == "ok"
    assert entries[0]["name"] == "shot.png"
    assert entries[0]["href"] == f"https://{PORTAL_HOST}/disk/download/1"


def test_resolve_task_files_falls_back_when_disk_has_no_url():
    class NoUrlSession:
        def json_action(self, action, payload):
            return {"NAME": "shot.png"}

    entries = module.resolve_task_files(NoUrlSession(), ["7"])
    assert entries[0]["resolve_status"] == "uf_fallback"
    assert entries[0]["href"] == module.uf_download_url("7")


def test_parse_content_disposition_prefers_utf8_filename():
    header = (
        'attachment; filename="Snimok-ekrana-_-2026_08_11-v-15.07.58.png"; '
        "filename*=utf-8''%D0%A1%D0%BD%D0%B8%D0%BC%D0%BE%D0%BA%20%D1%8D%D0%BA%D1%80%D0%B0%D0%BD%D0%B0"
        "%20-black%20%E2%80%94%202026_08_11%20v-15.07.58.png"
    )
    assert module.parse_content_disposition(header) == "Снимок экрана -black — 2026_08_11 v-15.07.58.png"


def test_parse_content_disposition_reads_plain_and_bare_values():
    assert module.parse_content_disposition('attachment; filename="report.pdf"') == "report.pdf"
    assert module.parse_content_disposition("inline; filename=video.mp4") == "video.mp4"
    assert module.parse_content_disposition(None) is None
    assert module.parse_content_disposition("attachment") is None


def test_extract_disk_file_ids_keeps_order_without_duplicates():
    text = (
        "до [disk file id=23474 width=600 height=338] "
        "и ещё [disk file id=23475 width=100 height=100], повтор 23474"
    )
    assert module.extract_disk_file_ids(text, "[disk file id=23474]") == ["23474", "23475"]
    assert module.extract_disk_file_ids(None, "") == []


def test_content_type_suffix_is_used_only_without_filename():
    assert module.content_type_suffix("video/mp4") == ".mp4"
    assert module.content_type_suffix("image/png; charset=binary") == ".png"
    assert module.content_type_suffix("application/octet-stream") == ""
    assert module.content_type_suffix(None) == ""


def test_json_attachment_preserves_bytes_only_for_expected_json(tmp_path):
    body = b'["slide 1", "slide 2"]\n'
    session = FakeSession(FakeResponse(body=body, headers={"content-type": "application/json"}))
    for suffix, status in [(".png", "failed_unexpected_json"), (".json", "downloaded")]:
        dest = tmp_path / ("saved-text" + suffix)
        result = module.download_attachment(
            session, href=f"https://{PORTAL_HOST}/disk/downloadFile/1/", dest=dest, max_file_mb=1,
        )
        assert result["status"] == status
        assert (dest.read_bytes() if dest.exists() else None) == (body if suffix == ".json" else None)


def test_download_attachment_reports_access_denied_for_bitrix_json_error(tmp_path):
    body = b'{"status":"error","errors":[{"message":"Bad permission. Could not read this file","code":0}]}'
    session = FakeSession(
        FakeResponse(body=body, headers={"content-type": "application/json; charset=UTF-8"})
    )
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/bitrix/tools/disk/uf.php?attachedId=1",
        dest=tmp_path / "x.json", max_file_mb=10,
    )
    assert result["status"] == "access_denied"
    assert "Bad permission" in result["reason"]
    assert not list(tmp_path.iterdir())


def test_download_attachment_reports_access_denied_for_403(tmp_path):
    session = FakeSession(FakeResponse(status=403, body=b"denied"))
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/disk/downloadFile/1/",
        dest=tmp_path / "x.png", max_file_mb=10,
    )
    assert result["status"] == "access_denied"
    assert result["http_status"] == 403
    assert not list(tmp_path.iterdir())


def test_download_attachment_returns_filename_from_content_disposition(tmp_path):
    session = FakeSession(
        FakeResponse(
            body=b"\x00\x00\x00\x20ftypisom",
            headers={
                "content-type": "video/mp4",
                "content-disposition": "attachment; filename=\"clip.mp4\"",
            },
        )
    )
    result = module.download_attachment(
        session, href=f"https://{PORTAL_HOST}/bitrix/tools/disk/uf.php?attachedId=1",
        dest=tmp_path / "attachment_1", max_file_mb=10,
    )
    assert result["status"] == "downloaded"
    assert result["filename"] == "clip.mp4"
    assert result["content_type"] == "video/mp4"


def test_fetch_task_media_names_task_file_from_content_disposition(tmp_path, monkeypatch):
    class TaskFileSession:
        request = FakeRequest(
            FakeResponse(
                body=b"\x00\x00\x00\x20ftypisom",
                headers={
                    "content-type": "video/mp4",
                    "content-disposition": (
                        "attachment; filename=\"2026_10_14-17_44_18.mp4\"; "
                        "filename*=utf-8''2026-10-14%2017-44-18.mp4"
                    ),
                },
            )
        )
        referer = f"https://{PORTAL_HOST}/"

        def json_action(self, action, payload):
            if action == "tasks.v2.Task.get":
                return {
                    "id": 28978,
                    "chatId": 0,
                    "fileIds": [],
                    "description": "скриншот [disk file id=23474 width=600 height=338]",
                }
            raise module.BitrixRestError(f"BITRIX REST ACTION BLOCKED: {action}")

        def form_action(self, action, payload):
            return {"messages": [], "files": [], "hasPrevPage": False}

    @contextlib.contextmanager
    def fake_open(task_id, *, state_path=None):
        yield TaskFileSession()

    monkeypatch.setattr(module, "open_rest_session", fake_open)
    manifest = module.fetch_task_media(28978, output_dir=tmp_path)
    entry = manifest["files"][0]
    assert entry["source"] == "TASK_FILE"
    assert entry["status"] == "downloaded"
    assert entry["resolve_status"] == "uf_fallback"
    assert entry["name"] == "2026-10-14 17-44-18.mp4"
    assert entry["media_kind"] == "video"
    assert (tmp_path / entry["local_path"]).read_bytes() == b"\x00\x00\x00\x20ftypisom"


def test_fetch_task_media_records_access_denied_without_fake_success(tmp_path, monkeypatch):
    class DeniedSession:
        request = FakeRequest(
            FakeResponse(
                body=b'{"status":"error","errors":[{"message":"Could not find attached object","code":0}]}',
                headers={"content-type": "application/json; charset=UTF-8"},
            )
        )
        referer = f"https://{PORTAL_HOST}/"

        def json_action(self, action, payload):
            if action == "tasks.v2.Task.get":
                return {"id": 1, "chatId": 0, "fileIds": ["999"], "description": ""}
            raise module.BitrixRestError(f"BITRIX REST ACTION BLOCKED: {action}")

        def form_action(self, action, payload):
            return {"messages": [], "files": [], "hasPrevPage": False}

    @contextlib.contextmanager
    def fake_open(task_id, *, state_path=None):
        yield DeniedSession()

    monkeypatch.setattr(module, "open_rest_session", fake_open)
    manifest = module.fetch_task_media(1, output_dir=tmp_path)
    entry = manifest["files"][0]
    assert entry["status"] == "access_denied"
    assert entry["local_path"] is None
    assert "Could not find attached object" in entry["reason"]
    assert not [path for path in tmp_path.iterdir() if path.name != "manifest.json"]


def test_frame_step_respects_interval_and_frame_budget():
    assert module.frame_step(None, 10, 15) == 10
    assert module.frame_step(60, 10, 15) == 10
    assert module.frame_step(300, 10, 15) == 20
    assert module.frame_step(3600, 10, 15) == 240


def test_extract_linked_chat_ids_from_all_link_formats():
    description = (
        "контекст: https://portal.test/online/?IM_DIALOG=chat39072&IM_MESSAGE=1040524 "
        "и /online/?IM_TASK=chat39072 и IM_HISTORY=chat12345"
    )
    assert module.extract_linked_chat_ids(description) == [12345, 39072]
    assert module.extract_linked_chat_ids(None, "", "без ссылок") == []
    assert module.extract_linked_chat_ids("IM_DIALOG=chat77") == [77]


def test_chat_file_candidates_skips_incomplete_entries():
    candidates = module.chat_file_candidates(
        [
            {"id": 1, "name": "a.mp4", "urlDownload": "https://portal.test/a.mp4"},
            {"id": 2, "name": None},
            {"name": "orphan.png"},
        ],
        source="LINKED_CHAT",
        chat_id=39072,
    )
    assert len(candidates) == 1
    assert candidates[0]["source"] == "LINKED_CHAT"
    assert candidates[0]["chat_id"] == 39072
    assert candidates[0]["object_id"] == "1"


def test_prepare_media_skips_non_downloaded_entries(tmp_path):
    manifest = {
        "output_dir": str(tmp_path),
        "files": [
            {"status": "skipped_oversize", "media_kind": "video", "local_path": None},
            {"status": "failed_http", "media_kind": "audio", "local_path": None},
        ],
    }
    enriched = module.prepare_media(manifest, transcribe=True, extract_video_frames=True)
    assert all("probe" not in entry and "transcript" not in entry for entry in enriched["files"])
