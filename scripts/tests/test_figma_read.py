"""Проверки портативного Figma-ридера: разбор ссылки, слои, readiness."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/figma_read.py"


def load_module():
    spec = importlib.util.spec_from_file_location("figma_read", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def run(*args: str) -> tuple[int, dict]:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert result.stdout.strip(), result.stderr
    return result.returncode, json.loads(result.stdout)


def test_parse_node_id_from_design_url():
    module = load_module()
    url = "https://www.figma.com/design/example-figma-file-key/Slider-Editor--Dev---Copy-?node-id=14512-98114&t=abc"
    assert module.parse_node_id(url) == "14512:98114"
    assert module.parse_node_id("https://www.figma.com/design/example-figma-file-key/File") is None


def test_normalize_layers_dedupes_and_normalizes_depth():
    module = load_module()
    rows = [
        {"node_id": "1:1", "name": "  Dark theme ", "x": 100.0, "selected": True},
        {"node_id": "1:1", "name": "Dark theme", "x": 100.0, "selected": True},
        {"node_id": "1:2", "name": "Light theme", "x": 116.5, "selected": False},
        {"node_id": None, "name": "", "x": 116.5, "selected": False},
        {"node_id": "1:3", "name": "Editor", "x": 132.0, "selected": False},
    ]
    layers = module.normalize_layers(rows)
    assert [layer["name"] for layer in layers] == ["Dark theme", "Light theme", "Editor"]
    assert [layer["depth"] for layer in layers] == [0, 2, 4]
    assert layers[0]["selected"] is True


def test_readiness_reports_browser_or_typed_gap():
    code, payload = run("readiness")
    if payload.get("typed_gap") == "NO_BROWSER":
        assert code == 2
        return
    assert code == 0
    assert payload["provider"] == "playwright-chromium"
    assert payload["properties_channel"] == "PROPERTIES_REQUIRES_LOGIN"


def test_gate_patterns_match_real_figma_text():
    module = load_module()
    assert module.LOGIN_GATE_PATTERN.search("Sign up to comment, edit, inspect and more.")
    assert module.LOGIN_GATE_PATTERN.search("You need access to view this file")
    assert module.CONSENT_PATTERN.search("Do not allow cookies")
    assert not module.LOGIN_GATE_PATTERN.search("Slider Editor (Dev) (Copy)")


def test_parse_file_key_from_design_and_file_urls():
    module = load_module()
    assert module.parse_file_key("https://www.figma.com/design/example-figma-file-key/Name?node-id=1-2") == "example-figma-file-key"
    assert module.parse_file_key("https://www.figma.com/file/abc123/Name") == "abc123"
    assert module.parse_file_key("https://www.figma.com/") is None


def test_color_to_hex_and_ledger_extraction():
    module = load_module()
    assert module.color_to_hex({"r": 1, "g": 1, "b": 1}) == "#FFFFFF"
    assert module.color_to_hex(None) is None
    node = {
        "id": "1:1",
        "name": "Error modal",
        "type": "FRAME",
        "absoluteBoundingBox": {"x": 0, "y": 0, "width": 420, "height": 180},
        "fills": [{"type": "SOLID", "color": {"r": 0, "g": 0, "b": 0}}],
        "cornerRadius": 12,
        "layoutMode": "VERTICAL",
        "itemSpacing": 16,
        "paddingLeft": 24,
        "children": [
            {
                "id": "1:2",
                "name": "Message",
                "type": "TEXT",
                "characters": "Я не могу сгенерировать это изображение",
                "style": {"fontFamily": "Inter", "fontSize": 16, "fontWeight": 500},
                "absoluteBoundingBox": {"x": 24, "y": 20, "width": 372, "height": 48},
            }
        ],
    }
    ledger = module.build_ledger(node)
    assert [item["id"] for item in ledger] == ["1:1", "1:2"]
    assert ledger[0]["fills"][0]["color"] == "#000000"
    assert ledger[0]["autoLayout"]["itemSpacing"] == 16
    assert ledger[1]["depth"] == 1
    assert ledger[1]["textStyle"]["fontFamily"] == "Inter"
    assert "сгенерировать" in ledger[1]["characters"]


def test_ledger_does_not_silently_drop_elements_after_two_hundred():
    module = load_module()
    node = {"id": "1:0", "type": "FRAME", "children": [
        {"id": f"1:{index}", "type": "TEXT", "characters": "a" * 301}
        for index in range(1, 206)
    ]}

    ledger = module.build_ledger(node)

    assert len(ledger) == 206
    assert ledger[-1]["id"] == "1:205"
    assert ledger[-1]["characters"] == "a" * 301


def test_load_token_reads_env_and_ignores_missing(tmp_path):
    module = load_module()
    env = tmp_path / ".env"
    env.write_text("# comment\nbitrix24_login=user\nfigma_token=secret-token\n", encoding="utf-8")
    assert module.load_token(env) == "secret-token"
    empty = tmp_path / "empty.env"
    empty.write_text("other=1\n", encoding="utf-8")
    assert module.load_token(empty) is None
    assert module.load_token(tmp_path / "absent.env") is None


def test_api_error_gaps_cover_auth_access_and_rate_limit():
    module = load_module()
    assert module.API_ERROR_GAPS[401] == "AUTH"
    assert module.API_ERROR_GAPS[403] == "ACCESS"
    assert module.API_ERROR_GAPS[404] == "NODE_NOT_FOUND"
    assert module.API_ERROR_GAPS[429] == "RATE_LIMITED"


def test_properties_without_token_reports_typed_gap(tmp_path):
    env = tmp_path / "empty.env"
    env.write_text("bitrix24_login=user\n", encoding="utf-8")
    code, payload = run(
        "properties",
        "https://www.figma.com/design/example-figma-file-key/Name?node-id=14512-98114",
        "--env-path", str(env),
    )
    assert code == 2
    assert payload["typed_gap"] == "NO_FIGMA_TOKEN"


def test_load_credentials_reads_only_figma_keys(tmp_path):
    module = load_module()
    env = tmp_path / ".env"
    env.write_text(
        "bitrix24_login=user\nFIGMA_EMAIL=a@b.c\nFIGMA_PASSWORD=secret\n",
        encoding="utf-8",
    )
    credentials = module.load_credentials(env)
    assert sorted(credentials) == ["FIGMA_EMAIL", "FIGMA_PASSWORD"]
    assert module.load_credentials(tmp_path / "absent.env") == {}


def test_default_user_agent_is_not_headless():
    """CDN Figma отвечает 403 на headless-строку: UA обязан быть обычным."""
    module = load_module()
    agent = module.DEFAULT_USER_AGENT
    assert "HeadlessChrome" not in agent
    assert "Chrome/" in agent and "Safari/537.36" in agent
    assert "Macintosh" in agent


def test_load_token_is_case_insensitive(tmp_path):
    """Ключ в .env может быть записан в верхнем регистре."""
    module = load_module()
    env = tmp_path / ".env"
    env.write_text("FIGMA_TOKEN=upper-case-secret\n", encoding="utf-8")
    assert module.load_token(env) == "upper-case-secret"
    env.write_text("figma_token=lower-case-secret\n", encoding="utf-8")
    assert module.load_token(env) == "lower-case-secret"


def test_filter_comments_by_target_node():
    module = load_module()
    items = [
        {"id": "1", "node_id": "14512:98114", "message": "по фрейму задачи"},
        {"id": "2", "node_id": "12999:94157", "message": "по другому узлу"},
        {"id": "3", "node_id": None, "message": "общий комментарий"},
    ]
    assert [c["id"] for c in module.filter_comments(items, "14512:98114")] == ["1"]
    assert len(module.filter_comments(items, None)) == 3


def test_resolve_token_prefers_corporate_and_reports_key(tmp_path):
    module = load_module()
    env = tmp_path / ".env"
    env.write_text(
        "FIGMA_TOKEN=personal\nCORP_FIGMA_TOKEN=corporate\n", encoding="utf-8"
    )
    assert module.resolve_token(env) == ("corp_figma_token", "corporate")
    assert module.resolve_token(env, "FIGMA_TOKEN") == ("figma_token", "personal")
    assert module.load_token(env) == "corporate"
    env.write_text("FIGMA_TOKEN=only-personal\n", encoding="utf-8")
    assert module.resolve_token(env) == ("figma_token", "only-personal")
    assert module.resolve_token(env, "corp_figma_token") == (None, None)


def test_full_mode_without_token_reports_typed_gap(tmp_path, capsys):
    module = load_module()
    env = tmp_path / ".env"
    env.write_text("OTHER=fixture\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        module.main(
            [
                "full",
                "https://www.figma.com/design/example-figma-file-key/F?node-id=1-2",
                "--env-path", str(env),
                "--out-dir", str(tmp_path / "out"),
            ]
        )
    assert exc.value.code == 2
    assert json.loads(capsys.readouterr().out)["typed_gap"] == "NO_FIGMA_TOKEN"


def test_full_mode_collects_maximum_data_and_keeps_typed_gaps(tmp_path, monkeypatch, capsys):
    module = load_module()
    env = tmp_path / ".env"
    env.write_text("CORP_FIGMA_TOKEN=corporate\n", encoding="utf-8")
    node_id = "1:2"
    document_node = {
        "id": node_id,
        "name": "Frame",
        "type": "FRAME",
        "absoluteBoundingBox": {"x": 0.0, "y": 0.0, "width": 100.0, "height": 50.0},
        "children": [
            {
                "id": "1:3",
                "name": "Text",
                "type": "TEXT",
                "absoluteBoundingBox": {"x": 0.0, "y": 0.0, "width": 10.0, "height": 10.0},
                "fills": [{"type": "SOLID", "color": {"r": 1.0, "g": 1.0, "b": 1.0}}],
            }
        ],
    }
    payloads = {
        "/files/key": (
            {"name": "File", "lastModified": "2026-10-01", "version": "1",
             "styles": {"s": {}}, "components": {}, "componentSets": {}},
            None,
        ),
        "/files/key/nodes?ids=1%3A2&geometry=paths": (
            {"nodes": {node_id: {"document": document_node}}}, None,
        ),
        "/files/key/styles": ({"meta": {"styles": [{"key": "s"}]}}, None),
        "/files/key/components": ({"meta": {"components": [{"key": "c"}]}}, None),
        "/files/key/component_sets": ({"meta": {"component_sets": []}}, None),
        "/files/key/variables/local": (
            None, {"typed_gap": "AUTH", "status": 403, "path": "/files/key/variables/local"},
        ),
        "/files/key/images": ({"meta": {"images": {"ref": "https://img.example/x"}}}, None),
        "/files/key/comments": ({"comments": [{"id": "1"}]}, None),
    }

    def fake_soft(path, token, timeout):
        assert path in payloads, f"неожиданный endpoint: {path}"
        return payloads[path]

    monkeypatch.setattr(module, "api_get_soft", fake_soft)
    code = module.main(
        [
            "full",
            "https://www.figma.com/design/key/File?node-id=1-2",
            "--env-path", str(env),
            "--out-dir", str(tmp_path / "out"),
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "RESOLVED"
    assert payload["channel"] == "figma-rest-api"
    assert payload["summary"]["document"]["styles"] == 1
    assert payload["summary"]["target_node"]["nodes_in_ledger"] == 2
    assert payload["summary"]["image_fills"] == 1
    assert payload["summary"]["comments"] == 1
    assert payload["typed_gaps"][0]["typed_gap"] == "AUTH"
    assert any(path.endswith("file-document.json") for path in payload["artifacts"])
    assert not any(path.endswith("file-variables.json") for path in payload["artifacts"])
