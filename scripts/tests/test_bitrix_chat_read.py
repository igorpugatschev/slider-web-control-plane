"""Проверки чтения чата задачи: разбор ссылки и слияние асинхронных полей."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/bitrix_chat_read.py"


def load_module():
    spec = importlib.util.spec_from_file_location("bitrix_chat_read", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_parse_chat_url_extracts_chat_and_focus():
    module = load_module()
    chat, focus = module.parse_chat_url(
        "https://tracker.example.internal/online/?IM_TASK=chat39262&IM_MESSAGE=1032148"
    )
    assert chat == "chat39262" and focus == "1032148"
    chat_only, focus_absent = module.parse_chat_url(
        "https://tracker.example.internal/online/?IM_TASK=chat39262"
    )
    assert chat_only == "chat39262" and focus_absent is None


def test_parse_chat_url_requires_im_task():
    module = load_module()
    with pytest.raises(SystemExit) as excinfo:
        module.parse_chat_url("https://tracker.example.internal/online/")
    assert excinfo.value.code == 2


def test_merge_message_fills_late_hydrated_fields():
    module = load_module()
    first = module.merge_message({}, {"id": "1", "text": "привет", "author": None, "time": None,
                                      "quote": None, "links": [], "media": []})
    assert first["author"] is None and first["text"] == "привет"
    merged = module.merge_message(first, {"id": "1", "text": "привет", "author": "Дизайнер",
                                          "time": "20:30", "quote": None,
                                          "links": ["https://figma.com/x"], "media": []})
    assert merged["author"] == "Дизайнер" and merged["time"] == "20:30"
    assert merged["links"] == ["https://figma.com/x"]


def test_merge_message_keeps_first_non_empty_and_unions_lists():
    module = load_module()
    existing = {"id": "2", "author": "Первый", "text": "а", "time": "10:00", "quote": "",
                "links": ["a"], "media": [{"object_id": "image", "title": ""}]}
    fresh = {"id": "2", "author": "Второй", "text": "б", "time": "11:00", "quote": "",
             "links": ["a", "b"], "media": [{"object_id": "image", "title": ""}, {"object_id": "video", "title": ""}]}
    merged = module.merge_message(existing, fresh)
    assert merged["author"] == "Первый" and merged["text"] == "а"
    assert merged["links"] == ["a", "b"] and len(merged["media"]) == 2


def test_extract_actor_from_text_reads_first_line_name():
    module = load_module()
    assert module.extract_actor_from_text(
        "Кристина Шалагина\nМакет: https://www.figma.com/design/x"
    ) == "Кристина Шалагина"
    assert module.extract_actor_from_text("Просто текст без имени") is None
    assert module.extract_actor_from_text("одиночное\n\nслово") is None
    assert module.extract_actor_from_text(None) is None


def test_propagate_authors_inherits_within_group_and_falls_back_to_text():
    module = load_module()
    messages = [
        {"id": "1", "author": "QA", "group_index": 1, "text": "привет"},
        {"id": "2", "author": None, "group_index": 1, "text": "продолжение"},
        {"id": "3", "author": None, "group_index": 2, "text": "Кристина Шалагина\nМакет: ссылка"},
        {"id": "4", "author": None, "group_index": 2, "text": "Поведение: шаг 1"},
    ]
    result = module.propagate_authors(messages)
    assert result[1]["author"] == "QA" and result[1]["author_inherited"] is True
    assert result[2]["author"] == "Кристина Шалагина" and result[2]["author_from_text"] is True
    assert result[3]["author"] == "Кристина Шалагина"
