#!/usr/bin/env python3
"""Проверить файлы legacy-пакета перед импортом; исходный пакет не изменяется."""

import argparse
import hashlib
import json
from pathlib import Path

from slider_context_client import Client
from slider_context_store import encode
from slider_context_projection import bitrix_content


def inspect_bundle(manifest_path, source_root):
    manifest_path = Path(manifest_path).resolve()
    source_root = Path(source_root).resolve()
    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("sources"), list):
        raise ValueError("Нужен manifest schema_version=1 со списком sources")
    sources = []
    for source in manifest["sources"]:
        entry = {"source": source, "gaps": []}
        path = source.get("path")
        if not isinstance(path, str) or not path:
            entry["gaps"].append("ARTIFACT_PATH_UNKNOWN")
        else:
            candidate = Path(path)
            candidate = (candidate if candidate.is_absolute() else source_root / candidate).resolve()
            if not candidate.is_relative_to(source_root):
                entry["gaps"].append("ARTIFACT_OUTSIDE_SOURCE_ROOT")
            else:
                try:
                    content = candidate.read_bytes()
                except FileNotFoundError:
                    entry["gaps"].append("ARTIFACT_MISSING")
                else:
                    digest = hashlib.sha256(content).hexdigest()
                    entry.update(relative_path=str(candidate.relative_to(source_root)),
                                 actual_sha256=digest, size_bytes=len(content))
                    if not source.get("sha256"):
                        entry["gaps"].append("LEGACY_HASH_UNKNOWN")
                    elif source["sha256"] != digest:
                        entry["gaps"].append("ARTIFACT_HASH_MISMATCH")
        sources.append(entry)
    return {"status": "GAPS" if any(s["gaps"] for s in sources) else "VERIFIED_FILES",
             "manifest_sha256": hashlib.sha256(raw).hexdigest(),
            "task_id": manifest.get("task_id"), "task_url": manifest.get("task_url"), "sources": sources,
            "legacy_gaps": manifest.get("gaps", []), "imported": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--identities", type=Path,
                        help="JSON: source.id → проверенный канонический item_id")
    parser.add_argument("--home", type=Path)
    parser.add_argument("--plan-identities", action="store_true",
                        help="Вывести идентичность, доказанную URL и проверенной карточкой")
    parser.add_argument("--reader-projection", action="store_true",
                        help="Переносить только безопасные поля известных reader-форматов")
    parser.add_argument("--retain-unresolved", action="store_true",
                        help="Не импортировать неизвестный источник; сохранить пробел в наблюдении")
    args = parser.parse_args()
    result = inspect_bundle(args.manifest, args.source_root)
    if args.plan_identities:
        if args.apply:
            parser.error("--plan-identities не совмещается с --apply")
        result["identity_plan"] = plan_identities(result, args.source_root)
    if args.apply:
        if not args.identities:
            parser.error("--apply требует --identities с проверенной идентичностью источников")
        identities = json.loads(args.identities.read_text(encoding="utf-8"))
        request = prepare_import(result, args.source_root, identities,
                                 reader_projection=args.reader_projection,
                                 retain_unresolved=args.retain_unresolved)
        result["receipt"] = Client(args.home).send(request)
        result["imported"] = True
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "VERIFIED_FILES" else 2


def plan_identities(report, source_root):
    """Нельзя выводить file_key из одного лишь Figma node_id."""
    from bitrix_readonly_intake import parse_task_url
    from context_fetch import figma_targets
    from linked_context import parse_yandex_wiki_url, yandex_wiki_slug
    from urllib.parse import urlsplit

    target = parse_task_url(report["task_url"])
    url = target.canonical_url
    if str(target.task_id) != str(report["task_id"]):
        raise ValueError("TASK_IDENTITY_MISMATCH")
    host = urlsplit(url).hostname
    bitrix_id = f"bitrix:{host}:task:{report['task_id']}"
    targets, identities, evidence, unresolved = [], {}, {}, []
    for entry in report["sources"]:
        if entry["source"].get("kind") == "BITRIX_CARD" and not entry["gaps"]:
            raw = (Path(source_root) / entry["relative_path"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry["actual_sha256"]:
                raise ValueError("ARTIFACT_CHANGED_DURING_IMPORT")
            card = json.loads(raw)
            card = card.get("context", card)
            if str(card.get("task_id")) != str(report["task_id"]):
                raise ValueError("TASK_IDENTITY_MISMATCH")
            targets = [entry for entry in figma_targets(card, [])
                       if urlsplit(entry["url"]).scheme == "https"
                       and urlsplit(entry["url"]).netloc in {"figma.com", "www.figma.com"}]
    for entry in report["sources"]:
        source = entry["source"]
        key, kind = source.get("id"), source.get("kind")
        if kind in {"BITRIX_CARD", "BITRIX_CHAT"}:
            identities[key] = bitrix_id
            evidence[key] = {"rule": "manifest-task-url", "task_url": url}
        elif kind == "YANDEX_WIKI_REQUIREMENT" and source.get("url"):
            target = parse_yandex_wiki_url(source["url"])
            identities[key] = f"wiki:{target.host}:{yandex_wiki_slug(target.canonical_url)}"
            evidence[key] = {"rule": "source-url", "url": target.canonical_url}
        elif kind == "FIGMA_DESIGN":
            matches = {t["source_id"] for t in targets if key in
                       {t["source_id"], "figma:" + t["node_id"]}}
            if len(matches) == 1:
                identities[key] = matches.pop()
                evidence[key] = {"rule": "verified-card-link"}
            else:
                unresolved.append({"source_id": key, "gap": "SOURCE_IDENTITY_UNKNOWN"})
        else:
            unresolved.append({"source_id": key, "gap": "SOURCE_IDENTITY_UNKNOWN"})
    return {"identities": identities, "evidence": evidence, "unresolved": unresolved}


def prepare_import(report, source_root, identities, *, reader_projection=False, retain_unresolved=False):
    """Перенести текст и пробелы, не угадывая общую идентичность источника."""
    task_id = str(report["task_id"])
    if not task_id.isdigit() or not isinstance(identities, dict):
        raise ValueError("Нужны числовой task_id и словарь identities")
    root = Path(source_root).resolve()
    records = []
    for entry in report["sources"]:
        source = entry["source"]
        item_id = identities.get(source.get("id"))
        if not isinstance(item_id, str) or not item_id.strip():
            if not retain_unresolved:
                raise ValueError("SOURCE_IDENTITY_UNKNOWN: заполните identities до импорта")
            entry["gaps"] = sorted(set(entry["gaps"] + ["SOURCE_IDENTITY_UNKNOWN"]))
            report["status"] = "GAPS"
            continue
        # Пробелы сохраняются в отдельном наблюдении, а не становятся контентом источника.
        if not entry["gaps"]:
            path = (root / entry["relative_path"]).resolve()
            if not path.is_relative_to(root):
                raise ValueError("ARTIFACT_OUTSIDE_SOURCE_ROOT")
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != entry["actual_sha256"]:
                raise ValueError("ARTIFACT_CHANGED_DURING_IMPORT")
            text = raw.decode("utf-8")
            content = {"text": text}
            projected = reader_projection or source.get("kind") in {
                "BITRIX_CARD", "BITRIX_CHAT", "YANDEX_WIKI_REQUIREMENT", "FIGMA_DESIGN"}
            if projected:
                data = json.loads(text)
                kind = source.get("kind")
                if kind in {"BITRIX_CARD", "BITRIX_CHAT"}:
                    data = data.get("context", data)
                    if str(data["task_id"]) != task_id:
                        raise ValueError("TASK_IDENTITY_MISMATCH")
                    content = bitrix_content(data)
                elif kind == "YANDEX_WIKI_REQUIREMENT":
                    data = data["linked_context"]
                    content = {key: data[key] for key in ("url", "title", "body")}
                else:
                    # Старый ledger ограничен числом узлов и не заменяет raw document.
                    entry["gaps"] = sorted(set(entry["gaps"] + ["LEGACY_PROJECTION_INCOMPLETE"]))
                    report["status"] = "GAPS"
                    continue
            records.append({"item_id": item_id, "content": content,
                             "provenance": {"legacy_manifest": report["manifest_sha256"],
                                            "source": source,
                                             "projection": "reader-v1" if projected else "raw-text"}})
    records.append({
        "item_id": "legacy-observation:" + report["manifest_sha256"],
        "content": report,
        "provenance": {"kind": "LEGACY_IMPORT", "identities": identities},
    })
    args = {"scope_id": "task:slider-ai:" + task_id, "records": records}
    digest = hashlib.sha256(encode(args).encode()).hexdigest()
    return {"operation_id": "legacy-import:" + digest, "session_id": "legacy-import",
            "action": "import_records", "args": args}


if __name__ == "__main__":
    raise SystemExit(main())
