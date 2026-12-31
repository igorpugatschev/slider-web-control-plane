import importlib.util
import json
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "summarize_http_capture.py"
SPEC = importlib.util.spec_from_file_location("summarize_http_capture", MODULE_PATH)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_curl_summary_never_exposes_secret_values():
    capture = """curl 'https://user:userinfo-secret@example.test/copy?id=7&token=query-secret' \\
      -X POST -H 'Authorization: Bearer auth-secret' \\
      -H 'Cookie: session=cookie-secret' \\
      --data-raw '{"web_id": 4103, "password": "body-secret"}'"""

    summary = MODULE.summarize_text(capture)
    rendered = json.dumps(summary)

    assert summary["methods"] == ["POST"]
    assert summary["header_names"] == ["Authorization", "Cookie"]
    assert summary["body_keys"] == ["password", "web_id"]
    assert "query-secret" not in rendered
    assert "auth-secret" not in rendered
    assert "cookie-secret" not in rendered
    assert "body-secret" not in rendered
    assert "userinfo-secret" not in rendered
    assert "[REDACTED]@example.test" in rendered
    assert "token=%5BREDACTED%5D" in rendered


def test_fetch_summary_reports_structure_without_values():
    capture = """fetch("https://example.test/api/v1/presentation/copy", {
      "method": "POST",
      "headers": {"Content-Type": "application/json", "X-API-Key": "key-secret"},
      "body": "{\\"id\\":13655,\\"is_template\\":true}"
    })"""

    summary = MODULE.summarize_text(capture)
    rendered = json.dumps(summary)

    assert summary["header_names"] == ["Content-Type", "X-API-Key"]
    assert summary["body_keys"] == ["id", "is_template"]
    assert "13655" not in rendered
    assert "key-secret" not in rendered


def test_unclassified_text_has_typed_result_without_echoing_input():
    secret = "unstructured-secret-value"
    summary = MODULE.summarize_text(secret)

    assert summary["classified"] is False
    assert secret not in json.dumps(summary)
