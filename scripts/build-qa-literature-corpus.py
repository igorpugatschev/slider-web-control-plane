#!/usr/bin/env python3
"""Строит локальный постраничный корпус QA-литературы."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader


@dataclass(frozen=True)
class Source:
    source_id: str
    filename: str
    title: str


SOURCES = (
    Source("SRC-KANER-FALK-NGUYEN", "_TESTIROVANRIE_PO_Kaner_2001.pdf", "Testing Computer Software"),
    Source("SRC-GOOGLE-TESTS", "Как тестируют в Google-How Google Tests Software_Дж. Уиттакер, Дж. Арбон, Дж. Каролло James A. Whittaker, Jason Arbon, Jeff Carollo-2014.pdf", "How Google Tests Software"),
    Source("SRC-KHORIKOV-UNIT-TESTING", "Принципы юнит-тестирования (Владимир Хориков).pdf", "Принципы юнит-тестирования"),
    Source("SRC-KULIKOV-LEGACY", "Тестирование_программного_обеспечения_Святослав_Куликов.pdf", "Тестирование программного обеспечения"),
    Source("SRC-MOHAN-FULL-STACK-TESTING", "Fulstek_testirovanie.pdf", "Фулстек-тестирование"),
    Source("SRC-COPELAND", "Kopland_A-Practitioner-s-Guide-to-Software-Test-Design_RuLit_Me_668733.pdf", "A Practitioner's Guide to Software Test Design"),
    Source("SRC-JAIN-API-2022", "Learn API Testing.pdf", "Learn API Testing"),
    Source("SRC-TANG-FRONTEND-2025", "Practical Front-End Testing.pdf", "Practical Front-End Testing"),
    Source("SRC-OKKEN-PYTEST", "Python_Testing_with_pytest_Simple_Rapid_Effective_and_Scalable.pdf", "Python Testing with pytest"),
    Source("SRC-KULIKOV-327", "Software Testing - Base Course (Svyatoslav Kulikov) - 3rd edition - RU.pdf", "Тестирование программного обеспечения. Базовый курс"),
    Source("SRC-SAMBAMURTHY-AUTOMATION", "Test Automation Engineering Handbook.pdf", "Test Automation Engineering Handbook"),
    Source("SRC-SAVIN", "testirovanie_dot-com.pdf", "Тестирование Дот Ком"),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_page(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


def yaml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def build(source_dir: Path, output_dir: Path) -> dict[str, object]:
    missing = [source.filename for source in SOURCES if not (source_dir / source.filename).is_file()]
    if missing:
        raise SystemExit("Отсутствуют PDF:\n- " + "\n- ".join(missing))

    staging = output_dir.with_name(f"{output_dir.name}.staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    manifest_sources = []

    for source in SOURCES:
        pdf_path = source_dir / source.filename
        pdf_sha = sha256(pdf_path)
        reader = PdfReader(pdf_path)
        source_root = staging / source.source_id
        source_root.mkdir(parents=True)
        pages_with_text = 0
        extracted_characters = 0
        page_documents = []

        for page_number, page in enumerate(reader.pages, start=1):
            page_text = normalize_page(page.extract_text() or "")
            pages_with_text += bool(page_text)
            extracted_characters += len(page_text)
            body = page_text or "[Страница не содержит извлекаемого текстового слоя.]"
            page_documents.append(f"## PDF-страница {page_number}\n\n{body}\n")

        document = (
            "---\n"
            f"source_id: {source.source_id}\n"
            f"title: {yaml_string(source.title)}\n"
            f"pdf_filename: {yaml_string(source.filename)}\n"
            f"pdf_sha256: {pdf_sha}\n"
            f"pdf_pages_total: {len(reader.pages)}\n"
            "knowledge_role: methodology-source\n"
            "product_oracle: false\n"
            "---\n\n"
            f"# {source.title}\n\n"
            + "\n".join(page_documents)
        )
        (source_root / "fulltext.md").write_text(document, encoding="utf-8")

        source_metadata = {
            "source_id": source.source_id,
            "title": source.title,
            "pdf_filename": source.filename,
            "pdf_sha256": pdf_sha,
            "pages_total": len(reader.pages),
            "pages_with_text": pages_with_text,
            "extracted_characters": extracted_characters,
        }
        (source_root / "source.json").write_text(
            json.dumps(source_metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        manifest_sources.append(source_metadata)

    manifest = {
        "schema_version": 1,
        "knowledge_role": "methodology-source",
        "product_oracle": False,
        "copyright_policy": "local-private-fulltext; tracked artifacts contain metadata and own paraphrase only",
        "sources": manifest_sources,
        "totals": {
            "sources": len(manifest_sources),
            "pages": sum(item["pages_total"] for item in manifest_sources),
            "pages_with_text": sum(item["pages_with_text"] for item in manifest_sources),
            "extracted_characters": sum(item["extracted_characters"] for item in manifest_sources),
        },
    }
    (staging / "corpus-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if output_dir.exists():
        shutil.rmtree(output_dir)
    staging.rename(output_dir)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", type=Path, default=Path.home() / "Downloads")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / ".local-knowledge" / "qa-literature",
    )
    args = parser.parse_args()
    manifest = build(args.source_dir.expanduser().resolve(), args.output_dir.expanduser().resolve())
    totals = manifest["totals"]
    print(
        "QA LITERATURE CORPUS PASS: "
        f"sources={totals['sources']} pages={totals['pages']} "
        f"pages_with_text={totals['pages_with_text']} characters={totals['extracted_characters']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
