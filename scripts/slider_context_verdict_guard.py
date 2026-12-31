"""Проверка оснований PASS по закреплённым источникам QA-этапа."""

import json
import re
from pathlib import Path

from slider_context_store import Conflict
from slider_context_blobs import verified_blob
from slider_context_pytest import test_reference
from slider_context_figma_guard import scoped_decision


UI_PROFILES = {"chrome", "yandex", "edge", "firefox"}

VISUAL_FIELDS = (
    "absoluteBoundingBox", "relativeTransform", "size", "fills", "strokes",
    "strokeWeight", "cornerRadius", "rectangleCornerRadii", "opacity", "effects",
    "clipsContent", "layoutMode", "itemSpacing", "paddingLeft", "paddingRight",
    "paddingTop", "paddingBottom", "style", "characters", "visible",
)

AC_TABLE_ROW = re.compile(
    r"(?im)\[tr\]\s*\[td\]\s*(?:\[b\]\s*)?(AC[1-9][0-9]*)\s*(?:\[/b\]\s*)?\[/td\]"
    r"|<tr\b[^>]*>\s*<t[dh]\b[^>]*>\s*(?:<(?:b|strong)>\s*)?(AC[1-9][0-9]*)\s*(?:</(?:b|strong)>\s*)?</t[dh]>"
    r"|^[ \t]*\|[ \t]*(?:\*\*|\x60)?(AC[1-9][0-9]*)(?:\*\*|\x60)?[ \t]*\|"
)
PYTEST_NODE = re.compile(r"tests/[A-Za-z0-9_./-]+\.py::(?:[A-Za-z_]\w*::)?test_\w+(?:\[[^\r\n]+\])?")


def _content(db, revision):
    row = db.execute("SELECT c.body FROM revisions r JOIN contents c ON c.hash=r.content_hash "
                     "WHERE r.id=?", (revision,)).fetchone()
    if row is None:
        raise Conflict("VERDICT_SOURCE_MISSING")
    return json.loads(row[0])


def _candidate_identity(candidate):
    return candidate.get("frontend_sha") or candidate.get("source_sha"), candidate.get("backend_sha")


def _test_ledger(db, run, revision, candidate, require_pinned):
    row = db.execute(
        "SELECT c.body FROM revisions r JOIN contents c ON c.hash=r.content_hash "
        "WHERE r.id=? AND json_extract(r.provenance,'$.run_id')=? AND "
        "json_extract(r.provenance,'$.channel')='qa-output'",
        (revision, run["id"]),
    ).fetchone()
    if (row is None or require_pinned and not db.execute(
            "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
            (run["snapshot_id"], revision)).fetchone()):
        raise Conflict("VERDICT_ACCEPTANCE_RESULT_NOT_BOUND")
    result = json.loads(row[0])
    obligation = "smoke" if run["phase"] == "stage-regression" else "results"
    if result.get("kind") != "qa-output" or result.get("obligation") != obligation:
        raise Conflict("VERDICT_ACCEPTANCE_RESULT_NOT_BOUND")
    payload = result.get("payload", {})
    if _candidate_identity(payload.get("candidate", {})) != _candidate_identity(candidate):
        raise Conflict("VERDICT_ACCEPTANCE_CANDIDATE_MISMATCH")
    artifacts = [item["sha256"] for item in payload.get("artifacts", []) if item.get("kind") == "test-results"]
    if len(artifacts) != 1 or not db.execute(
            "SELECT 1 FROM revision_blobs WHERE revision_id=? AND blob_hash=?", (revision, artifacts[0])).fetchone():
        raise Conflict("VERDICT_ACCEPTANCE_LEDGER_NOT_BOUND")
    home = Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
    try:
        receipt = verified_blob(home, artifacts[0])
        report = json.loads((home / receipt["path"]).read_text(encoding="utf-8"))
        finished = report["finished"] is True and report["gap"] is None and report["schema_version"] == 1
        finalized = any(isinstance(value, dict) and value.get("state") == "FINISHED"
                        and value.get("finished") is True and value.get("execution_id") == report["execution_id"]
                        for value in payload.get("observations", []))
        if (finished and finalized and isinstance(report["events"], list)
                and all(isinstance(event, dict) for event in report["events"])):
            return report["events"]
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Conflict("VERDICT_ACCEPTANCE_LEDGER_INVALID") from error
    raise Conflict("VERDICT_ACCEPTANCE_LEDGER_INCOMPLETE")


def _check_node(events, nodeid, browser):
    test = test_reference(nodeid)
    browser_events = [event for event in events if event.get("browser", "pytest") == browser]
    terminal = [event.get("exitstatus") for event in browser_events if event.get("kind") == "finished"]
    if terminal not in ([0], [1]):
        raise Conflict("VERDICT_ACCEPTANCE_TEST_NOT_PASSED")
    exact = [event for event in browser_events if event.get("test_id") == test["test_id"]
             and event.get("test") == test["test"]]
    phases = [event.get("when") for event in exact if event.get("kind") == "report"]
    if phases != ["setup", "call", "teardown"] or not any(event.get("kind") == "collected" for event in exact):
        raise Conflict("VERDICT_ACCEPTANCE_TEST_NOT_PASSED")
    if any(event.get("outcome") != "passed" or event.get("expected_failure")
           for event in exact if event.get("kind") == "report"):
        raise Conflict("VERDICT_ACCEPTANCE_TEST_NOT_PASSED")


def _inapplicable_profiles(db, run, revision, criterion, check, payload):
    excluded = check.get("not_applicable", {})
    if (not isinstance(excluded, dict) or not set(excluded) < UI_PROFILES
            or excluded and not check["nodeid"].startswith("tests/ui/")):
        raise Conflict("VERDICT_PROFILE_SCOPE_INVALID")
    for profile, proof in excluded.items():
        if not isinstance(proof, dict):
            raise Conflict("VERDICT_PROFILE_SCOPE_INVALID")
        decision = scoped_decision(db, run, proof.get("decision_revision_id"), "PROFILE_APPLICABILITY",
                                   source_revision_id=revision, criterion=criterion, profile=profile,
                                   nodeid=check["nodeid"])
        capability = decision.get("capability")
        result_id, digest = proof.get("result_revision_id"), proof.get("evidence_sha256")
        if (not isinstance(capability, str) or not capability.strip() or type(result_id) is not int
                or not isinstance(digest, str) or not re.fullmatch("[a-f0-9]{64}", digest)
                or not db.execute(
                    "SELECT 1 FROM revisions r JOIN snapshot_items s ON s.revision_id=r.id "
                    "JOIN revision_blobs b ON b.revision_id=r.id WHERE s.snapshot_id=? AND r.id=? "
                    "AND b.blob_hash=? AND json_extract(r.provenance,'$.run_id')=? "
                    "AND json_extract(r.provenance,'$.channel')='qa-output'",
                    (run["snapshot_id"], result_id, digest, run["id"])).fetchone()):
            raise Conflict("VERDICT_PROFILE_EVIDENCE_REQUIRED")
        result = _content(db, result_id)
        runtime = result.get("payload", {})
        fact = dict(profile=profile, capability=capability, available=False, evidence_sha256=digest)
        if (result.get("obligation") != "results" or runtime.get("channel") not in {"ui", "e2e"}
                or runtime.get("status") not in {"OBSERVED", "PASS"}
                or runtime.get("candidate") != payload["candidate"]
                or runtime.get("environment") != payload["environment"]
                or not any(isinstance(obs, dict) and obs == fact and obs["available"] is False
                           for obs in runtime.get("observations", []))):
            raise Conflict("VERDICT_PROFILE_EVIDENCE_REQUIRED")
    return set(excluded)


def _acceptance_review(db, run, revision, source, payload, require_pinned):
    required = {next(part for part in match.groups() if part).upper()
                for match in AC_TABLE_ROW.finditer(source.get("description") or "")}
    if not required:
        return
    review = payload.get("acceptance_review")
    if (not isinstance(review, dict) or type(review.get("source_revision_id")) is not int
            or review["source_revision_id"] != revision):
        raise Conflict("VERDICT_ACCEPTANCE_SOURCE_NOT_BOUND")
    criteria = review.get("criteria")
    if not isinstance(criteria, dict) or set(criteria) != required:
        raise Conflict("VERDICT_ACCEPTANCE_MATRIX_INCOMPLETE")
    ledgers = {}
    for criterion, row in criteria.items():
        if (not isinstance(row, dict) or not isinstance(row.get("oracle"), str) or not row["oracle"].strip()
                or not isinstance(row.get("checks"), list) or not row["checks"]):
            raise Conflict("VERDICT_ACCEPTANCE_ORACLE_OR_TEST_MISSING")
        for check in row["checks"]:
            nodeid = check.get("nodeid") if isinstance(check, dict) else None
            if not isinstance(nodeid, str) or not PYTEST_NODE.fullmatch(nodeid) or ".." in nodeid.split("::", 1)[0]:
                raise Conflict("VERDICT_ACCEPTANCE_ORACLE_OR_TEST_MISSING")
            results = check.get("results")
            expected = UI_PROFILES if nodeid.startswith("tests/ui/") else {"pytest"}
            expected = expected - _inapplicable_profiles(db, run, revision, criterion, check, payload)
            if (not isinstance(results, dict) or set(results) != expected
                    or any(type(result) is not int or result <= 0 for result in results.values())):
                raise Conflict("VERDICT_ACCEPTANCE_RESULTS_INCOMPLETE")
            for browser, result in results.items():
                if result not in ledgers:
                    ledgers[result] = _test_ledger(db, run, result, payload["candidate"], require_pinned)
                _check_node(ledgers[result], nodeid, browser)


def _nodes(document):
    stack, result = [document], {}
    while stack:
        node = stack.pop()
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or node["id"] in result:
            raise Conflict("VERDICT_FIGMA_TREE_INVALID")
        result[node["id"]] = node
        children = node.get("children", [])
        if not isinstance(children, list):
            raise Conflict("VERDICT_FIGMA_TREE_INVALID")
        stack.extend(children)
    return result


def _review_scope(nodes, review):
    """Выбранные поддеревья проверяются полностью; остальной документ исключается явно."""
    scope = review.get("scope")
    if scope is None:
        return nodes
    if not isinstance(scope, dict):
        raise Conflict("VERDICT_FIGMA_SCOPE_INVALID")
    roots = scope.get("root_node_ids")
    reason = scope.get("excluded_reason")
    if (not isinstance(roots, list) or not roots
            or any(not isinstance(node_id, str) or node_id not in nodes for node_id in roots)
            or len(set(roots)) != len(roots)
            or not isinstance(reason, str) or not reason.strip()):
        raise Conflict("VERDICT_FIGMA_SCOPE_INVALID")
    selected = {}
    for node_id in roots:
        selected.update(_nodes(nodes[node_id]))
    return selected


def _position_accepted(db, run, revision, node_id, expected, item):
    decision = scoped_decision(db, run, item.get("decision_revision_id"), "POSITION_TOLERANCE",
                               source_revision_id=revision, node_id=node_id)
    limit, actual = decision.get("max_px"), item.get("actual")
    if (type(limit) not in (int, float) or not 0 < limit < float("inf")
            or not isinstance(actual, dict) or not isinstance(expected, dict)
            or actual.keys() != expected.keys() or not {"x", "y", "width", "height"} <= actual.keys()):
        return False
    for key, value in expected.items():
        if type(value) not in (int, float) or type(actual[key]) not in (int, float):
            return False
        if not abs(actual[key] - value) <= (limit if key in {"x", "y"} else 0):
            return False
    return True


def _visual_review(db, run, revision, source, review, artifacts):
    document = source.get("document") or (source.get("artifacts") or {}).get("file-document.json") or {}
    digest = document.get("sha256") if isinstance(document, dict) else None
    if not isinstance(review, dict) or review.get("document_sha256") != digest:
        raise Conflict("VERDICT_FIGMA_DOCUMENT_NOT_BOUND")
    if not db.execute("SELECT 1 FROM revision_blobs WHERE revision_id=? AND blob_hash=?", (revision, digest)).fetchone():
        raise Conflict("VERDICT_FIGMA_DOCUMENT_NOT_BOUND")
    db_path = db.execute("PRAGMA database_list").fetchone()[2]
    try:
        home = Path(db_path).parent
        receipt = verified_blob(home, digest)
        tree = json.loads((home / receipt["path"]).read_text(encoding="utf-8"))
        nodes = _nodes(tree.get("document", tree) if isinstance(tree, dict) else tree)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise Conflict("VERDICT_FIGMA_DOCUMENT_UNAVAILABLE") from error
    if not isinstance(review.get("frame_version"), str) or not review["frame_version"].strip():
        raise Conflict("VERDICT_FIGMA_BASELINE_UNKNOWN")
    nodes = _review_scope(nodes, review)
    if "target_decision_id" in review:
        decision = scoped_decision(db, run, review["target_decision_id"], "DESIGN_TARGET",
                                   target_revision_id=revision)
        if "instance_id" in decision:
            instance = decision["instance_id"]
            if (not isinstance(instance, str) or nodes.get(instance, {}).get("type") != "INSTANCE"
                    or review.get("mode") == "text-retest"):
                raise Conflict("VERDICT_FIGMA_INSTANCE_REQUIRED")
    rows = review.get("nodes")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise Conflict("VERDICT_FIGMA_MATRIX_INCOMPLETE")
    by_id = {row.get("node_id"): row for row in rows if isinstance(row.get("node_id"), str)}
    if len(by_id) != len(rows) or set(by_id) != set(nodes):
        raise Conflict("VERDICT_FIGMA_MATRIX_INCOMPLETE")
    for node_id, node in nodes.items():
        row = by_id[node_id]
        properties = row.get("properties")
        required = set(VISUAL_FIELDS)
        if review.get("mode") == "text-retest":
            if (node.get("type") != "TEXT" or not isinstance(node.get("characters"), str)
                    or not node["characters"].strip()):
                raise Conflict("VERDICT_FIGMA_SCOPE_INVALID")
            required = {"characters"}
        if not isinstance(properties, dict) or set(properties) != required:
            raise Conflict("VERDICT_FIGMA_PROPERTIES_INCOMPLETE")
        for name, expected in ((name, node.get(name)) for name in required):
            item = properties[name]
            if not isinstance(item, dict) or "expected" not in item or item["expected"] != expected:
                raise Conflict("VERDICT_FIGMA_EXPECTED_MISMATCH")
            if item.get("status") == "NOT_APPLICABLE":
                if name in node or not isinstance(item.get("reason"), str) or not item["reason"].strip():
                    raise Conflict("VERDICT_FIGMA_PROPERTY_UNCLASSIFIED")
            elif item.get("status") in {"MATCH", "WITHIN_TOLERANCE"}:
                if (name not in node or "actual" not in item or not isinstance(row.get("runtime_target"), str)
                        or not row["runtime_target"].strip()
                        or item.get("evidence_sha256") not in artifacts):
                    raise Conflict("VERDICT_FIGMA_RUNTIME_NOT_BOUND")
                if item["status"] == "WITHIN_TOLERANCE":
                    if name != "absoluteBoundingBox" or not _position_accepted(
                            db, run, revision, node_id, expected, item):
                        raise Conflict("VERDICT_FIGMA_POSITION_OUT_OF_SCOPE")
                elif item["actual"] != expected:
                    raise Conflict("VERDICT_FIGMA_RUNTIME_NOT_BOUND")
            else:
                raise Conflict("VERDICT_FIGMA_PROPERTY_UNCLASSIFIED")


def _ready_package(db, run, testing_id):
    row = db.execute("""
        SELECT t.checkpoint, c.body FROM stage_runs t
        JOIN snapshots s ON s.id=t.snapshot_id
        JOIN stage_evidence e ON e.run_id=t.id AND e.obligation='verdict'
        JOIN revisions r ON r.id=e.revision_id JOIN contents c ON c.hash=r.content_hash
        WHERE t.id=? AND t.phase='testing' AND t.status='COMPLETED'
          AND s.scope_id=(SELECT scope_id FROM snapshots WHERE id=?)
          AND NOT EXISTS (SELECT 1 FROM stage_runs newer JOIN snapshots n ON n.id=newer.snapshot_id
                          WHERE n.scope_id=s.scope_id AND newer.phase='testing' AND newer.created_at>t.created_at)
    """, (testing_id, run["snapshot_id"])).fetchone()
    if not row or json.loads(row[1])["payload"]["status"] != "READY_FOR_MERGE":
        raise Conflict("VERDICT_HANDOFF_NOT_READY")
    return json.loads(row[0]), json.loads(row[1])["payload"].get("acceptance_review", {})


def _validate_ui_package(package, acceptance):
    groups = {}
    for check in package["checks"].values():
        if not isinstance(check, dict) or not str(check.get("nodeid")).startswith("tests/ui/"):
            continue
        key = (str(check.get("scenario_id")), check["nodeid"])
        groups.setdefault(key, []).append(str(check.get("profile")))
    if not groups:
        return
    for (scenario, nodeid), profiles in groups.items():
        checks = acceptance.get("criteria", {}).get(scenario, {}).get("checks", [])
        matches = [check for check in checks if check["nodeid"] == nodeid]
        expected = UI_PROFILES
        if len(matches) == 1:
            expected = UI_PROFILES - set(matches[0].get("not_applicable", {}))
        if not expected or sorted(profiles) != sorted(expected):
            raise Conflict("VERDICT_PACKAGE_PROFILES")
    for field in ("risk_review_ref", "config_ref", "data_ref"):
        if not isinstance(package.get(field), str) or not package[field].strip():
            raise Conflict("VERDICT_PACKAGE_PREPARATION")
    if package.get("workers") not in (1, 4, 8, 12) or type(package["workers"]) is not int:
        raise Conflict("VERDICT_PACKAGE_WORKERS")


def validate_handoff(db, run, checkpoint, verdicts, outputs):
    """Закрытие контракта 4: матрица testing и один приёмочный план на stage."""
    stage = run["phase"] == "stage-regression"
    allowed = {"PASS"} if stage else {"FUNCTIONAL_PASS", "READY_FOR_MERGE", "OWNER_PASS"}
    if len(verdicts) != 1 or verdicts[0]["status"] not in allowed | {"FAIL"}:
        raise Conflict("VERDICT_TERMINAL_REQUIRED")
    verdict = verdicts[0]
    if verdict["status"] == "OWNER_PASS":
        review_id = _owner_review(db, run, verdict)
        if (checkpoint.get("candidate") != verdict["candidate"]
                or checkpoint.get("owner_decision_id") != verdict["owner_decision_id"]
                or outputs.get(review_id, (None,))[0] != "results"
                or not checkpoint.get("gaps")):
            raise Conflict("VERDICT_OWNER_HANDOFF_INVALID")
        return
    if verdict["status"] == "FAIL":
        return
    candidate = verdict["candidate"]
    package = checkpoint.get("regression_package")
    if (candidate != checkpoint["candidate"] or not isinstance(package, dict)
            or not re.fullmatch("[a-f0-9]{40}", str(package.get("tests_sha", "")))
            or not package.get("plan_ref") or not isinstance(package.get("checks"), dict)
            or not package["checks"]):
        raise Conflict("VERDICT_PACKAGE_REQUIRED")
    review = checkpoint["completion_review"]
    scenarios = {s["id"] for s in review["scenarios"] if s["status"] != "EXCLUDED"}
    if any(s["status"] not in {"PASS", "EXCLUDED"} for s in review["scenarios"]):
        raise Conflict("VERDICT_SCOPE_NOT_PASSED")
    acceptance = verdict.get("acceptance_review", {})
    if stage:
        previous, acceptance = _ready_package(db, run, checkpoint.get("testing_run_id"))
        original = previous["regression_package"]
        if package["tests_sha"] != original["tests_sha"]:
            if (not checkpoint.get("debt_closed_ref") or not checkpoint.get("unchanged_dependencies_ref")
                    or not any(b.get("risk_ref") for b in previous["results_by_check"].values())):
                raise Conflict("VERDICT_PACKAGE_CHANGED")
            original["tests_sha"] = package["tests_sha"]
        if package != original:
            raise Conflict("VERDICT_PACKAGE_CHANGED")
        for kind in ("merge-build", "runtime-identity"):
            if not any(k == kind and p["candidate"] == candidate and p["status"] == "PASS"
                       for k, p in outputs.values()):
                raise Conflict("VERDICT_STAGE_IDENTITY")
        if not checkpoint.get("integration_review_ref") or checkpoint.get("stage_plan_run_id") != run["id"]:
            raise Conflict("VERDICT_INTEGRATION_REQUIRED")
    elif verdict["status"] == "READY_FOR_MERGE":
        integration = checkpoint.get("integration", {})
        if (not isinstance(integration, dict) or integration.get("candidate") != candidate
                or integration.get("conflicts") is not False or integration.get("unit") != "PASS"
                or integration.get("build_or_collect") != "PASS" or not integration.get("evidence_ref")
                or not re.fullmatch("[a-f0-9]{40}", str(integration.get("stage_sha", "")))):
            raise Conflict("VERDICT_INTEGRATION_REQUIRED")
    _validate_ui_package(package, acceptance)
    bindings = checkpoint.get("results_by_check")
    if not isinstance(bindings, dict):
        raise Conflict("VERDICT_RESULT_STALE")
    covered = set()
    ledgers = {}
    for key, check in package["checks"].items():
        if (not isinstance(check, dict) or not check.get("scenario_id") or not check.get("profile")
                or not PYTEST_NODE.fullmatch(check.get("nodeid", ""))):
            raise Conflict("VERDICT_PACKAGE_CHECK")
        covered.add(check["scenario_id"])
        binding = bindings.get(key, {})
        if not isinstance(binding, dict) or type(binding.get("revision_id")) is not int:
            raise Conflict("VERDICT_RESULT_STALE")
        revision = binding.get("revision_id")
        kind, result = outputs.get(revision, (None, {}))
        if (kind != ("smoke" if stage else "results") or result["candidate"] != candidate
                or result["environment"] != verdict["environment"]):
            raise Conflict("VERDICT_RESULT_STALE")
        if result["channel"] == "manual":
            if (stage or check.get("critical") is not False or result["status"] != "PASS"
                    or not all(binding.get(k) for k in ("owner", "risk_ref", "due", "evidence_ref"))):
                raise Conflict("VERDICT_MANUAL_DEBT")
            continue
        expected_sha = package["tests_sha"]
        if not stage and binding.get("unchanged_dependencies_ref"):
            expected_sha = binding.get("original_tests_sha")
        if not re.fullmatch("[a-f0-9]{40}", str(expected_sha)) or not any(
                isinstance(o, dict) and o.get("state") == "FINISHED" and o.get("tests_sha") == expected_sha
                and (not stage or o.get("returncode") == 0) for o in result.get("observations", [])):
            raise Conflict("VERDICT_TESTS_STALE")
        if revision not in ledgers:
            ledgers[revision] = _test_ledger(db, run, revision, candidate, True)
        _check_node(ledgers[revision], check["nodeid"], check["profile"])
    if not covered <= scenarios or (not stage and covered != scenarios):
        raise Conflict("VERDICT_PACKAGE_COVERAGE")


def _owner_review(db, run, payload):
    """Решение владельца относится к конкретному отчёту, без зачёта тестов или допуска к merge."""
    if run["phase"] != "testing" or payload.get("channel") != "manual":
        raise Conflict("VERDICT_WRONG_PHASE")
    decision_id = payload.get("owner_decision_id")
    decision = scoped_decision(db, run, decision_id, "OWNER_PASS", candidate=payload["candidate"])
    review_id = decision.get("review_revision_id")
    if (not re.search(r"\bPASS\b", decision["quote"])
            or type(review_id) is not int or not 0 < review_id < decision_id
            or not db.execute(
                "SELECT 1 FROM revisions r JOIN snapshot_items s ON s.revision_id=r.id "
                "WHERE s.snapshot_id=? AND r.id=? AND json_extract(r.provenance,'$.run_id')=? "
                "AND json_extract(r.provenance,'$.channel')='qa-output'",
                (run["snapshot_id"], review_id, run["id"])).fetchone()):
        raise Conflict("VERDICT_OWNER_REVIEW_REQUIRED")
    report = _content(db, review_id)
    result = report.get("payload", {})
    if (report.get("kind") != "qa-output" or report.get("obligation") != "results"
            or result.get("channel") != "analysis" or result.get("status") != "OBSERVED"
            or result.get("candidate") != payload["candidate"]
            or result.get("environment") != payload["environment"]):
        raise Conflict("VERDICT_OWNER_REVIEW_INVALID")
    return review_id


def validate_verdict(db, run, payload, *, require_pinned_results=False, session_id=None):
    version = db.execute("SELECT contract_version FROM qa_stage_runs WHERE run_id=?", (run["id"],)).fetchone()
    modern = version and version[0] >= 4
    if payload["status"] == "OWNER_PASS":
        if not modern:
            raise Conflict("VERDICT_WRONG_PHASE")
        _owner_review(db, run, payload)
        return
    if payload["status"] in {"FUNCTIONAL_PASS", "READY_FOR_MERGE"} and not (modern and run["phase"] == "testing"):
        raise Conflict("VERDICT_WRONG_PHASE")
    if modern and run["phase"] == "testing" and payload["status"] == "PASS":
        raise Conflict("VERDICT_PASS_REQUIRES_STAGE")
    if payload["status"] != "FAIL" or run["phase"] not in {"testing", "stage-regression"}:
        return validate_pass(db, run, payload, require_pinned_results=require_pinned_results, session_id=session_id)

    revision = payload.get("failure_revision_id")
    if type(revision) is not int or revision <= 0:
        raise Conflict("VERDICT_FAILURE_REVISION_REQUIRED")
    row = db.execute(
        "SELECT c.body FROM revisions r JOIN contents c ON c.hash=r.content_hash "
        "WHERE r.id=? AND json_extract(r.provenance,'$.run_id')=? "
        "AND json_extract(r.provenance,'$.channel')='qa-output'", (revision, run["id"])
    ).fetchone()
    if row is None or (require_pinned_results and not db.execute(
            "SELECT 1 FROM snapshot_items WHERE snapshot_id=? AND revision_id=?",
            (run["snapshot_id"], revision)).fetchone()):
        raise Conflict("VERDICT_FAILURE_RESULT_NOT_BOUND")
    result = json.loads(row[0])
    obligation = "results" if run["phase"] == "testing" else "smoke"
    evidence = result.get("payload", {})
    if (result.get("kind") != "qa-output" or result.get("obligation") != obligation
            or evidence.get("candidate") != payload["candidate"]
            or evidence.get("channel") not in {"ui", "e2e", "manual"}
            or evidence.get("status") not in {"OBSERVED", "FAIL"}):
        raise Conflict("VERDICT_FAILURE_RESULT_NOT_BOUND")
    proofs = {r[0] for r in db.execute("SELECT blob_hash FROM revision_blobs WHERE revision_id=?", (revision,))}
    for finding in evidence.get("observations", []):
        if isinstance(finding, dict) and _confirmed_failure(finding, proofs):
            return
    raise Conflict("VERDICT_FAILURE_REPRODUCTION_REQUIRED")


def _confirmed_failure(finding, proofs):
    def text(value):
        return isinstance(value, str) and bool(value.strip())

    if not all(text(finding.get(key)) for key in ("action", "oracle", "expected", "actual")):
        return False
    if finding["expected"].strip() == finding["actual"].strip():
        return False
    if finding.get("outcome") == "WRONG_RESULT":
        signal = "action_received"
    elif finding.get("outcome") == "ACTION_UNAVAILABLE":
        signal = "persistent_obstruction"
    else:
        return False
    attempts = finding.get("attempts")
    if not isinstance(attempts, list) or len(attempts) != 2:
        return False
    for attempt in attempts:
        if (not isinstance(attempt, dict) or not all(text(attempt.get(key))
                for key in ("id", "ready_signal", signal, "evidence_sha256"))
                or attempt["evidence_sha256"] not in proofs):
            return False
    return attempts[0]["id"].strip() != attempts[1]["id"].strip()


def validate_pass(db, run, payload, *, require_pinned_results=False, session_id=None):
    """Не считать неполные источники и непроверенные элементы подтверждённым PASS."""
    if payload.get("status") not in {"PASS", "FUNCTIONAL_PASS", "READY_FOR_MERGE"} or run["phase"] != "testing":
        return
    contract = db.execute("SELECT collection_revision_id, contract_version FROM qa_stage_runs WHERE run_id=?",
                          (run["id"],)).fetchone()
    if contract is None:
        return  # Универсальные этапы не объявляют QA-контракт.
    inventory = _content(db, contract[0])
    if (inventory.get("status") != "COLLECTED" or inventory.get("gaps")
            or not isinstance(inventory.get("sources"), list) or not inventory["sources"]):
        raise Conflict("VERDICT_COLLECTION_INCOMPLETE")
    reviews = payload.get("visual_review", {})
    if not isinstance(reviews, dict):
        raise Conflict("VERDICT_FIGMA_MATRIX_INCOMPLETE")
    artifacts = {item["sha256"] for item in payload.get("artifacts", [])}
    from slider_context_figma_guard import validate_design_sources, validate_runtime_review
    excluded_designs = validate_design_sources(db, run, inventory, reviews)
    acceptance_checked = False
    for entry in inventory.get("sources", []):
        kind = entry.get("kind")
        receipt = entry.get("receipt", {})
        revision = receipt.get("revision_id")
        if type(revision) is not int or not db.execute(
                "SELECT 1 FROM snapshot_items s JOIN revisions r ON r.id=s.revision_id "
                "WHERE s.snapshot_id=? AND r.id=? AND r.item_id=?",
                (run["snapshot_id"], revision, receipt.get("source_id"))).fetchone():
            raise Conflict("VERDICT_SOURCE_NOT_PINNED")
        source = _content(db, revision)
        if kind == "BITRIX_CARD_AND_CHAT":
            if contract[1] >= 2 and (
                    inventory.get("task_id") is None or str(source.get("task_id")) == str(inventory["task_id"])):
                _acceptance_review(db, run, revision, source, payload, require_pinned_results)
                acceptance_checked |= bool(AC_TABLE_ROW.search(source.get("description") or ""))
            if source.get("related_tasks_status") != "complete" or not isinstance(source.get("related_tasks"), list):
                raise Conflict("VERDICT_RELATED_TASKS_UNKNOWN")
            for task_id in source["related_tasks"]:
                source_id = f"bitrix:tracker.example.internal:task:{task_id}"
                if not db.execute("SELECT 1 FROM snapshot_items s JOIN revisions r ON r.id=s.revision_id "
                                  "WHERE s.snapshot_id=? AND r.item_id=?", (run["snapshot_id"], source_id)).fetchone():
                    raise Conflict("VERDICT_RELATED_TASK_NOT_PINNED")
        if kind in {"FIGMA_NODE", "FIGMA_FILE"} and revision not in excluded_designs:
            validate_runtime_review(db, run, revision, source, payload, reviews.get(str(revision)),
                                    session_id, require_pinned_results)
            _visual_review(db, run, revision, source, reviews.get(str(revision)), artifacts)
    if contract[1] >= 4 and not acceptance_checked and payload.get("acceptance_review"):
        raise Conflict("VERDICT_ACCEPTANCE_SOURCE_NOT_BOUND")
