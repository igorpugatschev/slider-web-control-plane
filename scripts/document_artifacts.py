#!/usr/bin/env python3
"""Портативные артефакты QA: docx, xlsx, pptx, pdf без плагинов клиента.

Команды:
  inspect <path>            структурная проверка артефакта (JSON в stdout)
  docx <markdown> --out     собрать .docx из markdown-подмножества
  xlsx <json|csv> --out     собрать .xlsx из таблицы
  scrub <path> [--out]      очистить метаданные перед передачей артефакта

Визуальная проверка render использует внешние рендереры. Если ни один
применимый провайдер не установлен, команда возвращает NO_RENDERER.
"""

from __future__ import annotations

import argparse
import csv
import importlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NoReturn
from xml.etree.ElementTree import Element, ElementTree, SubElement


LIBRARIES_FOR = {
    "docx": "python-docx",
    "xlsx": "openpyxl",
    "pptx": "python-pptx",
    "pdf": "pypdf",
}
RENDER_PROVIDERS: dict[str, tuple[str, ...]] = {
    "soffice": ("soffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice"),
    "x2t": ("/Applications/R7-Office.app/Contents/Resources/converter/x2t",),
    "qlmanage": ("/usr/bin/qlmanage", "qlmanage"),
    "sips": ("/usr/bin/sips", "sips"),
}
PROVIDER_SCOPE = {
    "soffice": "pdf-all-pages",
    "x2t": "pdf-all-pages",
    "qlmanage": "first-page-png",
    "sips": "png-all-pages",
}
# PDF уже можно растеризовать постранично; для офисных форматов сначала нужен
# конвертер в PDF, поэтому sips для них не предлагается.
PREFERRED_BY_FORMAT = {
    "pdf": ("sips", "qlmanage"),
    "docx": ("soffice", "x2t", "qlmanage"),
    "xlsx": ("soffice", "qlmanage"),
    "pptx": ("soffice", "qlmanage"),
}
STRING_METADATA = (
    "author",
    "last_modified_by",
    "category",
    "comments",
    "content_status",
    "identifier",
    "keywords",
    "language",
    "subject",
    "title",
    "version",
)


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def fail(kind: str, message: str, **extra: Any) -> NoReturn:
    emit({"ok": False, "typed_gap": kind, "message": message, **extra})
    raise SystemExit(2)


def require(module_name: str) -> Any:
    try:
        return importlib.import_module(module_name)
    except ImportError:
        fail(
            "NO_LIBRARY",
            f"нет библиотеки {LIBRARIES_FOR.get(module_name, module_name)}; установите её через"
            " ./.venv/bin/python -m pip install -r requirements-tools.txt",
        )


def detect_format(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".")
    if suffix not in LIBRARIES_FOR:
        fail("UNSUPPORTED_FORMAT", f"формат .{suffix} не поддержан", path=str(path))
    if not path.exists():
        fail("MISSING_ARTIFACT", "файл не найден", path=str(path))
    return suffix


def r7_font_dir() -> Path | None:
    directory = Path.home() / "Library/Application Support/ru.nkt.r7-office-signature/data/fonts"
    files = (directory / "font_selection.bin", directory / "AllFonts.js")
    try:
        return directory if all(file.is_file() and file.stat().st_size > 0 for file in files) else None
    except OSError:
        return None


def find_provider(name: str) -> str | None:
    if name == "x2t" and r7_font_dir() is None:
        return None
    for candidate in RENDER_PROVIDERS[name]:
        found = candidate if Path(candidate).exists() else shutil.which(candidate)
        if found:
            return found
    return None


def available_providers() -> list[str]:
    return [name for name in RENDER_PROVIDERS if find_provider(name)]


def preferred_providers(file_format: str) -> list[str]:
    return [
        name for name in PREFERRED_BY_FORMAT.get(file_format, ()) if find_provider(name)
    ]


def renderer_state(file_format: str | None = None) -> dict[str, Any]:
    providers = available_providers()
    if not providers:
        return {
            "available": False,
            "providers": [],
            "typed_gap": "NO_RENDERER",
            "note": "визуальный рендер недоступен; структурная проверка выполнена",
        }
    state: dict[str, Any] = {"available": True, "providers": providers}
    if file_format is not None:
        preferred = preferred_providers(file_format)
        state["preferred"] = preferred[0] if preferred else None
        state["scope"] = PROVIDER_SCOPE.get(preferred[0]) if preferred else None
    return state



def inspect_docx(path: Path) -> dict[str, Any]:
    docx = require("docx")
    document = docx.Document(str(path))
    paragraphs = [p for p in document.paragraphs]
    styles = [p.style.name if p.style is not None else "" for p in paragraphs]
    non_empty = [p.text.strip() for p in paragraphs if p.text.strip()]
    warnings = []
    if not styles or styles[0].lower() != "title":
        warnings.append("docx: первый абзац не в стиле Title")
    if len(non_empty) == 0:
        warnings.append("docx: нет текстового содержимого")
    if (document.core_properties.author or "").strip():
        warnings.append("docx: заполнены метаданные автора")
    return {
        "paragraphs": len(paragraphs),
        "non_empty_paragraphs": len(non_empty),
        "tables": len(document.tables),
        "headings": sum(1 for s in styles if s.lower().startswith("heading")),
        "first_style": styles[0] if styles else None,
        "warnings": warnings,
    }


def inspect_xlsx(path: Path) -> dict[str, Any]:
    openpyxl = require("openpyxl")
    workbook = openpyxl.load_workbook(str(path), data_only=True)
    sheets = [
        {
            "title": sheet.title,
            "rows": sheet.max_row,
            "columns": sheet.max_column,
        }
        for sheet in workbook.worksheets
    ]
    properties = workbook.properties
    filled = [
        name
        for name in ("creator", "lastModifiedBy", "title", "subject", "keywords", "description")
        if (getattr(properties, name, None) or "") != ""
    ]
    warnings = []
    if not sheets:
        warnings.append("xlsx: нет листов")
    if filled:
        warnings.append(f"xlsx: заполнены метаданные {', '.join(filled)}")
    return {"sheets": sheets, "warnings": warnings}


def inspect_pptx(path: Path) -> dict[str, Any]:
    pptx = require("pptx")
    presentation = pptx.Presentation(str(path))
    slides = list(presentation.slides)
    shapes = sum(len(slide.shapes) for slide in slides)
    notes = sum(1 for slide in slides if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip())
    warnings = []
    if not slides:
        warnings.append("pptx: нет слайдов")
    if (presentation.core_properties.author or "").strip():
        warnings.append("pptx: заполнены метаданные автора")
    return {
        "slides": len(slides),
        "shapes": shapes,
        "slides_with_notes": notes,
        "warnings": warnings,
    }


def inspect_pdf(path: Path) -> dict[str, Any]:
    pypdf = require("pypdf")
    reader = pypdf.PdfReader(str(path))
    pages = list(reader.pages)
    text_length = sum(len((page.extract_text() or "").strip()) for page in pages[:3])
    metadata = {str(k): str(v) for k, v in (reader.metadata or {}).items()}
    warnings = []
    if reader.is_encrypted:
        warnings.append("pdf: файл зашифрован")
    if text_length == 0:
        warnings.append("pdf: нет текстового слоя на первых страницах")
    if metadata:
        warnings.append("pdf: заполнены метаданные")
    return {"pages": len(pages), "text_length_head": text_length, "metadata": metadata, "warnings": warnings}


INSPECTORS = {
    "docx": inspect_docx,
    "xlsx": inspect_xlsx,
    "pptx": inspect_pptx,
    "pdf": inspect_pdf,
}


def command_inspect(args: argparse.Namespace) -> int:
    path = Path(args.path)
    file_format = detect_format(path)
    summary = INSPECTORS[file_format](path)
    emit(
        {
            "ok": True,
            "path": str(path),
            "format": file_format,
            "summary": summary,
            "warnings": summary.get("warnings", []),
            "render": renderer_state(file_format),
        }
    )
    return 0


def read_table(path: Path) -> tuple[list[list[Any]], bool]:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8", newline="") as handle:
            rows = [row for row in csv.reader(handle)]
        return rows, False
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "rows" in payload:
        payload = payload["rows"]
    if not isinstance(payload, list) or not payload:
        fail("BAD_INPUT", "ожидался непустой список строк или объект с rows")
    if isinstance(payload[0], dict):
        header = list(payload[0].keys())
        rows = [header] + [[row.get(name, "") for name in header] for row in payload]
        return rows, True
    return [list(row) for row in payload], False


def scrub_workbook(workbook: Any) -> None:
    for name in ("creator", "lastModifiedBy", "title", "subject", "keywords", "description"):
        setattr(workbook.properties, name, "")


def command_xlsx(args: argparse.Namespace) -> int:
    openpyxl = require("openpyxl")
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    rows, had_header = read_table(Path(args.input))
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = args.sheet
    for row in rows:
        sheet.append(row)
    if had_header:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
    for index in range(1, sheet.max_column + 1):
        width = max(
            (len(str(sheet.cell(row=r, column=index).value or "")) for r in range(1, sheet.max_row + 1)),
            default=8,
        )
        sheet.column_dimensions[get_column_letter(index)].width = min(width + 2, 60)
    scrub_workbook(workbook)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(str(output))
    emit({"ok": True, "path": str(output), "rows": sheet.max_row, "columns": sheet.max_column})
    return 0


def parse_markdown(text: str) -> list[tuple[str, Any]]:
    blocks: list[tuple[str, Any]] = []
    lines = text.splitlines()
    index = 0
    title_done = False
    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("```"):
            index += 1
            code: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code.append(lines[index])
                index += 1
            index += 1
            blocks.append(("code", "\n".join(code)))
            continue
        if stripped.startswith("|") and index + 1 < len(lines) and set(lines[index + 1].strip()) <= set("|-: "):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            index += 2
            body: list[list[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                body.append([c.strip() for c in lines[index].strip().strip("|").split("|")])
                index += 1
            blocks.append(("table", (header, body)))
            continue
        if stripped.startswith("#"):
            level = len(stripped) - len(stripped.lstrip("#"))
            text_value = stripped[level:].strip()
            if level == 1 and not title_done:
                blocks.append(("title", text_value))
                title_done = True
            else:
                blocks.append(("heading", (max(1, min(level - 1, 4)), text_value)))
            index += 1
            continue
        if stripped.startswith(("- ", "* ")):
            blocks.append(("bullet", stripped[2:].strip()))
            index += 1
            continue
        if len(stripped) > 2 and stripped[0].isdigit() and stripped[1:3] == ". ":
            blocks.append(("number", stripped[3:].strip()))
            index += 1
            continue
        blocks.append(("paragraph", stripped))
        index += 1
    return blocks


def strip_inline(text: str) -> str:
    return text.replace("**", "").replace("`", "")


def command_docx(args: argparse.Namespace) -> int:
    docx = require("docx")
    blocks = parse_markdown(Path(args.input).read_text(encoding="utf-8"))
    document = docx.Document()
    if args.title:
        document.add_heading(args.title, 0)
    for kind, value in blocks:
        if kind == "title":
            document.add_heading(strip_inline(value), 0)
        elif kind == "heading":
            level, text = value
            document.add_heading(strip_inline(text), level=level)
        elif kind == "bullet":
            document.add_paragraph(strip_inline(value), style="List Bullet")
        elif kind == "number":
            document.add_paragraph(strip_inline(value), style="List Number")
        elif kind == "code":
            for code_line in value.splitlines() or [""]:
                document.add_paragraph(code_line)
        elif kind == "table":
            header, body = value
            table = document.add_table(rows=1, cols=len(header))
            table.style = "Table Grid"
            for cell, text in zip(table.rows[0].cells, header):
                cell.text = strip_inline(text)
            for row in body:
                cells = table.add_row().cells
                for cell, text in zip(cells, row):
                    cell.text = strip_inline(text)
        else:
            document.add_paragraph(strip_inline(value))
    scrub_docx(document)
    output = Path(args.out)
    output.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output))
    emit({"ok": True, "path": str(output), "blocks": len(blocks), "render": renderer_state("docx")})
    return 0


def scrub_docx(document: Any) -> None:
    properties = document.core_properties
    for name in STRING_METADATA:
        try:
            setattr(properties, name, "")
        except (AttributeError, ValueError):
            continue


def command_scrub(args: argparse.Namespace) -> int:
    path = Path(args.path)
    file_format = detect_format(path)
    output = Path(args.out) if args.out else path
    if file_format == "docx":
        docx = require("docx")
        document = docx.Document(str(path))
        scrub_docx(document)
        document.save(str(output))
    elif file_format == "xlsx":
        openpyxl = require("openpyxl")
        workbook = openpyxl.load_workbook(str(path))
        scrub_workbook(workbook)
        workbook.save(str(output))
    elif file_format == "pptx":
        pptx = require("pptx")
        presentation = pptx.Presentation(str(path))
        for name in STRING_METADATA:
            try:
                setattr(presentation.core_properties, name, "")
            except (AttributeError, ValueError):
                continue
        presentation.save(str(output))
    else:
        pypdf = require("pypdf")
        reader = pypdf.PdfReader(str(path))
        writer = pypdf.PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.add_metadata({})
        with output.open("wb") as handle:
            writer.write(handle)
    emit({"ok": True, "path": str(output), "format": file_format, "scrubbed": True})
    return 0


class RenderFailure(Exception):
    def __init__(self, provider: str, message: str, **details: Any) -> None:
        super().__init__(message)
        self.evidence = {"provider": provider, "message": message, **details}


def _run_renderer(command: list[str], provider: str, produced: list[Path], timeout: int) -> None:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
    except subprocess.TimeoutExpired as error:
        raise RenderFailure(provider, f"{provider} не завершился за {timeout}s") from error
    except OSError as error:
        raise RenderFailure(provider, f"{provider} не запустился", detail=str(error)) from error
    missing = [str(item) for item in produced if not item.is_file() or item.stat().st_size == 0]
    if result.returncode != 0 or missing:
        tail = (result.stderr or result.stdout or "").strip().splitlines()
        raise RenderFailure(
            provider,
            f"{provider} не создал артефакт",
            returncode=result.returncode,
            detail=tail[-1] if tail else None,
            missing=missing or None,
        )


def render_with_x2t(binary: str, source: Path, produced: Path, timeout: int) -> None:
    font_dir = r7_font_dir()
    if font_dir is None:
        raise RenderFailure("x2t", "недоступен каталог шрифтов Р7-Офис")
    params = Element("TaskQueueDataConvert")
    fields = {
        "m_sFileFrom": source.resolve(),
        "m_sFileTo": produced,
        "m_nFormatFrom": 65,  # DOCX
        "m_nFormatTo": 513,  # PDF
        "m_sFontDir": font_dir,
        "m_sAllFontsPath": font_dir / "AllFonts.js",
    }
    for key, value in fields.items():
        SubElement(params, key).text = str(value)
    config = produced.parent / "params.xml"
    ElementTree(params).write(config, encoding="utf-8", xml_declaration=True)
    _run_renderer([binary, str(config)], "x2t", [produced], timeout)
    pypdf = require("pypdf")
    try:
        if not pypdf.PdfReader(produced).pages:
            raise RenderFailure("x2t", "создан PDF без страниц")
    except (OSError, pypdf.errors.PyPdfError) as error:
        raise RenderFailure("x2t", "создан нечитаемый PDF", detail=str(error)) from error


def rasterize_pdf(binary: str, path: Path, out_dir: Path, size: int, timeout: int) -> list[Path]:
    """PDF -> PNG постранично: pypdf разбивает, sips растеризует."""
    pypdf = require("pypdf")
    reader = pypdf.PdfReader(str(path))
    artifacts: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="document-artifacts-pages-") as tmp:
        for index, page in enumerate(reader.pages, start=1):
            part = Path(tmp) / f"page-{index:02d}.pdf"
            single = pypdf.PdfWriter()
            single.add_page(page)
            with part.open("wb") as handle:
                single.write(handle)
            target = out_dir / f"{path.stem}.page-{index:02d}.png"
            command = [binary, "-s", "format", "png"]
            if size:
                command += ["--resampleWidth", str(size)]
            command += [str(part), "--out", str(target)]
            _run_renderer(command, "sips", [target], timeout)
            artifacts.append(target)
    return artifacts


def render_with_sips(binary: str, path: Path, out_dir: Path, size: int, timeout: int) -> list[Path]:
    return rasterize_pdf(binary, path, out_dir, size, timeout)


OCR_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"}


def tesseract_languages(binary: str, timeout: int) -> tuple[list[str], list[str]]:
    result = subprocess.run(
        [binary, "--list-langs"], capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode != 0:
        fail("NO_OCR_ENGINE", "tesseract не отвечает на --list-langs")
    languages = [
        line.strip()
        for line in result.stdout.splitlines()[1:]
        if line.strip() and not line.startswith(" ")
    ]
    return languages, [line.strip() for line in result.stderr.splitlines() if line.strip()]


def tesseract_page(binary: str, image: Path, languages: str, timeout: int) -> dict[str, Any]:
    result = subprocess.run(
        [binary, str(image), "stdout", "-l", languages, "--psm", "3", "tsv"],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()
        fail("OCR_FAILED", "tesseract не распознал страницу", detail=tail[-1] if tail else None)

    lines: list[str] = []
    confidences: list[float] = []
    current_key: tuple[str, ...] | None = None
    current_words: list[str] = []
    for row in result.stdout.splitlines()[1:]:
        columns = row.split("\t")
        if len(columns) < 12:
            continue
        key = (columns[1], columns[2], columns[3], columns[4])
        if key != current_key and current_words:
            lines.append(" ".join(current_words))
            current_words = []
        current_key = key
        word = "\t".join(columns[11:]).strip()
        if word:
            current_words.append(word)
        try:
            confidence = float(columns[10])
        except ValueError:
            confidence = -1.0
        if confidence >= 0:
            confidences.append(confidence)
    if current_words:
        lines.append(" ".join(current_words))
    text = "\n".join(lines)
    mean = round(sum(confidences) / len(confidences), 1) if confidences else None
    return {"text": text, "mean_confidence": mean}


def command_ocr(args: argparse.Namespace) -> int:
    path = Path(args.path)
    if not path.exists():
        fail("MISSING_ARTIFACT", "файл не найден", path=str(path))
    suffix = path.suffix.lower()
    if suffix not in OCR_IMAGE_SUFFIXES and suffix != ".pdf":
        fail(
            "OCR_NOT_APPLICABLE" if suffix.lstrip(".") in LIBRARIES_FOR else "UNSUPPORTED_FORMAT",
            "OCR поддержан для изображений и PDF; для офисных форматов используй inspect"
            " — в них текст уже цифровой",
            path=str(path),
        )

    provider = args.provider
    if provider == "auto":
        provider = "tesseract"
    binary = shutil.which("tesseract") if provider == "tesseract" else None
    if binary is None:
        fail(
            "NO_OCR_ENGINE",
            "tesseract не найден; установите его (brew install tesseract tesseract-lang)",
            provider=provider,
        )

    available, _ = tesseract_languages(binary, args.timeout)
    requested = [item for item in args.lang.split("+") if item]
    missing_languages = [item for item in requested if item not in available]
    if missing_languages:
        fail(
            "NO_OCR_LANGUAGE",
            f"нет языковых данных: {', '.join(missing_languages)}",
            requested=requested,
            available_sample=sorted(available)[:8],
        )

    work_dir = Path(tempfile.mkdtemp(prefix="document-artifacts-ocr-"))
    try:
        if suffix == ".pdf":
            sips = find_provider("sips")
            if sips is None:
                fail("NO_RENDERER", "для OCR PDF нужен sips, чтобы растеризовать страницы")
            images = rasterize_pdf(sips, path, work_dir, args.size, args.timeout)
        else:
            images = [path]

        pages = []
        for index, image in enumerate(images, start=1):
            page = tesseract_page(binary, image, "+".join(requested), args.timeout)
            page["page"] = index
            page["chars"] = len(page["text"])
            pages.append(page)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    full_text = "\n\n".join(
        f"--- страница {page['page']} ---\n{page['text']}" for page in pages if page["text"].strip()
    )
    payload: dict[str, Any] = {
        "ok": True,
        "path": str(path),
        "provider": provider,
        "languages": requested,
        "pages": [{k: v for k, v in page.items() if k != "text"} for page in pages],
        "text_chars": len(full_text),
    }
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(full_text + "\n", encoding="utf-8")
        payload["out"] = str(out_path)
    emit(payload)
    return 0


def render_with_provider(
    provider: str, binary: str, path: Path, out_dir: Path, size: int, timeout: int,
) -> tuple[list[Path], str]:
    if provider == "sips":
        artifacts = render_with_sips(binary, path, out_dir, size, timeout)
        return artifacts, f"постраничный PNG: {len(artifacts)} страниц(ы) через pypdf + sips"

    # Новая конвертация должна подтвердить собственный результат, даже если
    # артефакт с таким именем уже был создан предыдущим прогоном.
    with tempfile.TemporaryDirectory(prefix=".render-", dir=out_dir.resolve()) as tmp:
        working = Path(tmp)
        if provider == "qlmanage":
            produced = working / f"{path.name}.png"
            _run_renderer([binary, "-t", "-s", str(size), "-o", tmp, str(path)], provider, [produced], timeout)
            target = out_dir / f"{path.stem}.preview.png"
            note = "PNG первой страницы через Quick Look"
        else:
            target = out_dir / f"{path.stem}.pdf"
            produced = working / target.name
            if provider == "x2t":
                render_with_x2t(binary, path, produced, timeout)
            else:
                profile = (working / "libreoffice-profile").as_uri()
                _run_renderer(
                    [binary, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                     "--outdir", tmp, str(path.resolve())],
                    provider, [produced], timeout,
                )
            note = "полный PDF со всеми страницами"
        produced.replace(target)
    return [target], note


def command_render(args: argparse.Namespace) -> int:
    path = Path(args.path)
    file_format = detect_format(path)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.provider == "x2t" and file_format != "docx":
        fail("UNSUPPORTED_FORMAT", "x2t настроен для DOCX")
    if args.provider == "auto":
        providers = preferred_providers(file_format)
        if file_format != "docx":
            providers = providers[:1]
    else:
        providers = [args.provider]
    failures = []
    for provider in providers:
        binary = find_provider(provider)
        if binary is None:
            continue
        try:
            artifacts, note = render_with_provider(provider, binary, path, out_dir, args.size, args.timeout)
        except RenderFailure as error:
            failures.append(error.evidence)
            continue
        payload = {
            "ok": True,
            "path": str(path),
            "format": file_format,
            "provider": provider,
            "scope": PROVIDER_SCOPE[provider],
            "artifacts": [str(item) for item in artifacts],
            "note": note,
        }
        if failures:
            payload["attempts"] = failures
        emit(payload)
        return 0
    if failures:
        fail("RENDER_FAILED", **failures[-1], attempts=failures)
    fail("NO_RENDERER", "нет доступного рендерера для выбранного формата и провайдера")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Портативные QA-артефакты: docx, xlsx, pptx, pdf.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="структурная проверка артефакта")
    inspect_parser.add_argument("path")
    inspect_parser.set_defaults(handler=command_inspect)

    docx_parser = subparsers.add_parser("docx", help="markdown -> .docx")
    docx_parser.add_argument("input")
    docx_parser.add_argument("--out", required=True)
    docx_parser.add_argument("--title")
    docx_parser.set_defaults(handler=command_docx)

    xlsx_parser = subparsers.add_parser("xlsx", help="json/csv -> .xlsx")
    xlsx_parser.add_argument("input")
    xlsx_parser.add_argument("--out", required=True)
    xlsx_parser.add_argument("--sheet", default="Sheet1")
    xlsx_parser.set_defaults(handler=command_xlsx)

    scrub_parser = subparsers.add_parser("scrub", help="очистить метаданные артефакта")
    scrub_parser.add_argument("path")
    scrub_parser.add_argument("--out")
    scrub_parser.set_defaults(handler=command_scrub)

    render_parser = subparsers.add_parser("render", help="визуальный рендер артефакта")
    render_parser.add_argument("path")
    render_parser.add_argument("--out-dir", required=True)
    render_parser.add_argument("--provider", choices=("auto", *RENDER_PROVIDERS), default="auto")
    render_parser.add_argument("--size", type=int, default=1600)
    render_parser.add_argument("--timeout", type=int, default=120)
    render_parser.set_defaults(handler=command_render)

    ocr_parser = subparsers.add_parser("ocr", help="OCR изображения или PDF")
    ocr_parser.add_argument("path")
    ocr_parser.add_argument("--lang", default="rus+eng")
    ocr_parser.add_argument("--out")
    ocr_parser.add_argument("--provider", choices=("auto", "tesseract"), default="auto")
    ocr_parser.add_argument("--size", type=int, default=2000)
    ocr_parser.add_argument("--timeout", type=int, default=180)
    ocr_parser.set_defaults(handler=command_ocr)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except RenderFailure as error:
        fail("RENDER_FAILED", **error.evidence)


if __name__ == "__main__":
    raise SystemExit(main())
