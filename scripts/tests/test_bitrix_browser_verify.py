import importlib.util
import sys
from pathlib import Path


SCRIPTS = Path(__file__).parents[1]
sys.path.insert(0, str(SCRIPTS))
MODULE = SCRIPTS / "bitrix-browser-verify.py"
SPEC = importlib.util.spec_from_file_location("bitrix_browser_verify", MODULE)
module = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(module)


def test_compare_to_rest_reports_message_and_file_coverage():
    browser = {
        "messages": [{"id": "101"}, {"id": "102"}, {"id": "103"}],
        "media": [{"title": "image.png"}, {"title": "table.md"}],
        "files": [{"name": "evidence.zip"}],
    }
    rest = {
        "messages": [{"id": 102}, {"id": 103}, {"id": 104}],
        "attachments": [
            {"name": "image.png", "source": "CHAT_FILE"},
            {"name": "evidence.zip", "source": "CHAT_FILE"},
            {"name": "brief.docx", "source": "CHAT_FILE"},
            {"name": "spec.pdf", "source": "TASK_FILE"},
        ],
    }
    compare = module._compare_to_rest(browser, rest)
    assert compare["rest_messages"] == 3
    assert compare["browser_messages"] == 3
    assert compare["message_intersection"] == 2
    assert compare["messages_missing_in_browser"] == [104]
    assert compare["rest_chat_files"] == 3
    assert compare["chat_files_covered_by_name"] == 2
    assert compare["chat_files_missing_in_browser"] == ["brief.docx"]


def test_compare_to_rest_caps_missing_ids_sample():
    browser = {"messages": [], "media": [], "files": []}
    rest = {"messages": [{"id": index} for index in range(1, 31)], "attachments": []}
    compare = module._compare_to_rest(browser, rest)
    assert compare["message_intersection"] == 0
    assert len(compare["messages_missing_in_browser"]) == 20
    assert compare["messages_missing_in_browser"] == sorted(
        compare["messages_missing_in_browser"], reverse=True
    )
