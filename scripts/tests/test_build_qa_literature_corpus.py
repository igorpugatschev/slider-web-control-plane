from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from pypdf import PdfWriter


SCRIPT = Path(__file__).parents[1] / "build-qa-literature-corpus.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_qa_literature_corpus", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_preserves_every_pdf_page_and_manifest(monkeypatch, tmp_path):
    module = load_module()
    source_dir = tmp_path / "sources"
    source_dir.mkdir()
    pdf_path = source_dir / "sample.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    with pdf_path.open("wb") as stream:
        writer.write(stream)

    monkeypatch.setattr(module, "SOURCES", (module.Source("SRC-SAMPLE", "sample.pdf", "Sample"),))
    output = tmp_path / "corpus"
    manifest = module.build(source_dir, output)

    fulltext = (output / "SRC-SAMPLE" / "fulltext.md").read_text(encoding="utf-8")
    assert fulltext.count("## PDF-страница ") == 2
    assert fulltext.count("[Страница не содержит извлекаемого текстового слоя.]") == 2
    assert manifest["totals"] == {"sources": 1, "pages": 2, "pages_with_text": 0, "extracted_characters": 0}
