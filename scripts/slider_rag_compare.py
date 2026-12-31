"""Ретроспектива B/C/D на одном diff. Не участвует в зачётной медиане."""

import argparse
import json
import time

import slider_rag as rag
import slider_rag_affected as affected
import slider_rag_explore as explore
import slider_rag_impact as impact
import slider_rag_scip as scip


def summary(page):
    return dict(records=page["total"], shown=len(page["items"]), chars=len(explore.encode(page)),
                omitted=page["omitted"], gaps=page["gaps"],
                first_kinds=sorted({item["kind"] for item in page["items"]}))


def compare(editor, base, head, topic, with_scip):
    started = time.monotonic()
    args = dict(base=base, head=head, topic=topic, mode="DEEP")
    explore.validate(args, affected.FIELDS, ["base", "head", "topic"])
    result = impact.run(None, [base, head], editor, topic=topic)
    if not result.get("versions"):
        return dict(status="BLOCKED", gaps=result["gaps"])
    versions = result["versions"]
    base, head = versions["base"], versions[impact.EDITOR]
    report = dict(status="RETROSPECTIVE_ONLY", versions=versions, eligible=False,
                  B=dict(chars=len(explore.encode(result)), chains=len(result["chains"]),
                         topic_candidates=len(result.get("topic_candidates", [])),
                         paths=len(result["product_paths"]), gaps=result["gaps"],
                         elapsed_ms=round((time.monotonic()-started)*1000)))
    gaps = set(result["gaps"]) | {"CANDIDATES_ONLY"}
    affected.local_test_gap(versions, gaps)
    changes = affected.inventory(editor, base, head, gaps)
    rows = affected.rank(result, changes, gaps)
    rows.extend(affected.related_units(editor, head, changes))
    report["C"] = summary(affected.render(args, versions, rows, changes, gaps, started))
    report["C"]["units"] = sum(r["kind"] == "unit_candidate" for r in rows)
    report["C"]["changes"] = len(changes)
    report["D"] = dict(status="NOT_RUN")
    if with_scip:
        try:
            index = scip.build(impact.EDITOR, editor, head, publish=False)
            links = [dict(kind="scip_reference", repository=impact.EDITOR,
                          confidence="COMPILER_VERIFIED", **r) for r in index.pop("links")]
            gaps.add("SCIP_PARTIAL_SCOPE")
            extra = scip.select(links, gaps, changes=changes)
            report["D"] = dict(summary(affected.render(args, versions, rows + extra, changes, gaps, started)),
                               index=index, references=len(extra),
                               external_files=len({r["source"]["path"] for r in extra} - changes.keys()))
        except rag.ERRORS as error:
            report["D"] = dict(status="BLOCKED", reason="MEMORY_LIMIT" if str(error) == "MEMORY_LIMIT"
                               else "SCIP_UNAVAILABLE")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--topic", required=True)
    parser.add_argument("--scip", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(compare(impact.ROOT.parent / impact.EDITOR, args.base, args.head,
                                 args.topic, args.scip), ensure_ascii=False))
    except rag.ERRORS:
        parser.exit(1, "SOURCE_UNAVAILABLE\n")
