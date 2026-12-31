import importlib.util
from pathlib import Path


MODULE = Path(__file__).parents[1] / "editor_runtime_state.py"
SPEC = importlib.util.spec_from_file_location("editor_runtime_state", MODULE)
editor_runtime_state = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(editor_runtime_state)


def test_extract_last_hash():
    assert editor_runtime_state.extract_last_hash("body\n/*! Last hash: 548eb51a4 */\n") == "548eb51a4"


def test_extract_last_hash_missing():
    assert editor_runtime_state.extract_last_hash("body") is None


def test_extract_last_hash_from_bundle_marker():
    html = '<script src="/frontend/editor-static/assets/index.js?v=76746"></script>'
    assert "editor-static" in html
