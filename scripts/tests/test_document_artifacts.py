"""Проверки портативных QA-артефактов: docx, xlsx, pptx, pdf."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree.ElementTree import parse

import pytest
from scripts import document_artifacts as artifacts


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/document_artifacts.py"

pytest.importorskip("docx")
pytest.importorskip("openpyxl")
pytest.importorskip("pptx")
pytest.importorskip("pypdf")


def run(*args: str) -> dict:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert result.stdout, result.stderr
    return json.loads(result.stdout)


def test_docx_from_markdown_has_title_table_and_no_metadata(tmp_path):
    source = tmp_path / "report.md"
    source.write_text(
        "# Отчёт по прогону\n\n"
        "Описание результата и его значение.\n\n"
        "## Итоги\n\n"
        "- пункт один\n"
        "- пункт два\n\n"
        "| сценарий | статус |\n| --- | --- |\n| login | PASS |\n",
        encoding="utf-8",
    )
    out = tmp_path / "report.docx"
    created = run("docx", str(source), "--out", str(out))
    assert created["ok"] is True
    render = created["render"]
    assert isinstance(render["available"], bool)
    if render["available"]:
        assert render["providers"]
    else:
        assert render["typed_gap"] == "NO_RENDERER"

    inspected = run("inspect", str(out))
    summary = inspected["summary"]
    assert summary["first_style"] == "Title"
    assert summary["tables"] == 1
    assert summary["headings"] == 1
    assert inspected["warnings"] == []


def test_xlsx_from_json_rows_uses_header_and_is_scrubbed(tmp_path):
    source = tmp_path / "rows.json"
    source.write_text(
        json.dumps([{"layer": "api", "passed": 3}, {"layer": "ui", "passed": 2}]),
        encoding="utf-8",
    )
    out = tmp_path / "rows.xlsx"
    created = run("xlsx", str(source), "--out", str(out), "--sheet", "summary")
    assert created == {"ok": True, "path": str(out), "rows": 3, "columns": 2}

    inspected = run("inspect", str(out))
    assert inspected["summary"]["sheets"] == [{"title": "summary", "rows": 3, "columns": 2}]
    assert inspected["warnings"] == []


def test_inspect_pptx_and_pdf_reports_structure(tmp_path):
    pptx = pytest.importorskip("pptx")
    pypdf = pytest.importorskip("pypdf")

    deck = tmp_path / "deck.pptx"
    presentation = pptx.Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[5])
    presentation.save(str(deck))
    deck_summary = run("inspect", str(deck))["summary"]
    assert deck_summary["slides"] == 1
    assert deck_summary["shapes"] >= 0

    pdf_path = tmp_path / "doc.pdf"
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=200, height=200)
    with pdf_path.open("wb") as handle:
        writer.write(handle)
    pdf_summary = run("inspect", str(pdf_path))["summary"]
    assert pdf_summary["pages"] == 1
    assert "нет текстового слоя" in " ".join(run("inspect", str(pdf_path))["warnings"])


def test_render_docx_uses_r7_after_soffice_returns_no_new_artifact(tmp_path, monkeypatch, capsys):
    source = tmp_path / "visual.docx"
    pytest.importorskip("docx").Document().save(source)
    pypdf = pytest.importorskip("pypdf")

    out_dir = tmp_path / "render"
    out_dir.mkdir()
    target = out_dir / "visual.pdf"
    target.write_bytes(b"previous artifact")
    font_dir = tmp_path / "fonts"
    monkeypatch.setattr(artifacts, "r7_font_dir", lambda: font_dir)
    monkeypatch.setattr(artifacts, "find_provider", lambda name: name)

    calls = []

    def convert(command, **_kwargs):
        provider = command[0]
        calls.append(provider)
        if provider == "soffice":
            assert command[1].startswith("-env:UserInstallation=file:")
            return subprocess.CompletedProcess(command, 0, "", "")
        assert provider == "x2t"
        params = parse(command[1]).getroot()
        assert params.findtext("m_sFileFrom") == str(source.resolve())
        assert params.findtext("m_sFontDir") == str(font_dir)
        assert params.findtext("m_sAllFontsPath") == str(font_dir / "AllFonts.js")
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=300, height=400)
        writer.add_blank_page(width=300, height=400)
        writer.write(Path(params.findtext("m_sFileTo")))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(artifacts.subprocess, "run", convert)
    args = ["render", str(source), "--out-dir", str(out_dir)]
    with pytest.raises(SystemExit) as error:
        artifacts.main([*args, "--provider", "soffice"])
    assert error.value.code == 2
    assert json.loads(capsys.readouterr().out)["typed_gap"] == "RENDER_FAILED"
    assert target.read_bytes() == b"previous artifact"
    assert calls == ["soffice"]

    assert artifacts.main(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert calls == ["soffice", "soffice", "x2t"]
    assert payload["provider"] == "x2t"
    assert payload["scope"] == "pdf-all-pages"
    assert payload["attempts"][0]["provider"] == "soffice"
    assert payload["artifacts"] == [str(target)]
    assert len(pypdf.PdfReader(target).pages) == 2
    assert list(out_dir.iterdir()) == [target]


def test_render_pdf_renders_every_page_when_native_provider_available(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    source = tmp_path / "multi.pdf"
    writer = pypdf.PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=300, height=400)
    with source.open("wb") as handle:
        writer.write(handle)

    out_dir = tmp_path / "render"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "render", str(source), "--out-dir", str(out_dir)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    payload = json.loads(result.stdout)
    if payload.get("typed_gap") == "NO_RENDERER":
        assert result.returncode == 2
        return
    assert payload["provider"] == "sips", payload
    assert payload["scope"] == "png-all-pages"
    assert len(payload["artifacts"]) == 3
    for artifact in payload["artifacts"]:
        assert Path(artifact).exists()


def test_render_reports_typed_gap_when_provider_missing(tmp_path, monkeypatch, capsys):
    docx = pytest.importorskip("docx")
    source = tmp_path / "visual.docx"
    docx.Document().save(str(source))

    monkeypatch.setattr(artifacts, "find_provider", lambda _name: None)
    with pytest.raises(SystemExit) as error:
        artifacts.main([
            "render", str(source), "--out-dir", str(tmp_path / "render"), "--provider", "soffice",
        ])
    assert error.value.code == 2
    assert json.loads(capsys.readouterr().out)["typed_gap"] == "NO_RENDERER"


def test_ocr_reports_missing_language_gap(tmp_path):
    if not shutil.which("tesseract"):
        pytest.skip("tesseract не установлен")
    pil = pytest.importorskip("PIL.Image")
    image = tmp_path / "sample.png"
    pil.new("RGB", (200, 80), "white").save(image)

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "ocr", str(image), "--lang", "rus+zzz"],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    payload = json.loads(result.stdout)
    assert result.returncode == 2
    assert payload["typed_gap"] == "NO_OCR_LANGUAGE"
    assert payload["requested"] == ["rus", "zzz"]


def test_ocr_reads_russian_text_from_image(tmp_path):
    if not shutil.which("tesseract"):
        pytest.skip("tesseract не установлен")
    Image = pytest.importorskip("PIL.Image")
    ImageDraw = pytest.importorskip("PIL.ImageDraw")
    ImageFont = pytest.importorskip("PIL.ImageFont")

    font_path = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
    if not Path(font_path).exists():
        pytest.skip("нет шрифта с кириллицей")
    image = tmp_path / "scan.png"
    canvas = Image.new("RGB", (900, 200), "white")
    draw = ImageDraw.Draw(canvas)
    draw.text((30, 40), "Дефект: кнопка Копировать не активна", font=ImageFont.truetype(font_path, 32), fill="black")
    draw.text((30, 120), "Task 28600 FAIL", font=ImageFont.truetype(font_path, 32), fill="black")
    canvas.save(image)

    text_out = tmp_path / "scan.txt"
    payload = run("ocr", str(image), "--lang", "rus+eng", "--out", str(text_out))
    assert payload["provider"] == "tesseract"
    assert payload["pages"][0]["mean_confidence"] > 60
    recognized = text_out.read_text(encoding="utf-8")
    assert "Копировать" in recognized
    assert "активна" in recognized


def test_ocr_reads_every_pdf_page(tmp_path):
    if not shutil.which("tesseract"):
        pytest.skip("tesseract не установлен")
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")

    source = tmp_path / "two-pages.pdf"
    canvas = reportlab.Canvas(str(source))
    for label in ("Page one QA", "Page two QA"):
        canvas.drawString(72, 700, label)
        canvas.showPage()
    canvas.save()

    text_out = tmp_path / "pages.txt"
    payload = run("ocr", str(source), "--lang", "eng", "--out", str(text_out))
    assert len(payload["pages"]) == 2
    recognized = text_out.read_text(encoding="utf-8")
    assert "Page one" in recognized
    assert "Page two" in recognized


def test_typed_gaps_for_missing_file_and_unknown_format(tmp_path):
    missing = subprocess.run(
        [sys.executable, str(SCRIPT), "inspect", str(tmp_path / "nope.docx")],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert missing.returncode == 2
    assert json.loads(missing.stdout)["typed_gap"] == "MISSING_ARTIFACT"

    unknown = subprocess.run(
        [sys.executable, str(SCRIPT), "inspect", str(tmp_path / "file.txt")],
        capture_output=True,
        text=True,
        cwd=ROOT,
        check=False,
    )
    assert unknown.returncode == 2
    assert json.loads(unknown.stdout)["typed_gap"] == "UNSUPPORTED_FORMAT"
