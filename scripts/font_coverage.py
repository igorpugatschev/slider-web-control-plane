#!/usr/bin/env python3
"""Инвентаризация тестовых шрифтов: покрытие письменностей по cmap.

Отвечает на вопросы, которые нельзя решить по имени файла: какие шрифты
поддерживают кириллицу, какие только латиницу, какие не покрывают ни то, ни
другое (кандидаты на fallback-проверки).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, NoReturn

from fontTools.ttLib import TTFont


LATIN_RANGES = ((0x0041, 0x005A), (0x0061, 0x007A))
CYRILLIC_RANGES = ((0x0400, 0x04FF), (0x0500, 0x052F))
DIGIT_RANGES = ((0x0030, 0x0039),)


def emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def fail(kind: str, message: str, **extra: Any) -> NoReturn:
    emit({"ok": False, "typed_gap": kind, "message": message, **extra})
    raise SystemExit(2)


def covers(codepoints: set[int], ranges: tuple[tuple[int, int], ...]) -> bool:
    for start, end in ranges:
        if any(start <= point <= end for point in codepoints):
            return True
    return False


def classify(latin: bool, cyrillic: bool) -> str:
    if latin and cyrillic:
        return "latin+cyrillic"
    if cyrillic:
        return "cyrillic-only"
    if latin:
        return "latin-only"
    return "no-latin-no-cyrillic"


def inspect_font(path: Path) -> dict[str, Any]:
    try:
        font = TTFont(str(path), lazy=True, fontNumber=0)
    except Exception as exc:  # noqa: BLE001 - нужен typed gap
        return {"file": path.name, "status": "UNREADABLE", "typed_gap": "FONT_UNREADABLE",
                "detail": f"{type(exc).__name__}: {str(exc)[:80]}"}
    try:
        codepoints: set[int] = set()
        for table in font["cmap"].tables:
            codepoints.update(table.cmap.keys())
        name_table = font["name"] if "name" in font else None
        family = None
        subfamily = None
        if name_table is not None:
            for record in name_table.names:
                if record.nameID == 1 and family is None:
                    family = record.toUnicode()
                if record.nameID == 2 and subfamily is None:
                    subfamily = record.toUnicode()
        latin = covers(codepoints, LATIN_RANGES)
        cyrillic = covers(codepoints, CYRILLIC_RANGES)
        return {
            "file": path.name,
            "status": "OK",
            "format": "otf" if path.suffix.lower() == ".otf" else "ttf",
            "family": family,
            "subfamily": subfamily,
            "glyphs": len(codepoints),
            "digits": covers(codepoints, DIGIT_RANGES),
            "latin": latin,
            "cyrillic": cyrillic,
            "coverage": classify(latin, cyrillic),
        }
    finally:
        font.close()


def summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [item for item in items if item["status"] == "OK"]
    by_coverage: dict[str, int] = {}
    for item in ok:
        by_coverage[item["coverage"]] = by_coverage.get(item["coverage"], 0) + 1
    families = sorted({str(item["family"]) for item in ok if item.get("family")})
    return {
        "files_total": len(items),
        "files_readable": len(ok),
        "files_unreadable": len(items) - len(ok),
        "coverage": by_coverage,
        "families": families,
        "cyrillic_files": [item["file"] for item in ok if item["cyrillic"]],
        "no_cyrillic_files": [item["file"] for item in ok if not item["cyrillic"]],
        "no_latin_no_cyrillic": [item["file"] for item in ok if item["coverage"] == "no-latin-no-cyrillic"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Покрытие тестовых шрифтов.")
    parser.add_argument("directory", help="каталог с .ttf/.otf")
    parser.add_argument("--json-out")
    args = parser.parse_args(argv)

    directory = Path(args.directory)
    if not directory.is_dir():
        fail("NO_DIRECTORY", f"каталог не найден: {directory}")
    files = sorted(
        [path for path in directory.iterdir() if path.suffix.lower() in {".ttf", ".otf"}]
    )
    if not files:
        fail("NO_FONTS", f"в {directory} нет .ttf/.otf")

    items = [inspect_font(path) for path in files]
    report = {"ok": True, "directory": str(directory), "summary": summarize(items), "fonts": items}
    if args.json_out:
        target = Path(args.json_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["json_out"] = str(target)
    emit(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
