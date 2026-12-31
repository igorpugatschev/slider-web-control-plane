"""Публичная HTTP-граница: подтверждение записи переживает повтор и рестарт."""

import concurrent.futures
import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest


SERVICE = Path(__file__).resolve().parents[1] / "slider_context_service.py"
CLIENT = SERVICE.with_name("slider_context_client.py")


def start(home):
    process = subprocess.Popen([sys.executable, str(SERVICE), "--home", str(home)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    receipt = json.loads(process.stdout.readline())
    return process, receipt["port"]


def call(home, port, payload):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/context", data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + (home / "access-token").read_text(),
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def append(number):
    return {"operation_id": f"op-{number}", "session_id": f"client-{number % 2}",
            "action": "append", "args": {"item_id": f"item-{number}",
            "content": {"text": "Общее требование"},
            "provenance": {"source": f"observation-{number}"},
            "scopes": ["task:example", "function:example"]}}


def stop(process):
    process.kill()
    process.communicate(timeout=10)


def test_current_store_starts_without_acquiring_external_writer_lock(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    from slider_context_recovery import start_service, stop_service

    process, port = start(tmp_path)
    assert call(tmp_path, port, append(0))[0] == 200
    stop(process)
    process = None
    # Открытая WAL-транзакция writer не должна блокировать READY уже
    # инициализированного хранилища: обновлять схему здесь не требуется.
    with sqlite3.connect(tmp_path / "context.sqlite3") as writer:
        writer.execute("BEGIN IMMEDIATE")
        try:
            process, elapsed = start_service(tmp_path)
            assert elapsed < 10
            port = json.loads((tmp_path / "service.json").read_text())["port"]
            # HTTP read сохраняет durable receipt, поэтому writer освобождаем
            # перед запросом; проверяем доступность startup, а не обход telemetry.
            writer.rollback()
            status, response = call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})
            assert status == 200 and response["result"]["content"] == {"text": "Общее требование"}
        finally:
            writer.rollback()
            if process is not None:
                stop_service(process)


def test_background_checkpoint_catches_up_after_reader_and_ack_survives_restart(tmp_path):
    process, port = start(tmp_path)
    reader = sqlite3.connect(tmp_path / "context.sqlite3")
    try:
        assert call(tmp_path, port, append(0))[0] == 200
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM revisions").fetchone()
        for number in range(1, 9):
            request = append(number)
            request["args"]["content"] = {"text": "Данные checkpoint " + str(number) + "я" * 100000}
            assert call(tmp_path, port, request)[0] == 200
        before = call(tmp_path, port, {"action": "get_storage_health"})[1]["result"]["completed_passes"]
        reader.rollback()
        deadline = time.monotonic() + 10
        while True:
            status, response = call(tmp_path, port, {"action": "get_storage_health"})
            assert status == 200
            health = response["result"]
            # Два следующих прохода исключают устаревший health и проход,
            # начавшийся ещё до последних ACK/освобождения reader.
            if (health["completed_passes"] >= before + 2 and health["status"] == "READY"
                    and health["log_frames"] == health["checkpointed_frames"]):
                break
            assert time.monotonic() < deadline, health
            time.sleep(0.05)
        # immutable читает только основной файл, без WAL: это независимое
        # доказательство переноса ACK-записей, а не сравнение счётчиков worker-а.
        with closing(sqlite3.connect((tmp_path / "context.sqlite3").as_uri() + "?immutable=1", uri=True)) as base:
            assert base.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 9
        stop(process)
        process, port = start(tmp_path)
        assert call(tmp_path, port, append(8))[0] == 409  # Старый operation_id с другим payload.
        status, response = call(tmp_path, port, {"action": "read", "args": {"item_id": "item-8"}})
        assert status == 200
        parts, offset = [], 0
        while offset is not None:
            status, response = call(tmp_path, port, {"action": "read_part", "args": {
                "item_id": "item-8", "revision": 1, "offset": offset}})
            assert status == 200
            parts.append(response["result"]["text"])
            offset = response["result"]["next_offset"]
        assert json.loads("".join(parts)) == request["args"]["content"]
    finally:
        reader.close()
        stop(process)


def test_offline_blob_collection_keeps_pinned_queued_and_recent_files(tmp_path):
    process, port = start(tmp_path)
    receipts = []
    gc = SERVICE.with_name("slider_context_blob_gc.py")
    cutoff = "2001-01-01T00:00:00+00:00"

    def collect(*extra):
        return subprocess.run([sys.executable, str(gc), "--home", str(tmp_path),
                               "--before", cutoff, *extra], capture_output=True, text=True, timeout=10)

    try:
        for number in range(4):
            source = tmp_path / f"source-{number}.bin"
            source.write_bytes(bytes([number]) * 100)
            put = subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_blobs.py")),
                                  "put", str(source), "--home", str(tmp_path)],
                                 capture_output=True, text=True, check=True)
            receipt = json.loads(put.stdout)
            receipts.append(receipt)
            request = append(number)
            request["args"].update(scopes=["active" if number == 0 else "temporary"],
                                   blob_hashes=[receipt["sha256"]])
            assert call(tmp_path, port, request)[0] == 200
        snapshot = call(tmp_path, port, {"action": "snapshot", "operation_id": "snap", "session_id": "owner",
                         "args": {"scope_id": "temporary", "expected_revision": 3}})[1]["result"]
        assert snapshot["scope_revision"] == 3
        assert call(tmp_path, port, {"action": "retire_scope", "operation_id": "retire", "session_id": "owner",
                    "args": {"scope_id": "temporary", "expected_revision": 3, "reason": "Задача закрыта"}})[0] == 200
        plan = call(tmp_path, port, {"action": "plan_scope_collection", "args": {"scope_id": "temporary"}})[1]["result"]
        assert call(tmp_path, port, {"action": "collect_scope", "operation_id": "gc-scope", "session_id": "owner",
                    "args": {"scope_id": "temporary", "expected_plan_hash": plan["plan_hash"], "reason": "Принято"}})[0] == 200
        assert collect().returncode == 2  # Работающий сервис блокирует offline GC.
        stop(process)
        process = None
        for receipt in receipts[:3]:
            os.utime(tmp_path / receipt["path"], (946684800, 946684800))
        pending = append(99)
        pending["args"]["blob_hashes"] = [receipts[1]["sha256"]]
        attempt = subprocess.run([sys.executable, str(CLIENT), "--home", str(tmp_path)],
                                 input=json.dumps(pending), capture_output=True, text=True)
        assert attempt.returncode == 1 and len(list((tmp_path / "spool").glob("*.json"))) == 1
        first = json.loads(collect().stdout)
        assert first["status"] == "PLAN" and first["collectable_files"] == 1
        assert first["retained_orphans"] == 2
        invalid = tmp_path / "spool" / "invalid.json"
        invalid.write_text("не JSON")
        assert collect().returncode == 2
        invalid.unlink()
        candidate = tmp_path / receipts[2]["path"]
        candidate.unlink()
        candidate.symlink_to(tmp_path / "source-2.bin")
        assert collect().returncode == 2
        assert (tmp_path / "source-2.bin").read_bytes() == bytes([2]) * 100
        candidate.unlink()
        candidate.write_bytes(bytes([2]) * 100)
        os.utime(candidate, (946684800, 946684800))
        # Повторный put обновляет grace period, делая прежний план недействительным.
        subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_blobs.py")), "put",
                        str(tmp_path / "source-2.bin"), "--home", str(tmp_path)],
                       capture_output=True, check=True)
        arguments = ["--apply", first["plan_hash"], "--operation-id", "gc-blobs", "--session-id", "owner"]
        assert collect(*arguments).returncode == 2
        assert (tmp_path / receipts[2]["path"]).is_file()
        os.utime(tmp_path / receipts[2]["path"], (946684800, 946684800))
        current = json.loads(collect().stdout)
        arguments[1] = current["plan_hash"]
        applied = collect(*arguments)
        assert applied.returncode == 0
        result = json.loads(applied.stdout)
        assert result["status"] == "COLLECTED" and result["collectable_bytes"] == 100
        assert json.loads(collect(*arguments).stdout) == result
        assert not (tmp_path / receipts[2]["path"]).exists()
        assert all((tmp_path / receipts[n]["path"]).is_file() for n in (0, 1, 3))
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM blobs").fetchone()[0] == 3
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            assert db.execute("SELECT COUNT(*) FROM events WHERE kind='context.collect_blobs.committed'").fetchone()[0] == 1
        process, port = start(tmp_path)
        drain = subprocess.run([sys.executable, str(CLIENT), "--home", str(tmp_path), "--drain",
                                "--task-id", "example"],
                               capture_output=True, text=True)
        assert drain.returncode == 0
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-99"}})[1]["result"]["blobs"][0]["hash"] == receipts[1]["sha256"]
    finally:
        if process:
            stop(process)


def test_overload_is_bounded_and_client_spool_survives_retry(tmp_path):
    process, port = start(tmp_path)
    blocked = []
    try:
        # TCP-подключения принимаются перед следующим CLI-запросом;
        # незавершённые тела удерживают рабочие слоты без sleep и моков.
        for _ in range(32):
            connection = socket.create_connection(("127.0.0.1", port), timeout=3)
            connection.settimeout(3)
            token = (tmp_path / "access-token").read_text()
            connection.sendall(("POST /v1/context HTTP/1.1\r\nHost: localhost\r\n"
                                f"Authorization: Bearer {token}\r\nContent-Length: 100\r\n\r\n").encode())
            blocked.append(connection)
        attempted = subprocess.run([sys.executable, str(CLIENT), "--home", str(tmp_path)],
                                   input=json.dumps(append(0)), capture_output=True, text=True)
        assert attempted.returncode == 1
        error = json.loads(attempted.stderr)
        assert error["http_status"] == 503 and error["retryable"] is True
        assert error["error_code"] == "SERVER_BUSY"
        assert len(list((tmp_path / "spool").glob("*.json"))) == 1
        # EOF завершает незаполненные тела; ответы служат барьером без sleep.
        # Рабочие слоты должны освободиться без рестарта сервиса.
        for connection in blocked:
            connection.shutdown(socket.SHUT_WR)
            response = b""
            while part := connection.recv(4096):
                response += part
            assert b"400 Bad Request" in response
            connection.close()
        blocked.clear()
        delivered = subprocess.run([sys.executable, str(CLIENT), "--home", str(tmp_path), "--drain",
                                    "--task-id", "example"],
                                    capture_output=True, text=True)
        assert delivered.returncode == 0, delivered.stderr
        assert json.loads(delivered.stdout)["delivered"] == 1
        assert list((tmp_path / "spool").glob("*.json")) == []
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})[0] == 200
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
    finally:
        for connection in blocked:
            connection.close()
        stop(process)


def test_spool_drain_requires_one_explicit_task_owner(tmp_path):
    process, _ = start(tmp_path)
    spool = tmp_path / "spool"
    spool.mkdir()

    def queue(payload):
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        path = spool / f"{hashlib.sha256(body.encode()).hexdigest()}.json"
        path.write_text(body, encoding="utf-8")
        return path

    first = append(1)
    first["args"]["scopes"][0] = "task:slider-ai:example"
    second = append(2)
    second["args"]["scopes"][0] = "task:other"
    first_path = queue(first)
    second_path = queue(second)

    try:
        bare = subprocess.run(
            [sys.executable, str(CLIENT), "--home", str(tmp_path), "--drain"],
            capture_output=True,
            text=True,
        )
        assert bare.returncode != 0
        assert first_path.exists() and second_path.exists()

        mixed = subprocess.run(
            [
                sys.executable,
                str(CLIENT),
                "--home",
                str(tmp_path),
                "--drain",
                "--item-id",
                "item-1",
                "--item-id",
                "item-2",
            ],
            capture_output=True,
            text=True,
        )
        assert mixed.returncode != 0
        assert "SPOOL_MULTIPLE_TASK_OWNERS" in mixed.stderr
        assert first_path.exists() and second_path.exists()

        selected = subprocess.run(
            [
                sys.executable,
                str(CLIENT),
                "--home",
                str(tmp_path),
                "--drain",
                "--task-id",
                "example",
            ],
            capture_output=True,
            text=True,
        )
        assert selected.returncode == 0, selected.stderr
        result = json.loads(selected.stdout)
        assert result["preview"]["count"] == 1
        assert result["preview"]["owners"] == ["example"]
        assert result["delivered"] == 1
        assert not first_path.exists()
        assert second_path.exists()
    finally:
        stop(process)


def test_snapshot_diff_pages_preserve_content_provenance_and_relation_changes_after_restart(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation):
        status, body = call(tmp_path, port, {"action": action, "args": args,
            "operation_id": operation, "session_id": "analyst"})
        assert status == 200, body
        return body["result"]
    def snapshot(scope, operation):
        state = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": scope}})[1]["result"]["state"]
        return write("snapshot", {"scope_id": scope, "expected_revision": state["scope_revision"]}, operation)["snapshot_id"]
    def diff(before, after, entity="items"):
        result, cursor = [], ""
        while True:
            status, body = call(tmp_path, port, {"action": "diff_snapshots", "session_id": "reviewer",
                "args": {"before_snapshot_id": before, "after_snapshot_id": after,
                         "entity": entity, "after": cursor, "limit": 1}})
            assert status == 200, body
            page = body["result"]
            result.extend(page["items"])
            cursor = page["next_after"]
            event = call(tmp_path, port, {"action": "get_event", "args": page["read_receipt"]})[1]["result"]
            assert event["detail"]["snapshot_ids"] == [before, after]
            if entity == "items":
                expected = {side["revision_id"] for row in page["items"]
                            for side in (row["before"], row["after"]) if side}
            else:
                expected = {row[key] for row in page["items"]
                            for key in ("source_revision_id", "target_revision_id")}
                assert event["detail"]["relation_observation_ids"] == [row["observation_id"] for row in page["items"]]
            assert event["detail"]["revision_ids"] == sorted(expected)
            if cursor is None:
                return result
    try:
        first = write("append", append(0)["args"], "first")
        second = write("append", append(1)["args"], "second")
        old = snapshot("task:example", "old")
        other_scope = snapshot("function:example", "other-scope")
        changed = dict(append(0)["args"], content={"text": "Изменено"})
        new_first = write("append", changed, "content-change")
        unchanged_content = dict(append(1)["args"], provenance={"source": "Независимое основание"})
        new_second = write("append", unchanged_content, "provenance-change")
        third = write("append", append(2)["args"], "third")
        relation = write("link_context", {"source_revision_id": new_first["revision_id"],
            "target_revision_id": new_second["revision_id"], "kind": "contradicts",
            "provenance": {"evidence": "Явное противоречие"}}, "relation")
        frozen = snapshot("task:example", "frozen")
        write("append", dict(changed, content={"text": "Поздняя редакция"}), "late")
        stop(process)
        process, port = start(tmp_path)
        changes = diff(old, frozen)
        assert [(row["item_id"], row["change"], row["content_changed"]) for row in changes] == [
            ("item-0", "UPDATED", True), ("item-1", "UPDATED", False), ("item-2", "ADDED", True)]
        assert [row["before"]["revision_id"] for row in changes[:2]] == [first["revision_id"], second["revision_id"]]
        assert [row["after"]["revision_id"] for row in changes] == [new_first["revision_id"], new_second["revision_id"], third["revision_id"]]
        assert [row["change"] for row in diff(frozen, old)] == ["UPDATED", "UPDATED", "REMOVED"]
        assert diff(old, old) == []
        relations = diff(old, frozen, "relations")
        assert [(row["observation_id"], row["change"]) for row in relations] == [(relation["observation_id"], "ADDED")]
        assert diff(frozen, old, "relations")[0]["change"] == "REMOVED"
        for arguments, expected in [({"after_snapshot_id": other_scope}, 409),
                                    ({"after_snapshot_id": "missing"}, 404),
                                    ({"limit": 101}, 400), ({"entity": "unknown"}, 400),
                                    ({"entity": "relations", "after": "9" * 100}, 400)]:
            args = {"before_snapshot_id": old, "after_snapshot_id": frozen, **arguments}
            assert call(tmp_path, port, {"action": "diff_snapshots", "args": args})[0] == expected
    finally:
        stop(process)


def test_context_relations_preserve_independent_observations_and_frozen_snapshot(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation, session="analyst"):
        return call(tmp_path, port, {"action": action, "args": args,
                                   "operation_id": operation, "session_id": session})
    def snapshot(operation):
        version = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "task:example"}})[1]["result"]["state"]["scope_revision"]
        return write("snapshot", {"scope_id": "task:example", "expected_revision": version}, operation)[1]["result"]["snapshot_id"]
    def relations(**args):
        status, body = call(tmp_path, port, {"action": "get_relations", "args": args})
        assert status == 200
        return body["result"]
    try:
        first = call(tmp_path, port, append(0))[1]["result"]
        request = append(1)
        request["args"]["content"] = {"text": "Исправленное требование"}
        second = call(tmp_path, port, request)[1]["result"]
        old_snapshot = snapshot("before-relations")
        arguments = {"source_revision_id": second["revision_id"], "target_revision_id": first["revision_id"],
                     "kind": "supersedes", "provenance": {"evidence": "Первичный комментарий"}}
        status, receipt = write("link_context", arguments, "relation-one")
        assert status == 200
        assert write("link_context", arguments, "relation-one") == (status, receipt)
        other = dict(arguments, provenance={"evidence": "Независимый review"})
        repeated = write("link_context", other, "relation-two", "reviewer")[1]["result"]
        assert repeated["relation_id"] == receipt["result"]["relation_id"]
        assert repeated["observation_id"] != receipt["result"]["observation_id"]
        assert relations(snapshot_id=old_snapshot)["items"] == []
        frozen = snapshot("with-relations")
        reverse = dict(arguments, source_revision_id=first["revision_id"], target_revision_id=second["revision_id"])
        assert write("link_context", reverse, "cycle")[0] == 409
        contrary = dict(arguments, kind="contradicts", provenance={"evidence": "Спорный oracle"})
        assert write("link_context", contrary, "contradiction")[0] == 200
        stop(process)
        process, port = start(tmp_path)
        page = relations(snapshot_id=frozen, limit=1)
        assert len(page["items"]) == 1 and page["next_after"] is not None
        tail = relations(snapshot_id=frozen, limit=1, after=page["next_after"])
        assert tail["next_after"] is None
        assert {page["items"][0]["provenance"]["evidence"], tail["items"][0]["provenance"]["evidence"]} == {"Первичный комментарий", "Независимый review"}
        assert {row["kind"] for row in relations(revision_id=first["revision_id"])["items"]} == {"supersedes", "contradicts"}
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM context_relations").fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM relation_observations").fetchone()[0] == 3
    finally:
        stop(process)


def test_reported_output_pins_evidence_replays_and_refuses_closed_stage_or_secret_fields(tmp_path):
    home, evidence_root = tmp_path / "store", tmp_path / "evidence"
    evidence_root.mkdir()
    raw = b"sanitized-runtime-evidence\x00\x01"
    (evidence_root / "screen.bin").write_bytes(raw)
    process, port = start(home)
    def write(action, args, operation):
        return call(home, port, {"action": action, "args": args,
            "operation_id": operation, "session_id": "controller"})
    try:
        assert call(home, port, append(0))[0] == 200
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1}, "snapshot")[1]["result"]
        run_id = write("start_stage", {"snapshot_id": snapshot["snapshot_id"], "phase": "testing",
            "obligations": ["results"]}, "start")[1]["result"]["run_id"]
        command = [sys.executable, str(SERVICE.with_name("slider_context_output.py")),
            "--home", str(home), "--run-id", run_id, "--obligation", "results",
            "--operation-id", "reported-result", "--session-id", "runtime",
            "--evidence-root", str(evidence_root)]
        document = {"payload": {"channel": "ui", "status": "OBSERVED",
            "observed_at": "2026-11-05T10:00:00+00:00", "candidate": {"frontend_sha": "a" * 40},
            "environment": {"name": "isolated", "browser": "Chrome", "cdp": True},
            "summary": "Проверено наблюдаемое состояние"},
            "artifacts": [{"path": "screen.bin", "kind": "screenshot", "sanitization": "DECLARED"}]}
        first = subprocess.run(command, input=json.dumps(document), capture_output=True, text=True)
        assert first.returncode == 0, first.stdout
        receipt = json.loads(first.stdout)["context_receipt"]
        result = call(home, port, {"action": "read", "args": {"item_id": receipt["item_id"]}})[1]["result"]
        assert result["content"]["kind"] == "qa-output"
        assert result["content"]["payload"]["status"] == "OBSERVED"
        assert result["provenance"] == {"run_id": run_id, "channel": "qa-output",
                                        "execution": "REPORTED", "session_id": "runtime"}
        digest = hashlib.sha256(raw).hexdigest()
        assert result["content"]["payload"]["artifacts"][0]["sha256"] == digest
        assert result["blobs"][0]["hash"] == digest
        assert write("stop_stage", {"run_id": run_id, "status": "INTERRUPTED",
            "reason": "Пауза", "next_action": "Перепроверить окружение"}, "pause")[0] == 200
        stop(process)
        process, port = start(home)
        repeated = subprocess.run(command, input=json.dumps(document), capture_output=True, text=True)
        assert repeated.returncode == 0
        assert json.loads(repeated.stdout)["context_receipt"] == receipt
        command[command.index("--operation-id") + 1] = "late-result"
        assert subprocess.run(command, input=json.dumps(document), capture_output=True, text=True).returncode == 2
        for invalid in (dict(document["payload"], environment={"Authorization": "canary-secret"}),
                        dict(document["payload"], summary="Bearer test-token")):
            rejected = subprocess.run(command, input=json.dumps(dict(document, payload=invalid)), capture_output=True, text=True)
            assert rejected.returncode == 2
            assert "canary-secret" not in rejected.stdout + rejected.stderr
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM events WHERE kind='context.record_qa_output.committed'").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM revision_blobs").fetchone()[0] == 1
            assert all("canary-secret" not in body for body, in db.execute("SELECT body FROM contents"))
    finally:
        stop(process)


def test_git_capture_uses_frozen_objects_and_keeps_shared_version_and_provenance(tmp_path):
    home, repository = tmp_path / "store", tmp_path / "repository"
    repository.mkdir()
    def git(*args):
        return subprocess.run(["git", "-C", str(repository), *args], check=True,
            text=True, capture_output=True).stdout.strip()
    git("init", "-q")
    git("config", "user.name", "Проверка контекста")
    git("config", "user.email", "context@example.invalid")
    (repository / "requirement.md").write_text("Принятое требование\n")
    (repository / "linked.md").symlink_to("requirement.md")
    git("add", "requirement.md", "linked.md")
    git("commit", "-qm", "Начальный источник")
    sha = git("rev-parse", "HEAD")
    (repository / "requirement.md").write_text("Незакоммиченная подмена\n")
    process, port = start(home)
    command = [sys.executable, str(SERVICE.with_name("slider_context_git.py")),
        "--repository", str(repository), "--repository-id", "team/qa-docs",
        "--sha", sha, "--path", "requirement.md", "--role", "qa-docs",
        "--scope", "task:first", "--session-id", "reader", "--home", str(home)]
    try:
        first = subprocess.run(command, capture_output=True, text=True)
        assert first.returncode == 0, first.stdout
        receipt = json.loads(first.stdout)["context_receipt"]
        command[command.index("task:first")] = "task:second"
        second = subprocess.run(command, capture_output=True, text=True)
        assert second.returncode == 0, second.stdout
        assert json.loads(second.stdout)["context_receipt"]["revision_id"] == receipt["revision_id"]
        source_id = "git:team/qa-docs:requirement.md"
        value = call(home, port, {"action": "read", "args": {"item_id": source_id}})[1]["result"]
        assert value["content"] == {"text": "Принятое требование\n"}
        assert value["provenance"]["sha"] == sha
        assert value["provenance"]["acceptance"] == "NOT_ASSERTED"
        assert value["provenance"]["sha256"] == hashlib.sha256("Принятое требование\n".encode()).hexdigest()
        git("add", "requirement.md")
        git("commit", "-qm", "Новая редакция источника")
        next_sha = git("rev-parse", "HEAD")
        command[command.index("--sha") + 1] = next_sha
        changed = subprocess.run(command, capture_output=True, text=True)
        assert changed.returncode == 0, changed.stdout
        assert json.loads(changed.stdout)["context_receipt"]["revision_id"] != receipt["revision_id"]
        historical = call(home, port, {"action": "read", "args": {"item_id": source_id, "revision": 1}})[1]["result"]
        current = call(home, port, {"action": "read", "args": {"item_id": source_id}})[1]["result"]
        assert historical["content"] == value["content"]
        assert current["content"] == {"text": "Незакоммиченная подмена\n"}
        assert current["provenance"]["sha"] == next_sha
        for path in ("linked.md", "../requirement.md", ".env"):
            command[command.index("--path") + 1] = path
            assert subprocess.run(command, capture_output=True).returncode == 2
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM scope_items").fetchone()[0] == 2
            assert db.execute("SELECT COUNT(*) FROM fetch_attempts").fetchone()[0] == 3
        assert (repository / "requirement.md").read_text() == "Незакоммиченная подмена\n"
    finally:
        stop(process)


@pytest.mark.parametrize("refresh_changed_design,skill_route,text_retest", [
    (changed, route, False) for changed in (False, True) for route in ("opencode-hook", "shared-mcp")
] + [(False, "shared-mcp", True)])
def test_testing_pass_completes_with_explicit_figma_scope_and_complete_bitrix(
        tmp_path, monkeypatch, refresh_changed_design, skill_route, text_retest):
    """Штатная HTTP-цепочка: record → snapshot → rebase → checkpoint → complete."""
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    from slider_context_blobs import put_blob
    from slider_context_verdict_guard import VISUAL_FIELDS
    import uuid
    process, port = start(tmp_path)

    def mcp(action, arguments):
        import os
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "slider_context_" + action, "arguments": {
                    **arguments, "session_id": "qa-controller", "operation_id": str(uuid.uuid4())}}},
        ]
        completed = subprocess.run([sys.executable, str(SERVICE.parent / "slider_context_mcp.py")],
            input="".join(json.dumps(message) + "\n" for message in messages), text=True,
            capture_output=True, timeout=30, env={**os.environ, "SLIDER_CONTEXT_HOME": str(tmp_path)}, check=True)
        replies = [json.loads(line) for line in completed.stdout.splitlines()]
        assert any(tool["name"] == "slider_context_load_skill" for tool in replies[1]["result"]["tools"])
        result = replies[-1]["result"]
        assert not result["isError"], result
        return json.loads(result["content"][0]["text"])

    def write(action, args):
        status, response = call(tmp_path, port, {"action": action, "args": args,
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4())})
        assert status == 200, response
        return response["result"]

    def snapshot():
        state = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "task:qa"}})[1]["result"]["state"]
        return write("snapshot", {"scope_id": "task:qa", "expected_revision": state["scope_revision"]})

    def refresh(source, content):
        attempt = write("start_refresh", {"source_id": source})
        return write("finish_refresh", {"attempt_id": attempt["attempt_id"], "status": "SUCCESS",
            "content": content, "provenance": {"provider": "fixture"}, "scopes": ["task:qa"],
            "blob_hashes": [digest, image_digest] if source.startswith("figma:") else []})

    try:
        document = {"id": "1:1", "children": [{"id": "1:2", "visible": True}, {"id": "1:3"}]}
        if text_retest:
            document["children"][0].update(type="TEXT", characters="Подпись")
        path = tmp_path / "design.json"
        path.write_text(json.dumps(document))
        digest = put_blob(tmp_path, path)["sha256"]
        path.write_bytes(b"synthetic design image")
        image_digest = put_blob(tmp_path, path)["sha256"]
        path.write_bytes(b"synthetic current UI image")
        ui_digest = put_blob(tmp_path, path)["sha256"]
        card = {"related_tasks_status": "complete", "related_tasks": [],
                "links": [{"kind": "FIGMA", "url": "https://www.figma.com/design/file/Test?node-id=1-1"}]}
        design = {"document": {"sha256": digest}, "file_key": "file", "node_id": "1:1",
                  "version": "v1", "image_sha256": image_digest}
        card_id, design_id = "bitrix:example.test:task:1", "figma:file:1:1"
        sources = [(card_id, card), (design_id, design)]
        if text_retest:
            card["links"].extend({"url": "https://www.figma.com/design/file/Test?node-id=2-1" + suffix}
                                 for suffix in ("", "&m=dev"))
            sources.append(("figma:file:2:1", {**design, "node_id": "2:1"}))
        receipts = [refresh(*source) for source in sources]
        collection = write("append", {"item_id": "collection:qa", "content": {
            "status": "COLLECTED", "gaps": [], "sources": [
                {"kind": kind, "receipt": receipt} for kind, receipt in
                zip(["BITRIX_CARD_AND_CHAT"] + ["FIGMA_NODE"] * (len(receipts) - 1), receipts)]},
            "provenance": {"channel": "slider-context-collection"}, "scopes": ["task:qa"]})
        base = snapshot()
        run = write("start_qa_stage", {"snapshot_id": base["snapshot_id"],
            "collection_revision_id": collection["revision_id"], "phase": "testing"})
        assert run["contract_version"] == 4
        for source in sources:
            refresh(*source)
        review = {str(receipts[1]["revision_id"]): {"document_sha256": digest, "frame_version": "v1",
            "file_key": "file", "source_node_id": "1:1", "zone": "Панель", "state": "Открыта",
            "runtime_evidence_sha256": ui_digest,
            "scope": {"root_node_ids": ["1:2"], "excluded_reason": "Остальной макет вне требований"},
            "nodes": [{"node_id": "1:2", "runtime_target": "Панель настроек", "properties": {field: (
                {"expected": True, "actual": True, "status": "MATCH", "evidence_sha256": ui_digest}
                if field == "visible" else {
                "expected": None, "status": "NOT_APPLICABLE", "reason": "В узле нет этого свойства"})
                for field in VISUAL_FIELDS}}]}}
        evidence = {}
        if text_retest:
            decision = {"decision": "EXCLUDED", "run_id": run["run_id"], "file_key": "file",
                        "node_id": "2:1", "target_node_id": "1:1", "quote": "Исключить 2:1, сверить подпись 1:1"}
            def approve(**changes):
                return write("append", {"item_id": "decision:" + str(uuid.uuid4()), "scopes": ["task:qa"],
                    "provenance": {"channel": "user-decision"}, "content": {**decision, **changes}})["revision_id"]
            approved = approve()
            invalid_decisions = [approve(run_id="другой"), approve(file_key="другой"),
                                 approve(quote="Исключить 12:1, сверить 1:1")]
            updated = snapshot()
            write("rebase_stage", {"run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
                                   "snapshot_id": updated["snapshot_id"]})
            base = updated
            target = review[str(receipts[1]["revision_id"])]
            target.update(mode="text-retest", decision_revision_id=approved)
            target["nodes"][0]["properties"] = {"characters": {
                "expected": "Подпись", "actual": "Подпись", "status": "MATCH", "evidence_sha256": ui_digest}}
        from datetime import datetime, timezone
        import copy
        for obligation in run["obligations"]:
            payload = {"channel": "analysis", "status": "PASS", "observed_at": datetime.now(timezone.utc).isoformat(),
                "candidate": {"source_sha": "a" * 40}, "environment": {"source": "fixture"}, "summary": "Контракт этапа"}
            hashes = []
            if obligation in {"results", "verdict"}:
                hashes = [ui_digest]
                payload["artifacts"] = [{"sha256": ui_digest, "kind": "screenshot", "sanitization": "DECLARED"}]
            if obligation == "results":
                payload.update(channel="manual", observations=[{
                    "file_key": "file", "node_id": "1:1", "version": "v1", "zone": "Панель",
                    "state": "Открыта", "evidence_sha256": ui_digest}])
                if text_retest:
                    payload["observations"][0]["characters"] = {"1:2": "Подпись"}
            if obligation == "verdict":
                payload["status"] = "FUNCTIONAL_PASS"
                review[str(receipts[1]["revision_id"])]["result_revision_id"] = evidence["results"][0]
                payload["visual_review"] = review
                def rejected(candidate_payload, error):
                    status, response = call(tmp_path, port, {"action": "record_qa_output",
                        "session_id": "qa-controller", "operation_id": str(uuid.uuid4()), "args": {
                            "run_id": run["run_id"], "obligation": "verdict",
                            "item_id": "qa-output:negative", "payload": candidate_payload, "blob_hashes": hashes}})
                    assert status != 200 and error in json.dumps(response), response
                if text_retest:
                    for invalid_id in invalid_decisions:
                        target["decision_revision_id"] = invalid_id
                        rejected(payload, "VERDICT_FIGMA_SCOPE_DECISION_INVALID")
                    target["decision_revision_id"] = approve()
                    rejected(payload, "VERDICT_FIGMA_SCOPE_DECISION_NOT_PINNED")
                    target["decision_revision_id"] = approved
                else:
                    rejected(payload, "VERDICT_FIGMA_SKILL_NOT_LOADED")
                # Реальный hook успешного skill tool, а не boolean в verdict.
                script = """
                    import {readFileSync} from 'node:fs';
                    import {FigmaContextGate} from './.opencode/plugins/figma-context-gate.js';
                    const hooks = await FigmaContextGate({directory:process.cwd()});
                    await hooks['chat.message']({sessionID:'qa-controller'}, {parts:[{type:'text',text:'Проверь карточку 1'}]});
                    await hooks['tool.execute.after']({tool:'slider_bitrix_get_task',sessionID:'qa-controller'},
                        {output:JSON.stringify({links:['https://www.figma.com/design/file/Test?node-id=1-1']})});
                    const hint={system:[]};
                    await hooks['experimental.chat.system.transform']({sessionID:'qa-controller'}, hint);
                    if(!hint.system.join('').includes('figma-design-to-code')) throw Error('routing missing');
                    await hooks['tool.execute.after']({tool:'skill',sessionID:'qa-controller',args:{id:'figma-design-to-code'}},
                        {output:readFileSync('.agents/skills/figma-design-to-code/SKILL.md','utf8')});
                """
                import os
                if skill_route == "opencode-hook":
                    subprocess.run(["node", "--input-type=module", "-e", script], cwd=SERVICE.parent.parent,
                                   env={**os.environ, "SLIDER_CONTEXT_HOME": str(tmp_path)}, check=True)
                else:
                    # Не генератор receipt: MCP сам выдаёт полный текст и фиксирует выдачу.
                    issued = mcp("load_skill", {"skill": "figma-design-to-code"})
                    canonical = (SERVICE.parent.parent / ".agents/skills/figma-design-to-code/SKILL.md").read_bytes()
                    import hashlib
                    assert issued["text"].encode() == canonical
                    assert issued["content_sha256"] == hashlib.sha256(canonical).hexdigest()
                    assert issued["session_id"] == "qa-controller"
                    # Квитанция чужой сессии не разрешает PASS.
                    status, response = call(tmp_path, port, {"action": "record_qa_output",
                        "session_id": "other-session", "operation_id": str(uuid.uuid4()), "args": {
                            "run_id": run["run_id"], "obligation": "verdict",
                            "item_id": "qa-output:other-session", "payload": payload, "blob_hashes": hashes}})
                    assert status == 409 and "SKILL_NOT_LOADED" in response["error"]
                rejected({k: v for k, v in payload.items() if k != "visual_review"},
                         "VERDICT_FIGMA_BASELINE_NOT_BOUND")
                for field, value, error in [
                    ("frame_version", "old", "BASELINE_NOT_BOUND"),
                    ("state", "Закрыта", "STATE_NOT_BOUND"),
                    ("source_node_id", "9:9", "SCOPE_DECISION_INVALID" if text_retest else "BASELINE_NOT_BOUND"),
                    ("result_revision_id", evidence["readiness"][0], "UI_RESULT_NOT_BOUND"),
                    ("result_revision_id", [], "UI_RESULT_NOT_BOUND"),
                    ("runtime_evidence_sha256", [], "STATE_NOT_BOUND"),
                    ("nodes", [None], "STATE_NOT_BOUND"),
                ]:
                    invalid = copy.deepcopy(payload)
                    invalid["visual_review"][str(receipts[1]["revision_id"])][field] = value
                    rejected(invalid, "VERDICT_FIGMA_" + error)
                invalid = copy.deepcopy(payload)
                invalid["candidate"] = {"source_sha": "b" * 40}
                rejected(invalid, "VERDICT_FIGMA_UI_RESULT_NOT_BOUND")
                if refresh_changed_design:
                    refresh(design_id, {**design, "version": "v2"})
                    rejected(payload, "VERDICT_FIGMA_SOURCE_STALE")
                    return  # Новый макет требует нового закреплённого контекста, не отката источника.
                for change in [{"observed_at": "2020-01-01T00:00:00+00:00"}, {"channel": "analysis"}]:
                    ui_payload = {**payload, "channel": "ui", "observations": [{
                        "file_key": "file", "node_id": "1:1", "version": "v1", "zone": "Панель",
                        "state": "Открыта", "evidence_sha256": ui_digest}], **change}
                    ui_payload.pop("visual_review")
                    result = write("record_qa_output", {"run_id": run["run_id"], "obligation": "results",
                        "item_id": "qa-output:" + str(uuid.uuid4()), "payload": ui_payload, "blob_hashes": hashes})
                    invalid = copy.deepcopy(payload)
                    invalid["visual_review"][str(receipts[1]["revision_id"])]["result_revision_id"] = result["revision_id"]
                    rejected(invalid, "VERDICT_FIGMA_UI_RESULT_NOT_BOUND")
                invalid = copy.deepcopy(payload)
                props = invalid["visual_review"][str(receipts[1]["revision_id"])]["nodes"][0]["properties"]
                if text_retest:
                    props["characters"]["actual"] = "000000"
                    rejected(invalid, "VERDICT_FIGMA_STATE_NOT_BOUND")
                    props["characters"].update(actual="Подпись", expected="000000")
                    rejected(invalid, "VERDICT_FIGMA_EXPECTED_MISMATCH")
                else:
                    props["visible"]["actual"] = False
                    rejected(invalid, "VERDICT_FIGMA_RUNTIME_NOT_BOUND")
                    props["visible"].update(status="NOT_APPLICABLE", reason="Пропускаем")
                    rejected(invalid, "VERDICT_FIGMA_PROPERTY_UNCLASSIFIED")
            arguments = {"run_id": run["run_id"], "obligation": obligation,
                "item_id": "qa-output:" + obligation, "payload": payload, "blob_hashes": hashes}
            result = (mcp("record_qa_output", arguments) if skill_route == "shared-mcp" and obligation == "verdict"
                      else write("record_qa_output", arguments))
            evidence[obligation] = [result["revision_id"]]
        current = snapshot()
        write("rebase_stage", {"run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
            "snapshot_id": current["snapshot_id"]})
        write("checkpoint_stage", {"run_id": run["run_id"], "checkpoint": {
             "next_action": "Ожидать отдельного этапа", "candidate": {"source_sha": "a" * 40},
             "regression_package": {"tests_sha": "b" * 40, "plan_ref": "fixture:plan",
                 "config_ref": "fixture:config", "risk_review_ref": "fixture:risks", "data_ref": "fixture:data",
                 "workers": 4, "checks": {p: {"scenario_id": "SCN-1", "profile": p, "critical": False,
                                      "nodeid": "tests/ui/test_label.py::test_visible"}
                                      for p in ("chrome", "yandex", "edge", "firefox")}},
             "results_by_check": {p: {"revision_id": evidence["results"][0], "owner": "QA",
                 "risk_ref": "fixture:risk", "due": "до stage", "evidence_ref": "fixture:screen"}
                 for p in ("chrome", "yandex", "edge", "firefox")},
             "permissions": {"runtime": True}, "gaps": [], "completion_review": {
                 "basis_ref": "fixture:requirements", "semantic_review_ref": "fixture:review",
                 "scope_requirement_ids": ["REQ-1"],
                 "requirements": [{"id": "REQ-1", "scenario_ids": ["SCN-1"]}],
                 "scenarios": [{"id": "SCN-1", "status": "PASS", "evidence_ref": "fixture:run"}],
                 "stop_reason": "scope_executed"}}, "evidence": evidence})
        write("complete_stage", {"run_id": run["run_id"], "expected_revision": current["scope_revision"]})
        status, response = call(tmp_path, port, {"action": "get_stage", "args": {"run_id": run["run_id"]}})
        assert status == 200 and response["result"]["status"] == "COMPLETED"
    finally:
        stop(process)


@pytest.mark.parametrize("design_case", ["none", "omitted", "access-gap"])
def test_card_design_discovery_blocks_only_unproven_pass_via_http(tmp_path, monkeypatch, design_case):
    """Коллектор → HTTP start/record: без Figma PASS доступен, пробел не мешает FAIL."""
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    import slider_context_collect as collector
    from slider_context_blobs import put_blob
    import uuid
    process, port = start(tmp_path)
    monkeypatch.setenv("SLIDER_CONTEXT_HOME", str(tmp_path))

    def write(action, args):
        status, response = call(tmp_path, port, {"action": action, "args": args,
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4())})
        assert status == 200, response
        return response["result"]

    def card_reader(*args, **kwargs):
        raw = {"task_id": "1", "related_tasks_status": "complete", "related_tasks": [], "links": []}
        if design_case != "none":
            raw["links"] = [{"kind": "FIGMA", "url": "https://www.figma.com/design/ABC/Test?node-id=1-2"}]
        path = tmp_path / "card.json"
        path.write_text(json.dumps(raw))
        attempt = write("start_refresh", {"source_id": "bitrix:tracker.example.internal:task:1"})
        # Проекция reader хранит текст, но не обязана хранить обнаруженные links.
        stored = {**raw, "links": [], "description": raw["links"][0]["url"] if raw["links"] else ""}
        receipt = write("finish_refresh", {"attempt_id": attempt["attempt_id"], "status": "SUCCESS",
            "content": stored, "provenance": {"provider": "fixture"}, "scopes": ["task:qa"]})
        return {"path": str(path), "context_receipt": receipt}

    def unavailable(*args, **kwargs):
        raise RuntimeError("Синтетический отказ доступа")

    monkeypatch.setattr(collector.readers, "tool_bitrix_get_task", card_reader)
    monkeypatch.setattr(collector.readers, "tool_figma_get_node", unavailable)
    try:
        bundle = collector.collect("1", "task:qa", "qa-controller")
        collection_id = bundle["context_receipt"]["revision_id"]
        if design_case == "omitted":
            content = {key: bundle[key] for key in ("task_id", "sources")}
            content.update(status="COLLECTED", gaps=[])
            collection_id = write("append", {"item_id": "collection:omitted", "content": content,
                "provenance": {"channel": "slider-context-collection"}, "scopes": ["task:qa"]})["revision_id"]
            state = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "task:qa"}})[1]["result"]["state"]
            bundle["snapshot"] = write("snapshot", {"scope_id": "task:qa", "expected_revision": state["scope_revision"]})
        run = write("start_qa_stage", {"snapshot_id": bundle["snapshot"]["snapshot_id"],
            "collection_revision_id": collection_id, "phase": "testing"})
        from datetime import datetime, timezone
        payload = {"channel": "analysis", "status": "FUNCTIONAL_PASS", "observed_at": datetime.now(timezone.utc).isoformat(),
            "candidate": {"source_sha": "a" * 40}, "environment": {"source": "fixture"}, "summary": "Функциональные проверки успешны"}
        args = {"run_id": run["run_id"], "obligation": "verdict", "item_id": "qa-output:pass", "payload": payload}
        status, response = call(tmp_path, port, {"action": "record_qa_output", "args": args,
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4())})
        if design_case == "none":
            assert status == 200, response
        else:
            error = "VERDICT_COLLECTION_INCOMPLETE" if design_case == "access-gap" else "VERDICT_FIGMA_SOURCE_NOT_COLLECTED"
            assert status == 409 and error in response["error"], response
            proof = tmp_path / "failure.txt"
            proof.write_text("Синтетическое доказательство двух действий")
            digest = put_blob(tmp_path, proof)["sha256"]
            finding = {"action": "Открыть панель", "oracle": "Контракт", "expected": "Открыта", "actual": "Закрыта",
                "outcome": "WRONG_RESULT", "attempts": [{"id": str(i), "ready_signal": "Готово",
                    "action_received": "Click получен", "evidence_sha256": digest} for i in (1, 2)]}
            result = write("record_qa_output", {"run_id": run["run_id"], "obligation": "results",
                "item_id": "qa-output:failure-result", "payload": {**payload, "status": "OBSERVED", "channel": "ui",
                    "observations": [finding], "artifacts": [{"sha256": digest, "kind": "trace", "sanitization": "DECLARED"}]},
                "blob_hashes": [digest]})
            write("record_qa_output", {**args, "item_id": "qa-output:fail",
                "payload": {**payload, "status": "FAIL", "failure_revision_id": result["revision_id"]}})
    finally:
        stop(process)


@pytest.mark.parametrize("case,error", [
    ("ordinary", None), ("excluded", None), ("excluded-collected", None),
    ("required", "SOURCE_NOT_COLLECTED"), ("ambiguous", "SCOPE_DECISION_REQUIRED"),
    ("unquoted", "SCOPE_DECISION_INVALID"), ("unpinned", "SCOPE_DECISION_NOT_PINNED"),
    ("resolved", "SOURCE_NOT_COLLECTED"),
])
def test_figma_scope_decision_bound_to_pinned_authority_via_http(tmp_path, case, error):
    """Нерелевантность — проверяемое решение, обычный URL не становится макетом."""
    import uuid
    from datetime import datetime, timezone
    process, port = start(tmp_path)

    def write(action, args):
        status, response = call(tmp_path, port, {"action": action, "args": args,
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4())})
        assert status == 200, response
        return response["result"]

    try:
        url = ("https://www.figma.com/community/file/123" if case == "ordinary"
               else "https://www.figma.com/design" if case in {"ambiguous", "resolved"}
               else "https://www.figma.com/design/ABC/Test?node-id=1-2")
        reason = "Не относится к проверяемой панели"
        quote = f"{url} — {reason}"
        if case == "resolved":
            quote += " https://www.figma.com/design/ABC/Test?node-id=1-2"
        attempt = write("start_refresh", {"source_id": "bitrix:scope"})
        card = write("finish_refresh", {"attempt_id": attempt["attempt_id"], "status": "SUCCESS", "content": {
            "description": quote, "links": [{"url": url}], "related_tasks_status": "complete", "related_tasks": []},
            "provenance": {"channel": "fixture"}, "scopes": ["task:qa"]})
        decisions = []
        if case in {"excluded", "excluded-collected", "unquoted", "unpinned", "resolved"}:
            decision = write("append", {"item_id": "decision:scope", "content": {
                "url": url, "decision": "RESOLVED" if case == "resolved" else "EXCLUDED",
                "resolved_url": "https://www.figma.com/design/ABC/Test?node-id=1-2",
                "reason": reason, "quote": "Выдуманная цитата" if case == "unquoted" else quote,
                "source_revision_id": card["revision_id"]},
                "provenance": {"channel": "user-decision"}, "scopes": ["other:scope" if case == "unpinned" else "task:qa"]})
            decisions = [decision["revision_id"]]
        sources = [{"kind": "BITRIX_CARD_AND_CHAT", "receipt": {
            "source_id": "bitrix:scope", "revision_id": card["revision_id"]}}]
        if case == "excluded-collected":
            attempt = write("start_refresh", {"source_id": "figma:excluded"})
            design = write("finish_refresh", {"attempt_id": attempt["attempt_id"], "status": "SUCCESS",
                "content": {"file_key": "ABC", "node_id": "1:2"},
                "provenance": {"channel": "fixture"}, "scopes": ["task:qa"]})
            sources.append({"kind": "FIGMA_NODE", "receipt": design})
        collection = write("append", {"item_id": "collection:scope", "content": {
            "status": "COLLECTED", "gaps": [], "design_scope_decisions": decisions,
            "sources": sources},
            "provenance": {"channel": "slider-context-collection"}, "scopes": ["task:qa"]})
        state = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "task:qa"}})[1]["result"]["state"]
        snapshot = write("snapshot", {"scope_id": "task:qa", "expected_revision": state["scope_revision"]})
        run = write("start_qa_stage", {"snapshot_id": snapshot["snapshot_id"],
            "collection_revision_id": collection["revision_id"], "phase": "testing"})
        status, response = call(tmp_path, port, {"action": "record_qa_output",
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4()), "args": {
                "run_id": run["run_id"], "obligation": "verdict", "item_id": "qa-output:scope",
                "payload": {"channel": "analysis", "status": "FUNCTIONAL_PASS",
                    "observed_at": datetime.now(timezone.utc).isoformat(), "candidate": {"source_sha": "a" * 40},
                    "environment": {"source": "fixture"}, "summary": "Контракт scope"}}})
        if error:
            assert status == 409 and "VERDICT_FIGMA_" + error in response["error"], response
        else:
            assert status == 200, response
    finally:
        stop(process)


@pytest.mark.parametrize("invalid_output", ["missing-fields", "unbacked-blob", "malformed-artifact", "sensitive-field"])
def test_qa_phase_contract_survives_restart_and_rejects_unrelated_evidence(tmp_path, invalid_output):
    process, port = start(tmp_path)
    def write(action, args):
        import uuid
        return call(tmp_path, port, {"action": action, "args": args,
            "session_id": "qa-controller", "operation_id": str(uuid.uuid4())})
    def snapshot():
        state = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "task:qa"}})[1]["result"]["state"]
        return write("snapshot", {"scope_id": "task:qa", "expected_revision": state["scope_revision"]})[1]["result"]
    try:
        attempt = write("start_refresh", {"source_id": "wiki:qa"})[1]["result"]
        source = write("finish_refresh", {"attempt_id": attempt["attempt_id"], "status": "SUCCESS",
            "content": {"body": "Требование"}, "provenance": {"provider": "fixture"}, "scopes": ["task:qa"]})[1]["result"]
        inventory = write("append", {"item_id": "collection:qa", "content": {"task_id": "28746",
            "status": "COLLECTED", "sources": [{"kind": "YANDEX_WIKI", "receipt": source}], "gaps": []},
            "provenance": {"channel": "slider-context-collection"}, "scopes": ["task:qa"]})[1]["result"]
        base = snapshot()
        status, response = write("start_qa_stage", {"snapshot_id": base["snapshot_id"],
            "collection_revision_id": inventory["revision_id"], "phase": "context-review"})
        assert status == 200
        run = response["result"]
        assert set(run["obligations"]) == {"inventory", "requirements", "gaps", "candidate", "permissions", "handoff"}
        # Чужое содержимое даже из snapshot не является результатом работы этапа.
        evidence = {name: [source["revision_id"]] for name in run["obligations"]}
        checkpoint = {"next_action": "Ожидать testing", "candidate": {"sha": "frozen"},
                      "permissions": {"deploy": "NOT_APPROVED"}, "gaps": []}
        assert write("checkpoint_stage", {"run_id": run["run_id"], "checkpoint": checkpoint, "evidence": evidence})[0] == 200
        assert write("complete_stage", {"run_id": run["run_id"], "expected_revision": base["scope_revision"]})[0] == 409
        evidence = {}
        valid_payload = {"channel": "analysis", "status": "OBSERVED",
            "observed_at": "2026-11-05T10:00:00+00:00", "candidate": {"source_sha": "a" * 40},
            "environment": {"source": "fixture"}, "summary": "Результат этапа"}
        for name in run["obligations"]:
            payload = dict(valid_payload)
            if name == "inventory":
                if invalid_output == "missing-fields":
                    payload = {"summary": "Не прошедший формат результат"}
                elif invalid_output == "unbacked-blob":
                    payload["artifacts"] = [{"sha256": "b" * 64, "kind": "screenshot", "sanitization": "DECLARED"}]
                elif invalid_output == "malformed-artifact":
                    payload["artifacts"] = [{"sha256": []}]
                else:
                    payload["environment"] = {"Authorization": "fixture-sensitive-marker"}
            result = write("append", {"item_id": "qa-output:" + name, "content": {
                "kind": "qa-output", "obligation": name, "payload": payload},
                "provenance": {"run_id": run["run_id"], "channel": "qa-stage"}, "scopes": ["task:qa"]})[1]["result"]
            evidence[name] = [result["revision_id"]]
        updated = snapshot()
        assert write("rebase_stage", {"run_id": run["run_id"], "expected_snapshot_id": base["snapshot_id"],
            "snapshot_id": updated["snapshot_id"]})[0] == 200
        stop(process)
        process, port = start(tmp_path)
        resumed = call(tmp_path, port, {"action": "get_stage", "args": {"run_id": run["run_id"]}})[1]["result"]
        assert resumed["qa_contract"]["collection_revision_id"] == inventory["revision_id"]
        assert resumed["status"] == "ACTIVE" and resumed["checkpoint"] is None
        assert write("checkpoint_stage", {"run_id": run["run_id"], "checkpoint": checkpoint, "evidence": evidence})[0] == 200
        # Общая append-граница не должна обходить проверку QA-профиля при завершении.
        assert write("complete_stage", {"run_id": run["run_id"], "expected_revision": updated["scope_revision"]})[0] == 409
        fixed = write("append", {"item_id": "qa-output:inventory", "content": {
            "kind": "qa-output", "obligation": "inventory", "payload": valid_payload},
            "provenance": {"run_id": run["run_id"], "channel": "qa-stage"}, "scopes": ["task:qa"]})[1]["result"]
        evidence["inventory"] = [fixed["revision_id"]]
        repaired = snapshot()
        assert write("rebase_stage", {"run_id": run["run_id"], "expected_snapshot_id": updated["snapshot_id"],
            "snapshot_id": repaired["snapshot_id"]})[0] == 200
        assert write("checkpoint_stage", {"run_id": run["run_id"], "checkpoint": checkpoint, "evidence": evidence})[0] == 200
        assert write("complete_stage", {"run_id": run["run_id"], "expected_revision": repaired["scope_revision"]})[0] == 200
        assert write("start_qa_stage", {"snapshot_id": updated["snapshot_id"],
            "collection_revision_id": inventory["revision_id"], "phase": "unknown"})[0] == 400
    finally:
        stop(process)


def test_collection_pins_reader_results_and_keeps_unreviewed_attachment_gap(tmp_path, monkeypatch):
    import contextlib
    import io
    import runpy
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    monkeypatch.chdir(tmp_path)
    import bitrix_rest_read
    import linked_context
    import slider_context_collect
    import slider_context_mcp
    home = tmp_path / "store"
    process, port = start(home)
    monkeypatch.setenv("SLIDER_CONTEXT_HOME", str(home))
    monkeypatch.setattr(slider_context_mcp, "ROOT", tmp_path)
    monkeypatch.setattr(slider_context_mcp, "DEFAULT_CONTEXT_DIR", tmp_path / ".reports/context")
    env = tmp_path / ".env"
    env.write_text("yandex_wiki_oauth_token=collection-fixture-secret\nyandex_wiki_org_id=fixture-org\n")
    class Response:
        headers = {}
        def __init__(self, value):
            self.value = value
        def json(self):
            return {"status": "success", "data": self.value}
    class Request:
        def post(self, url, **kwargs):
            return Response({"id": 28746, "chatId": 10, "title": "Задача",
                "description": "https://wiki.example.internal/homepage/example/", "fileIds": [7]}
                if "tasks.v2.Task.get" in url else {"messages": [], "hasPrevPage": False,
                "files": [{"id": 7, "name": "sample.bin", "urlDownload": "https://example.test/file?token=fixture-secret"}]})
    @contextlib.contextmanager
    def session(*args, **kwargs):
        transport = bitrix_rest_read.BitrixRestSession(Request(), referer="https://example.test/")
        transport.csrf = "fixture-csrf"
        yield transport
    monkeypatch.setattr(bitrix_rest_read, "open_rest_session", session)
    monkeypatch.setattr(linked_context, "_yandex_wiki_api_transport",
        lambda **_: linked_context.YandexWikiApiResponse(200, {"title": "Wiki", "content": "Полное требование"}))
    # Канонические CLI исполняются в процессе теста, чтобы изолировать только внешние
    # transport. Квитанции создаёт настоящий HTTP-сервис, а не fixture.
    def launch(command, **kwargs):
        arguments = list(command[1:])
        assert Path(arguments[0]).name in {"bitrix-task-read.py", "yandex_wiki_read.py"}
        if Path(arguments[0]).name == "yandex_wiki_read.py":
            arguments += ["--env-path", str(env)]
        output = io.StringIO()
        with contextlib.redirect_stdout(output), monkeypatch.context() as patcher:
            patcher.setattr(sys, "argv", arguments)
            try:
                runpy.run_path(arguments[0], run_name="__main__")
                code = 0
            except SystemExit as error:
                code = error.code
        return subprocess.CompletedProcess(command, code, output.getvalue(), "")
    monkeypatch.setattr(slider_context_mcp.subprocess, "run", launch)
    try:
        result = slider_context_collect.collect("28746", "task:collection", "collector")
        assert result["ok"] is True and result["completeness"] == "INCOMPLETE"
        assert "ATTACHMENT_CONTENT_NOT_REVIEWED" in result["gaps"]
        assert {source["kind"] for source in result["sources"]} == {"BITRIX_CARD_AND_CHAT", "YANDEX_WIKI"}
        snapshot = call(home, port, {"action": "list_context", "args": {
            "snapshot_id": result["snapshot"]["snapshot_id"]}})[1]["result"]
        assert len(snapshot["items"]) == 3
        stop(process)
        process, port = start(home)
        saved = call(home, port, {"action": "read", "args": {"item_id": result["collection_id"]}})[1]["result"]
        assert saved["content"]["gaps"] == result["gaps"]
        assert saved["content"]["sources"] == result["sources"]
        payload = b"reviewed-content"
        media_file = tmp_path / "sample.bin"
        media_file.write_bytes(payload)
        sha256 = hashlib.sha256(payload).hexdigest()
        linked_file = tmp_path / "linked.bin"
        linked_file.write_bytes(b"linked-content")
        linked_sha256 = hashlib.sha256(linked_file.read_bytes()).hexdigest()
        manifest = tmp_path / "manifest.json"
        files = [{"source": source, "object_id": "7", "status": "downloaded",
                  "chat_id": 10, "local_path": media_file.name, "sha256": sha256}
                 for source in ("CHAT_FILE", "TASK_FILE")]
        files.append({"source": "LINKED_CHAT", "object_id": "9", "status": "downloaded",
                      "chat_id": 20, "local_path": linked_file.name, "sha256": linked_sha256})
        manifest.write_text(json.dumps({"schema_version": 1, "task_id": 28746,
            "url": slider_context_collect.canonical_task_entry("28746"), "files": files}))
        reviewed = slider_context_collect.collect("28746", "task:collection", "collector",
                                                  reviewed_media_manifest=manifest)
        assert reviewed["status"] == "COLLECTED" and reviewed["gaps"] == []
        reader = next(source for source in reviewed["sources"] if source["kind"] == "BITRIX_CARD_AND_CHAT")
        assert reviewed["attachment_review"] == {
            "bitrix_revision_id": reader["receipt"]["revision_id"],
            "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            "files": [{key: entry[key] for key in ("source", "object_id", "sha256")}
                      for entry in sorted(files, key=lambda item: (item["source"], item["object_id"]))],
        }
        fingerprint_before = media_file.read_bytes()
        media_file.write_bytes(fingerprint_before + b"changed")
        invalid = slider_context_collect.collect("28746", "task:collection", "collector",
                                                 reviewed_media_manifest=manifest)
        assert invalid["status"] == "INCOMPLETE"
        assert set(invalid["gaps"]) == {*result["gaps"], "ATTACHMENT_REVIEW_INVALID"}
        assert "attachment_review" not in invalid
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert all("fixture-secret" not in row[0] for row in db.execute("SELECT body FROM contents"))
    finally:
        stop(process)


def test_bitrix_reader_persists_paginated_chat_without_signed_transport_fields(tmp_path, monkeypatch):
    import contextlib
    import importlib.util
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    monkeypatch.chdir(tmp_path)
    import bitrix_rest_read
    spec = importlib.util.spec_from_file_location("bitrix_capture_cli", SERVICE.with_name("bitrix-task-read.py"))
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    home = tmp_path / "store"
    process, port = start(home)
    pages = [
        {"id": 28746, "chatId": 10, "title": "Задача", "description": "Требование",
         "fileIds": [7], "stageId": 3, "tags": ["STAGE"]},
        {"messages": [{"id": 2, "authorId": 4, "text": "Второе сообщение", "params": {"token": "transport-fixture-secret"}}],
         "files": [{"id": 7, "name": "sample.bin", "urlDownload": "https://example.test/file?token=transport-fixture-secret"}],
         "hasPrevPage": True},
        {"messages": [{"id": 1, "authorId": 4, "text": "Первое сообщение"}], "hasNextPage": False},
    ]
    class Response:
        headers = {}
        def __init__(self, value):
            self.value = value
        def json(self):
            return {"status": "success", "data": self.value}
    class Request:
        def post(self, url, **kwargs):
            return Response(pages.pop(0))
    @contextlib.contextmanager
    def session(*args, **kwargs):
        transport = bitrix_rest_read.BitrixRestSession(Request(), referer="https://example.test/")
        transport.csrf = "fixture-csrf"
        yield transport
    monkeypatch.setattr(bitrix_rest_read, "open_rest_session", session)
    monkeypatch.setattr(sys, "argv", ["bitrix-task-read.py", "--task-id", "28746",
        "--output", str(tmp_path / ".reports/bitrix.json"), "--context-home", str(home),
        "--scope", "task:example", "--session-id", "bitrix-reader"])
    try:
        assert reader.main() == 0
        with sqlite3.connect(home / "context.sqlite3") as db:
            serialized = db.execute("SELECT body FROM contents").fetchone()[0]
            content = json.loads(serialized)
            assert [item["id"] for item in content["messages"]] == [1, 2]
            assert content["description"] == "Требование"
            assert content["task_fields"]["tags"] == ["STAGE"]
            assert content["coverage"]["attachment_content"] == "NOT_READ"
            assert content["attachments"][0]["object_id"] == "7"
            assert "transport-fixture-secret" not in serialized
            assert all("transport-fixture-secret" not in row[0] for row in db.execute("SELECT detail FROM events"))
            source_id = db.execute("SELECT id FROM sources").fetchone()[0]
        assert call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]["freshness"] == "FRESH"
        assert not pages
        def unavailable(*args, **kwargs):
            raise bitrix_rest_read.BitrixRestError("BITRIX REST ACTION BLOCKED")
        monkeypatch.setattr(reader, "read_rest_context", unavailable)
        assert reader.main() == 2
        failed = call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]
        assert failed["freshness"] == "UNKNOWN" and failed["gap"] == "BITRIX_READ_FAILED"
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
    finally:
        stop(process)


@pytest.mark.parametrize("media_kind", ["audio", "video"])
def test_media_reader_pins_download_and_transcript_without_claiming_human_review(tmp_path, monkeypatch, media_kind):
    import contextlib
    import importlib.util
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    monkeypatch.chdir(tmp_path)
    import bitrix_rest_read
    spec = importlib.util.spec_from_file_location("media_capture_cli", SERVICE.with_name("bitrix-media-fetch.py"))
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    home = tmp_path / "store"
    process, port = start(home)
    audio = b"RIFF" + b"fixture-audio" * 100
    filename = "audio.wav" if media_kind == "audio" else "video.mp4"
    signed = "https://" + urllib.parse.urlparse(reader.PORTAL).netloc + "/" + filename + "?token=media-fixture-secret"
    unavailable = False
    class Response:
        headers = {"content-type": "audio/wav" if media_kind == "audio" else "video/mp4"}
        status = 200
        def body(self):
            return audio
        def __init__(self, value=None):
            self.value = value
        def json(self):
            return {"status": "success", "data": self.value}
    class Request:
        def post(self, url, **kwargs):
            data = {"id": 28746, "chatId": 10, "fileIds": [], "description": ""} if "tasks.v2.Task.get" in url else {
                "messages": [], "hasPrevPage": False, "files": [{"id": 7, "name": filename, "urlDownload": signed}]}
            return Response(data)
        def get(self, url, **kwargs):
            result = Response()
            if unavailable:
                result.status = 403
            return result
    @contextlib.contextmanager
    def session(*args, **kwargs):
        transport = bitrix_rest_read.BitrixRestSession(Request(), referer=reader.PORTAL)
        transport.csrf = "fixture-csrf"
        yield transport
    monkeypatch.setattr(reader, "open_rest_session", session)
    monkeypatch.setattr(reader, "transcribe_file", lambda *args, **kwargs: {
        "status": "transcribed", "text": "Полный текст вложения", "language": "ru", "duration_sec": 1})
    monkeypatch.setattr(reader, "version", lambda package: "fixture-transcriber-1")
    monkeypatch.setattr(reader, "ffmpeg_version", lambda: "fixture-ffmpeg-1")
    monkeypatch.setattr(reader, "probe_media", lambda path: {
        "status": "ok", "duration_sec": 3600, "has_audio": True, "has_video": True})
    def frames(path, out_dir, **kwargs):
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "frame.jpg").write_bytes(b"fixture-frame")
        return ["frame.jpg"]
    monkeypatch.setattr(reader, "extract_frames", frames)
    monkeypatch.setattr(sys, "argv", ["bitrix-media-fetch.py", "--task-id", "28746",
        "--context-home", str(home), "--scope", "task:example", "--session-id", "media-reader"])
    try:
        assert reader.main() == 0
        source_id = "bitrix:" + urllib.parse.urlparse(reader.PORTAL).netloc + ":task:28746:media"
        item = call(home, port, {"action": "read", "args": {"item_id": source_id}})[1]["result"]
        entry = item["content"]["files"][0]
        assert entry["sha256"] == hashlib.sha256(audio).hexdigest()
        assert entry["transcript"]["text"].strip() == "Полный текст вложения"
        processing = entry["processing"]
        assert processing["parent_sha256"] == entry["sha256"]
        assert len(processing["producer_sha256"]) == 64
        assert processing["transcription"]["engine"] == "faster-whisper"
        assert processing["transcription"]["model"] == "small"
        assert processing["transcription"]["max_audio_min"] == 30
        assert processing["transcription"]["version"] == "fixture-transcriber-1"
        if media_kind == "video":
            assert processing["frames"] == {
                "engine": "ffmpeg", "version": "fixture-ffmpeg-1",
                "requested_interval_sec": 10, "effective_interval_sec": 240,
                "filter": "fps=1/240", "max_frames": 15, "jpeg_quality": 3,
                "source_timestamps": "NOT_CAPTURED"}
            assert entry["frames"] == [hashlib.sha256(b"fixture-frame").hexdigest()]
        assert item["content"]["coverage"]["semantic_review"] == "NOT_REVIEWED"
        assert len(item["blobs"]) == (3 if media_kind == "video" else 2)
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert all("media-fixture-secret" not in row[0] for row in db.execute("SELECT body FROM contents"))
        state = call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]
        unavailable = True
        assert reader.main() == 2
        failed = call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]
        assert failed["gap"] == "BITRIX_MEDIA_PARTIAL" and failed["freshness"] == "UNKNOWN"
        assert failed["last_successful_check"] == state["last_successful_check"]
        assert call(home, port, {"action": "read", "args": {"item_id": source_id}})[1]["result"]["ordinal"] == 1
    finally:
        stop(process)


def test_wiki_reader_commits_full_body_and_records_auth_failure_without_replacing_it(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    monkeypatch.chdir(tmp_path)
    import linked_context
    import yandex_wiki_read

    home = tmp_path / "store"
    process, port = start(home)
    env = tmp_path / ".env"
    env.write_text("yandex_wiki_oauth_token=reader-fixture-secret\nyandex_wiki_org_id=fixture-org\n")
    body = "Полное требование\n" * 4000 + "Последняя строка"
    requests = []
    def transport(**arguments):
        requests.append(arguments["method"])
        return linked_context.YandexWikiApiResponse(200, {"title": "Требования", "content": body})
    monkeypatch.setattr(linked_context, "_yandex_wiki_api_transport", transport)
    arguments = [str(SERVICE.with_name("yandex_wiki_read.py")), "--mode", "resolve",
        "--url", "https://wiki.example.internal/homepage/example/?ignored=yes",
        "--env-path", str(env), "--output", str(tmp_path / ".reports/wiki.json"),
        "--context-home", str(home), "--scope", "task:example", "--session-id", "wiki-reader"]
    monkeypatch.setattr(sys, "argv", arguments)
    try:
        assert yandex_wiki_read.main() == 0
        source_id = "wiki:wiki.example.internal:homepage/example"
        source = call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]
        assert source["freshness"] == "FRESH"
        with sqlite3.connect(home / "context.sqlite3") as db:
            content = db.execute("SELECT body FROM contents").fetchone()[0]
            assert json.loads(content)["body"] == body
            assert "reader-fixture-secret" not in content
        monkeypatch.setattr(linked_context, "_yandex_wiki_api_transport",
            lambda **_: linked_context.YandexWikiApiResponse(401, {}))
        assert yandex_wiki_read.main() == 2
        failed = call(home, port, {"action": "get_source", "args": {"source_id": source_id}})[1]["result"]
        assert failed["gap"] == "WIKI_AUTH" and failed["freshness"] == "UNKNOWN"
        assert failed["last_successful_check"] == source["last_successful_check"]
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
            assert all("reader-fixture-secret" not in row[0] for row in db.execute("SELECT detail FROM events"))
        assert requests == ["GET", "GET"]
    finally:
        stop(process)


def test_figma_reader_pins_full_tree_and_render_without_transport_urls(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    import io
    import figma_read

    process, port = start(tmp_path)
    document = {"id": "1:2", "type": "FRAME", "name": "Макет", "children": [
        {"id": "2:1", "type": "TEXT", "name": "Большой текст", "characters": "x" * 1_100_000}]}
    assert len(json.dumps(document).encode()) > 1024 * 1024
    signed_url = "https://images.example/render?signature=fixture-signed-secret"
    image = b"\x89PNG\r\n\x1a\n" + b"fixture-render" * 100
    real_urlopen = urllib.request.urlopen
    denied = False

    def transport(request, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        if url.startswith("http://127.0.0.1:"):
            return real_urlopen(request, **kwargs)
        if url == signed_url:
            return io.BytesIO(image)
        assert url.startswith("https://api.figma.com/")
        assert request.get_header("X-figma-token") == "fixture-figma-secret"
        if denied:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b""))
        payload = {"images": {"1:2": signed_url}} if "/images/" in url else {
            "nodes": {"1:2": {"document": document}}}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(urllib.request, "urlopen", transport)
    env = tmp_path / "fixture.env"
    env.write_text("CORP_FIGMA_TOKEN=fixture-figma-secret\n")
    arguments = ["properties", "https://www.figma.com/design/abc/Design?node-id=1-2",
                 "--env-path", str(env), "--out-dir", str(tmp_path / "exports"), "--image",
                 "--context-home", str(tmp_path), "--scope", "task:example", "--session-id", "figma-reader"]
    try:
        assert figma_read.main(arguments) == 0
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            saved = db.execute("SELECT body FROM contents").fetchone()[0]
            content = json.loads(saved)
            document_hash = content["document"]["sha256"]
            assert content["document_summary"] == {
                "id": "1:2", "name": "Макет", "type": "FRAME", "nodes_in_ledger": 2}
            assert content["coverage"]["comments"] == "NOT_READ"
            assert signed_url not in saved and "fixture-figma-secret" not in saved
        result = call(tmp_path, port, {"action": "read", "args": {"item_id": "figma:abc:1:2"}})[1]["result"]
        assert len(result["blobs"]) == 2
        blobs = {blob["hash"]: tmp_path / blob["path"] for blob in result["blobs"]}
        assert json.loads(blobs[document_hash].read_text()) == document
        assert any(path.read_bytes() == image for digest, path in blobs.items() if digest != document_hash)
        assert figma_read.main(arguments) == 0
        denied = True
        import pytest
        with pytest.raises(SystemExit) as error:
            figma_read.main(arguments)
        assert error.value.code == 2
        state = call(tmp_path, port, {"action": "get_source", "args": {"source_id": "figma:abc:1:2"}})[1]["result"]
        assert state["gap"] == "FIGMA_READ_FAILED" and state["freshness"] == "UNKNOWN"
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
    finally:
        stop(process)


def test_full_figma_reader_keeps_partial_evidence_without_signed_urls(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    import io
    import figma_read
    process, port = start(tmp_path)
    real_urlopen = urllib.request.urlopen
    signed = "https://images.example/fill?signature=full-fixture-secret"
    image = b"fixture-image-fill"
    partial = False
    document = {"name": "Файл", "document": {"id": "0:0", "type": "DOCUMENT"},
                "fixture": "x" * 1_100_000}
    assert len(json.dumps(document).encode()) > 1024 * 1024
    def transport(request, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        if url.startswith("http://127.0.0.1:"):
            return real_urlopen(request, **kwargs)
        if url == signed:
            return io.BytesIO(image)
        assert url.startswith("https://api.figma.com/")
        if "/variables/" in url and partial:
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b""))
        payload = {"meta": {}}
        if url.endswith("/files/abc"):
            payload = document
        elif "/nodes?" in url:
            payload = {"nodes": {"1:2": {"document": {"id": "1:2", "type": "FRAME"}}}}
        elif "/images/abc?" in url:
            payload = {"images": {"1:2": signed}}
        elif url.endswith("/images"):
            payload = {"meta": {"images": {"fill-1": signed}}}
        elif url.endswith("/comments"):
            payload = {"comments": [{"id": "comment-1", "message": "Требование"}]}
        return io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr(urllib.request, "urlopen", transport)
    env = tmp_path / "fixture.env"
    env.write_text("CORP_FIGMA_TOKEN=full-fixture-token\n")
    arguments = ["full", "https://www.figma.com/design/abc/Design?node-id=1-2", "--image",
        "--env-path", str(env), "--out-dir", str(tmp_path / "exports"),
        "--context-home", str(tmp_path), "--scope", "task:example", "--session-id", "full-reader"]
    try:
        assert figma_read.main(arguments) == 0
        item = call(tmp_path, port, {"action": "read", "args": {"item_id": "figma:abc:file"}})[1]["result"]
        document_artifact = item["content"]["artifacts"]["file-document.json"]
        blobs = {blob["hash"]: tmp_path / blob["path"] for blob in item["blobs"]}
        assert json.loads(blobs[document_artifact["sha256"]].read_text()) == document
        assert document_artifact["size"] == blobs[document_artifact["sha256"]].stat().st_size
        assert item["content"]["image_fills"]["fill-1"] == hashlib.sha256(image).hexdigest()
        assert item["content"]["target_image_sha256"] == hashlib.sha256(image).hexdigest()
        assert any(path.read_bytes() == image for path in blobs.values())
        state = call(tmp_path, port, {"action": "get_source", "args": {"source_id": "figma:abc:file"}})[1]["result"]
        assert state["freshness"] == "FRESH"
        partial = True
        assert figma_read.main(arguments) == 2
        failed = call(tmp_path, port, {"action": "get_source", "args": {"source_id": "figma:abc:file"}})[1]["result"]
        assert failed["freshness"] == "UNKNOWN" and failed["gap"] == "FIGMA_PARTIAL_CONTEXT"
        assert failed["last_successful_check"] == state["last_successful_check"]
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            rows = db.execute("SELECT i.id, c.body FROM items AS i JOIN revisions AS r ON r.item_id=i.id "
                "AND r.ordinal=i.current_revision JOIN contents AS c ON c.hash=r.content_hash").fetchall()
            observation = next(json.loads(body) for identifier, body in rows if identifier.startswith("source-observation:"))
            assert observation["typed_gaps"][0]["typed_gap"] == "ACCESS"
            assert all(signed not in body and "full-fixture-token" not in body for _, body in rows)
            assert db.execute("SELECT COUNT(*) FROM revisions WHERE item_id='figma:abc:file'").fetchone()[0] == 1
    finally:
        stop(process)


def test_stage_cannot_complete_with_failed_or_unchecked_required_source(tmp_path):
    process, port = start(tmp_path)
    counter = iter(range(100))
    def write(action, args):
        return call(tmp_path, port, {"action": action, "args": args,
            "operation_id": f"stage-source-{next(counter)}", "session_id": "controller"})
    def refresh(status, **values):
        attempt = write("start_refresh", {"source_id": "wiki:required"})[1]["result"]["attempt_id"]
        return write("finish_refresh", {"attempt_id": attempt, "status": status, **values})
    try:
        saved = refresh("SUCCESS", content={"body": "Требование"},
                        provenance={"channel": "fixture"}, scopes=["task:example"])[1]["result"]
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1})[1]["result"]
        status, run = write("start_stage", {"snapshot_id": snapshot["snapshot_id"],
            "phase": "testing", "obligations": ["review"], "required_sources": ["wiki:required"]})
        assert status == 200
        run_id = run["result"]["run_id"]
        assert write("checkpoint_stage", {"run_id": run_id, "checkpoint": {"next_action": "Завершить"},
            "evidence": {"review": [saved["revision_id"]]}})[0] == 200
        # Проверка до начала testing не заменяет заключительную delta-проверку.
        assert write("complete_stage", {"run_id": run_id, "expected_revision": 1})[0] == 409
        assert refresh("FAILED", gap="AUTH_BLOCKED")[0] == 200
        assert write("complete_stage", {"run_id": run_id, "expected_revision": 1})[0] == 409
        assert refresh("NOT_MODIFIED")[0] == 200
        assert write("complete_stage", {"run_id": run_id, "expected_revision": 1})[0] == 200
        stage = call(tmp_path, port, {"action": "get_stage", "args": {"run_id": run_id}})[1]["result"]
        assert stage["required_sources"] == ["wiki:required"]
    finally:
        stop(process)


def test_retired_scope_keeps_shared_source_and_snapshot_but_rejects_new_work(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation):
        return call(tmp_path, port, {"action": action, "args": args,
                                   "operation_id": operation, "session_id": "controller"})
    try:
        assert call(tmp_path, port, append(0))[0] == 200
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1}, "snapshot")[1]["result"]
        stage = write("start_stage", {"snapshot_id": snapshot["snapshot_id"],
            "phase": "review", "obligations": ["review"]}, "start")[1]["result"]
        retire = {"scope_id": "task:example", "expected_revision": 1, "reason": "Задача принята"}
        assert write("retire_scope", retire, "retire")[0] == 409
        assert write("checkpoint_stage", {"run_id": stage["run_id"],
            "checkpoint": {"next_action": "Завершить"}, "evidence": {"review": [1]}}, "checkpoint")[0] == 200
        assert write("complete_stage", {"run_id": stage["run_id"], "expected_revision": 1}, "complete")[0] == 200
        result = write("retire_scope", retire, "retire")
        assert result[0] == 200 and result[1]["result"]["detached_items"] == 1
        assert write("retire_scope", retire, "retire") == result
        def listing(args):
            return call(tmp_path, port, {"action": "list_context", "args": args})[1]["result"]
        assert listing({"scope_id": "task:example"})["items"] == []
        assert len(listing({"scope_id": "function:example"})["items"]) == 1
        assert len(listing({"snapshot_id": snapshot["snapshot_id"]})["items"]) == 1
        request = append(1)
        assert call(tmp_path, port, request)[0] == 409
        assert write("link", {"item_id": "item-0", "scopes": ["task:example"], "expected_revision": 1}, "link")[0] == 409
        assert write("snapshot", {"scope_id": "task:example", "expected_revision": 2}, "snapshot-new")[0] == 409
        assert write("start_stage", {"snapshot_id": snapshot["snapshot_id"],
            "phase": "review", "obligations": ["review"]}, "start-new")[0] == 409
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-1"}})[0] == 404
    finally:
        stop(process)


def test_scope_collection_checks_plan_and_keeps_shared_data_and_revision_identity(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation):
        return call(tmp_path, port, {"action": action, "args": args,
                                   "operation_id": operation, "session_id": "controller"})
    try:
        assert call(tmp_path, port, append(0))[0] == 200
        private = append(1)
        private["args"]["scopes"] = ["task:example"]
        private["args"]["content"] = {"text": "Удаляемое частное наблюдение"}
        private_receipt = call(tmp_path, port, private)[1]["result"]
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 2}, "snapshot")[1]["result"]
        stage = write("start_stage", {"snapshot_id": snapshot["snapshot_id"], "phase": "review",
                                     "obligations": ["review"]}, "start")[1]["result"]
        assert write("checkpoint_stage", {"run_id": stage["run_id"],
            "checkpoint": {"next_action": "Завершить"},
            "evidence": {"review": [private_receipt["revision_id"]]}}, "checkpoint")[0] == 200
        assert write("complete_stage", {"run_id": stage["run_id"], "expected_revision": 2}, "complete")[0] == 200
        assert call(tmp_path, port, {"action": "plan_scope_collection", "args": {"scope_id": "task:example"}})[0] == 409
        assert write("retire_scope", {"scope_id": "task:example", "expected_revision": 2,
                                     "reason": "Приёмка завершена"}, "retire")[0] == 200
        status, planned = call(tmp_path, port, {"action": "plan_scope_collection", "args": {"scope_id": "task:example"}})
        assert status == 200
        plan = planned["result"]
        assert plan["collectable_items"] == 1 and plan["retained_items"] == 1
        assert plan["completed_stages"] == 1
        # План сам по себе не удаляет ни данные, ни снимок.
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-1"}})[0] == 200
        assert len(call(tmp_path, port, {"action": "list_context", "args": {"snapshot_id": snapshot["snapshot_id"]}})[1]["result"]["items"]) == 2
        assert write("collect_scope", {"scope_id": "task:example", "expected_plan_hash": "0" * 64,
                                      "reason": "Очистка принятой задачи"}, "wrong-plan")[0] == 409
        result = write("collect_scope", {"scope_id": "task:example", "expected_plan_hash": plan["plan_hash"],
                                        "reason": "Очистка принятой задачи"}, "collect")
        assert result[0] == 200 and result[1]["result"]["collected_items"] == 1
        stop(process)
        process, port = start(tmp_path)
        assert write("collect_scope", {"scope_id": "task:example", "expected_plan_hash": plan["plan_hash"],
                                      "reason": "Очистка принятой задачи"}, "collect") == result
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})[0] == 200
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-1"}})[0] == 404
        assert call(tmp_path, port, {"action": "list_context", "args": {"snapshot_id": snapshot["snapshot_id"]}})[0] == 404
        assert call(tmp_path, port, {"action": "get_stage", "args": {"run_id": stage["run_id"]}})[0] == 404
        assert call(tmp_path, port, private)[1]["result"] == private_receipt
        assert write("start_refresh", {"source_id": "item-1"}, "expired-refresh")[0] == 409
        resurrect = dict(private, operation_id="resurrect")
        resurrect["args"] = dict(private["args"], scopes=["other:active"])
        assert call(tmp_path, port, resurrect)[0] == 409
        fresh = append(2)
        fresh["args"]["scopes"] = ["other:active"]
        created = call(tmp_path, port, fresh)
        assert created[0] == 200 and created[1]["result"]["revision_id"] > private_receipt["revision_id"]
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert not db.execute("SELECT 1 FROM contents WHERE body LIKE '%Удаляемое частное%' ").fetchone()
            assert db.execute("SELECT COUNT(*) FROM item_tombstones WHERE item_id='item-1'").fetchone()[0] == 1
    finally:
        stop(process)


@pytest.mark.parametrize("protection", ["relation", "source"])
def test_scope_collection_rechecks_foreign_pins_before_deletion(tmp_path, protection):
    process, port = start(tmp_path)
    def write(action, args, operation):
        status, body = call(tmp_path, port, {"action": action, "args": args,
                                           "operation_id": operation, "session_id": "controller"})
        return status, body.get("result", body)
    try:
        first = append(0)
        first["args"]["scopes"] = ["task:example"]
        second = append(1)
        second["args"]["scopes"] = ["task:example", "task:other"]
        one = call(tmp_path, port, first)[1]["result"]
        two = call(tmp_path, port, second)[1]["result"]
        own_snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 2}, "own-snapshot")[1]
        foreign_snapshot = write("snapshot", {"scope_id": "task:other", "expected_revision": 1}, "other-snapshot")[1]
        assert write("retire_scope", {"scope_id": "task:other", "expected_revision": 1, "reason": "Готово"}, "other-retire")[0] == 200
        assert write("retire_scope", {"scope_id": "task:example", "expected_revision": 2, "reason": "Готово"}, "own-retire")[0] == 200
        plan = call(tmp_path, port, {"action": "plan_scope_collection", "args": {"scope_id": "task:example"}})[1]["result"]
        assert plan["collectable_items"] == 1 and plan["retained_items"] == 1
        if protection == "relation":
            assert write("link_context", {"source_revision_id": one["revision_id"], "target_revision_id": two["revision_id"],
                                         "kind": "derived_from", "provenance": {"reason": "Независимая связь"}}, "relation")[0] == 200
        else:
            assert write("start_refresh", {"source_id": "item-0"}, "refresh")[0] == 200
        assert write("collect_scope", {"scope_id": "task:example", "expected_plan_hash": plan["plan_hash"],
                                      "reason": "Очистка"}, "stale-collect")[0] == 409
        latest = call(tmp_path, port, {"action": "plan_scope_collection", "args": {"scope_id": "task:example"}})[1]["result"]
        assert latest["collectable_items"] == 0 and latest["retained_items"] == 2
        assert write("collect_scope", {"scope_id": "task:example", "expected_plan_hash": latest["plan_hash"],
                                      "reason": "Очистка"}, "collect")[0] == 200
        assert call(tmp_path, port, {"action": "list_context", "args": {"snapshot_id": own_snapshot["snapshot_id"]}})[0] == 404
        foreign = call(tmp_path, port, {"action": "list_context", "args": {"snapshot_id": foreign_snapshot["snapshot_id"]}})
        assert foreign[0] == 200 and foreign[1]["result"]["items"][0]["id"] == two["revision_id"]
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})[0] == 200
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        stop(process)


def test_refresh_failure_preserves_last_good_and_superseded_attempt_cannot_publish(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation):
        status, body = call(tmp_path, port, {"action": action, "args": args,
            "operation_id": operation, "session_id": "reader"})
        return status, body.get("result", body)
    def state():
        return call(tmp_path, port, {"action": "get_source", "args": {"source_id": "wiki:example"}})[1]["result"]
    try:
        attempt = write("start_refresh", {"source_id": "wiki:example"}, "start-1")[1]["attempt_id"]
        assert state()["freshness"] == "UNKNOWN"
        args = {"attempt_id": attempt, "status": "SUCCESS", "content": {"text": "Первая редакция"},
                "provenance": {"channel": "fixture"}, "scopes": ["task:example"]}
        status, first = write("finish_refresh", args, "finish-1")
        assert status == 200 and first["changed"] is True
        initial = state()
        assert initial["freshness"] == "FRESH"
        attempt = write("start_refresh", {"source_id": "wiki:example"}, "start-2")[1]["attempt_id"]
        status, unchanged = write("finish_refresh", {"attempt_id": attempt, "status": "NOT_MODIFIED"}, "finish-2")
        assert status == 200 and unchanged["revision_id"] == first["revision_id"]
        checked = state()
        assert checked["content_fetched_at"] == initial["content_fetched_at"]
        attempt = write("start_refresh", {"source_id": "wiki:example"}, "start-3")[1]["attempt_id"]
        assert write("finish_refresh", {"attempt_id": attempt, "status": "FAILED", "gap": "AUTH_BLOCKED"}, "finish-3")[0] == 200
        failed = state()
        assert failed["last_successful_check"] == checked["last_successful_check"]
        assert failed["content_fetched_at"] == initial["content_fetched_at"]
        assert failed["freshness"] == "UNKNOWN" and failed["gap"] == "AUTH_BLOCKED"
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "wiki:example"}})[1]["result"]["content"] == args["content"]
        older = write("start_refresh", {"source_id": "wiki:example"}, "start-4")[1]["attempt_id"]
        newer = write("start_refresh", {"source_id": "wiki:example"}, "start-5")[1]["attempt_id"]
        stale = dict(args, attempt_id=older, content={"text": "Устаревший ответ"})
        assert write("finish_refresh", stale, "finish-4")[0] == 409
        assert write("finish_refresh", {"attempt_id": newer, "status": "NOT_MODIFIED"}, "finish-5")[0] == 200
        assert state()["gap"] is None and state()["freshness"] == "FRESH"
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM fetch_attempts").fetchone()[0] == 5
    finally:
        stop(process)


def test_large_content_pages_reconstruct_pinned_revision_without_oversized_read(tmp_path):
    process, port = start(tmp_path)
    try:
        original = {"text": "Требование 🧪\n" * 6000}
        request = append(0)
        request["args"]["content"] = original
        assert call(tmp_path, port, request)[0] == 200
        metadata = call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})[1]["result"]
        assert len(json.dumps(metadata, ensure_ascii=False).encode()) < 65536
        assert set(metadata["paged_fields"]) == {"content"}
        assert metadata["paged_fields"]["content"]["encoding"] == "json"
        request["operation_id"] = "changed"
        request["args"]["content"] = {"text": "Новая редакция"}
        assert call(tmp_path, port, request)[0] == 200
        chunks, offset = [], 0
        while offset is not None:
            status, page = call(tmp_path, port, {"action": "read_part", "session_id": "reader",
                "args": {"item_id": "item-0", "revision": 1, "field": "content", "offset": offset}})
            assert status == 200
            assert len(json.dumps(page, ensure_ascii=False).encode()) <= 65536
            result = page["result"]
            chunks.append(result["text"])
            offset = result["next_offset"]
            assert result["ordinal"] == 1
        assert json.loads("".join(chunks)) == original
        invalid = {"action": "read_part", "args": {"item_id": "item-0", "revision": 1,
                   "field": "content", "limit": 4097}}
        assert call(tmp_path, port, invalid)[0] == 400
    finally:
        stop(process)


def test_interrupted_stage_survives_restart_without_becoming_completed(tmp_path):
    process, port = start(tmp_path)
    def write(action, args, operation):
        return call(tmp_path, port, {"action": action, "args": args,
                                   "operation_id": operation, "session_id": "controller"})
    try:
        assert call(tmp_path, port, append(0))[0] == 200
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1}, "snapshot")[1]["result"]
        run = write("start_stage", {"snapshot_id": snapshot["snapshot_id"], "phase": "analysis",
                                    "obligations": ["review"]}, "start")[1]["result"]["run_id"]
        other_snapshot = write("snapshot", {"scope_id": "function:example", "expected_revision": 1}, "other-snapshot")[1]["result"]
        other_run = write("start_stage", {"snapshot_id": other_snapshot["snapshot_id"], "phase": "analysis",
                                          "obligations": ["review"]}, "other-start")[1]["result"]["run_id"]
        second_run = write("start_stage", {"snapshot_id": snapshot["snapshot_id"], "phase": "analysis",
                                           "obligations": ["review"]}, "second-start")[1]["result"]["run_id"]
        assert write("checkpoint_stage", {"run_id": run, "checkpoint": {
            "next_action": "Проверить источник", "source_sha": "frozen"}, "evidence": {}}, "checkpoint")[0] == 200
        arguments = {"run_id": run, "status": "INTERRUPTED", "reason": "Пауза оператора",
                     "next_action": "Начать новый этап после подтверждения"}
        receipt = write("stop_stage", arguments, "stop")
        assert receipt[0] == 200
        stop(process)
        process, port = start(tmp_path)
        assert write("stop_stage", arguments, "stop") == receipt
        first_page = call(tmp_path, port, {"action": "list_stages", "args": {
            "scope_id": "task:example", "limit": 1}})
        assert first_page[0] == 200
        page = first_page[1]["result"]
        assert len(page["items"]) == 1 and page["next_after"] == page["items"][0]["id"]
        second_page = call(tmp_path, port, {"action": "list_stages", "args": {
            "scope_id": "task:example", "limit": 1, "after": page["next_after"]}})[1]["result"]
        listed = page["items"] + second_page["items"]
        assert {entry["id"] for entry in listed} == {run, second_run}
        assert other_run not in {entry["id"] for entry in listed}
        assert {entry["status"] for entry in listed} == {"ACTIVE", "INTERRUPTED"}
        assert all("checkpoint" not in entry for entry in listed)
        assert second_page["next_after"] is None
        assert call(tmp_path, port, {"action": "list_stages", "args": {"scope_id": "missing"}})[0] == 404
        assert call(tmp_path, port, {"action": "list_stages", "args": {
            "scope_id": "task:example", "limit": 101}})[0] == 400
        state = call(tmp_path, port, {"action": "get_stage", "args": {"run_id": run}})[1]["result"]
        assert state["status"] == "INTERRUPTED"
        assert state["checkpoint"]["source_sha"] == "frozen"
        assert state["checkpoint"]["next_action"] == arguments["next_action"]
        assert write("complete_stage", {"run_id": run, "expected_revision": 1}, "complete")[0] == 409
    finally:
        stop(process)


def test_service_delivery_worker_recovers_receiver_without_blocking_context(tmp_path):
    home = tmp_path / "store"
    telemetry = tmp_path / "telemetry"
    process = subprocess.Popen([sys.executable, str(SERVICE), "--home", str(home),
        "--telemetry-db", str(telemetry / "events.sqlite3"), "--telemetry-interval", "0.1"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        port = json.loads(process.stdout.readline())["port"]
        receipt = call(home, port, append(0))[1]["result"]
        def wait_for(predicate):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                status, body = call(home, port, {"action": "get_delivery_health", "args": {}})
                assert status == 200, body
                if predicate(body["result"]):
                    return body["result"]
                threading.Event().wait(0.02)
            pytest.fail("Фоновая доставка не достигла ожидаемого состояния")
        degraded = wait_for(lambda state: state["status"] == "DEGRADED")
        assert degraded["error_type"] == "OperationalError"
        assert call(home, port, {"action": "pending_events", "args": {}})[1]["result"]["pending_count"] == 1
        # user_version уже опубликован, но setup ещё не закрыл БД и не записал config.json.
        telemetry.mkdir(mode=0o700)
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            db.executescript("CREATE TABLE events (event_id TEXT); PRAGMA user_version=1;")
        previous_check = call(home, port, {"action": "get_delivery_health", "args": {}})[1]["result"]["checked_at"]
        initializing = wait_for(lambda state: state["checked_at"] != previous_check)
        assert initializing["status"] == "DEGRADED"
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='slider_context_references'").fetchone()[0] == 0
        (telemetry / "events.sqlite3").unlink()
        subprocess.run(["node", "-e", "require('./scripts/lib/agent-telemetry.cjs').setup(process.argv[1])",
                        str(telemetry)], cwd=SERVICE.parents[1], check=True, capture_output=True)
        healthy = wait_for(lambda state: state["status"] == "DRAINED" and state["delivered_total"] >= 1)
        assert healthy["error_type"] is None
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            assert db.execute("SELECT store_id, event_id FROM slider_context_references").fetchall() == [
                (receipt["store_id"], receipt["event_id"])]
            assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert call(home, port, {"action": "pending_events", "args": {}})[1]["result"]["pending_count"] == 0
        assert call(home, port, {"action": "read", "args": {"item_id": "item-0"}})[0] == 200
        wait_for(lambda state: state["status"] == "DRAINED" and state["delivered_total"] >= 2)
    finally:
        stop(process)


def test_telemetry_delivery_stores_only_references_and_preserves_failed_queue(tmp_path):
    home = tmp_path / "store"
    telemetry = tmp_path / "telemetry"
    process, port = start(home)
    command = [sys.executable, str(SERVICE.with_name("slider_context_telemetry.py")),
               "--home", str(home), "--telemetry-db", str(telemetry / "events.sqlite3")]
    try:
        receipt = call(home, port, append(0))[1]["result"]
        assert subprocess.run(command, capture_output=True).returncode != 0
        pending = {"action": "pending_events", "args": {}}
        assert call(home, port, pending)[1]["result"]["pending_count"] == 1
        subprocess.run(["node", "-e",
                        "require('./scripts/lib/agent-telemetry.cjs').setup(process.argv[1])",
                        str(telemetry)], cwd=SERVICE.parents[1], check=True, capture_output=True)
        assert subprocess.run(command, capture_output=True).returncode == 0
        assert call(home, port, pending)[1]["result"]["pending_count"] == 0
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            columns = [row[1] for row in db.execute("PRAGMA table_info(slider_context_references)")]
            assert columns == ["store_id", "event_id", "session_id", "format_version", "registered_at"]
            row = db.execute("SELECT store_id, event_id, session_id, format_version FROM slider_context_references").fetchone()
            assert row == (receipt["store_id"], receipt["event_id"], "client-0", 1)
            assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        # Потерянное подтверждение: повторная выдача уже принятой ссылки.
        with sqlite3.connect(home / "context.sqlite3") as db:
            db.execute("UPDATE outbox SET delivered_at=NULL")
        assert subprocess.run(command, capture_output=True).returncode == 0
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM slider_context_references").fetchone()[0] == 1
        assert call(home, port, {"action": "get_event", "args": {
            "store_id": row[0], "event_id": row[1]}})[0] == 200
        resolved = subprocess.run(command + ["--resolve"], capture_output=True, text=True, check=True)
        entries = json.loads(resolved.stdout)["references"]
        assert entries[0]["status"] == "RESOLVED"
        assert entries[0]["event"]["id"] == receipt["event_id"]
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            db.execute("INSERT INTO slider_context_references VALUES (?, ?, ?, ?, ?)",
                       (receipt["store_id"], "missing-event", "client-0", 1, "9999"))
        resolved = subprocess.run(command + ["--resolve"], capture_output=True, text=True, check=True)
        assert [r["status"] for r in json.loads(resolved.stdout)["references"]] == ["RESOLVED", "UNKNOWN"]
        first = json.loads(subprocess.run(command + ["--resolve", "--limit", "1"],
                                         capture_output=True, text=True, check=True).stdout)
        second = json.loads(subprocess.run(command + ["--resolve", "--limit", "1", "--after",
                                           str(first["next_after"])], capture_output=True,
                                           text=True, check=True).stdout)
        assert first["references"][0]["event_id"] == receipt["event_id"]
        assert second["references"][0]["event_id"] == "missing-event"
        assert second["next_after"] is None
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            db.execute("INSERT INTO slider_context_references VALUES (?, ?, ?, ?, ?)",
                       ("different-store", "foreign-event", "client-0", 1, "9999"))
        filtered = json.loads(subprocess.run(command + ["--resolve", "--store-id", receipt["store_id"]],
                                             capture_output=True, text=True, check=True).stdout)
        assert [entry["event_id"] for entry in filtered["references"]] == [receipt["event_id"], "missing-event"]
        with sqlite3.connect(telemetry / "events.sqlite3") as db:
            db.execute("DELETE FROM slider_context_references WHERE store_id='different-store'")
        stop(process)
        resolved = subprocess.run(command + ["--resolve"], capture_output=True, text=True, check=True)
        assert [r["status"] for r in json.loads(resolved.stdout)["references"]] == ["UNAVAILABLE", "UNAVAILABLE"]
        process, port = start(home)
        for number in range(1, 6):
            assert call(home, port, append(number))[0] == 200
        limited = json.loads(subprocess.run(command + ["--drain", "--limit", "2", "--max-pages", "1"],
                                            capture_output=True, text=True, check=True).stdout)
        assert limited == {"status": "BACKLOG", "delivered": 2, "pages": 1, "pending_after": 3}
        drained = json.loads(subprocess.run(command + ["--drain", "--limit", "2"],
                                            capture_output=True, text=True, check=True).stdout)
        assert drained == {"status": "DRAINED", "delivered": 3, "pages": 2, "pending_after": 0}
        expiry = {"action": "expire_events", "operation_id": "retention", "session_id": "maintenance",
                  "args": {"event_ids": [receipt["event_id"]],
                           "before": datetime.now(timezone.utc).isoformat(), "reason": "Срок хранения завершён"}}
        expiry["args"]["before"] = "2000-01-01T00:00:00+00:00"
        assert call(home, port, expiry)[0] == 409
        expiry["args"]["before"] = datetime.now(timezone.utc).isoformat()
        expiry["args"]["event_ids"].append("unknown-event")
        assert call(home, port, expiry)[0] == 404
        assert call(home, port, {"action": "get_event", "args": {
            "store_id": receipt["store_id"], "event_id": receipt["event_id"]}})[0] == 200
        expiry["args"]["event_ids"].pop()
        expired = call(home, port, expiry)
        assert expired[0] == 200
        assert call(home, port, expiry) == expired
        assert call(home, port, append(0))[1]["result"] == receipt
        stop(process)
        process, port = start(home)
        resolved = json.loads(subprocess.run(command + ["--resolve"], capture_output=True,
                                              text=True, check=True).stdout)["references"]
        assert resolved[0] == {"store_id": receipt["store_id"], "event_id": receipt["event_id"], "status": "EXPIRED"}
        assert resolved[1]["status"] == "UNKNOWN"
        with sqlite3.connect(home / "context.sqlite3") as db:
            assert db.execute("SELECT 1 FROM events WHERE id=?", (receipt["event_id"],)).fetchone() is None
            assert db.execute("SELECT COUNT(*) FROM event_tombstones").fetchone()[0] == 1
    finally:
        stop(process)


def test_outbox_replays_references_and_acknowledges_only_exact_store(tmp_path):
    home = tmp_path / "store"
    process, port = start(home)
    try:
        receipt = call(home, port, append(0))[1]["result"]
        request = {"action": "pending_events", "args": {"limit": 1}}
        first = call(home, port, request)[1]["result"]
        assert first == {"pending_count": 1, "references": [{
            "store_id": receipt["store_id"], "event_id": receipt["event_id"],
            "session_id": "client-0", "format_version": 1}]}
        stop(process)
        process, port = start(home)
        assert call(home, port, request)[1]["result"] == first
        expiry = {"action": "expire_events", "operation_id": "pending-retention", "session_id": "maintenance",
                  "args": {"event_ids": [receipt["event_id"]],
                           "before": datetime.now(timezone.utc).isoformat(), "reason": "Проверка очереди"}}
        assert call(home, port, expiry)[0] == 409
        assert call(home, port, request)[1]["result"] == first
        ack = {"action": "acknowledge_events", "args": {
            "store_id": "another-store", "event_ids": [receipt["event_id"]]}}
        assert call(home, port, ack)[0] == 409
        ack["args"]["store_id"] = receipt["store_id"]
        ack["args"]["event_ids"].append("unknown-event")
        assert call(home, port, ack)[0] == 404
        assert call(home, port, request)[1]["result"] == first
        ack["args"]["event_ids"].pop()
        confirmed = call(home, port, ack)
        assert confirmed[0] == 200
        assert call(home, port, ack) == confirmed
        assert call(home, port, request)[1]["result"] == {"pending_count": 0, "references": []}
        assert call(home, port, {"action": "get_event", "args": {
            "store_id": receipt["store_id"], "event_id": receipt["event_id"]}})[0] == 200
        snapshot = call(home, port, {"action": "snapshot", "operation_id": "pin",
            "session_id": "controller", "args": {"scope_id": "task:example", "expected_revision": 1}})[1]["result"]
        assert call(home, port, {"action": "start_stage", "operation_id": "active",
            "session_id": "controller", "args": {"snapshot_id": snapshot["snapshot_id"],
            "phase": "context-review", "obligations": ["review"]}})[0] == 200
        assert call(home, port, expiry) == (409, {"error": "UNFINISHED_STAGES_RETAIN_EVENTS"})
    finally:
        stop(process)


def test_binary_reference_is_pinned_and_missing_blob_cannot_commit(tmp_path):
    home = tmp_path / "store"
    artifact = tmp_path / "image.bin"
    artifact.write_bytes(b"\x00\xff" * 1000)
    uploaded = subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_blobs.py")),
                               "put", str(artifact), "--home", str(home)],
                              capture_output=True, text=True, check=True)
    blob = json.loads(uploaded.stdout)
    process, port = start(home)
    try:
        request = append(0)
        request["args"]["blob_hashes"] = [blob["sha256"]]
        accepted = call(home, port, request)
        assert accepted[0] == 200
        changed = append(0)
        changed["operation_id"] = "next-revision"
        assert call(home, port, changed)[0] == 200
        old = call(home, port, {"action": "read", "args": {"item_id": "item-0", "revision": 1}})[1]["result"]
        assert old["blobs"] == [{"hash": blob["sha256"], "size": 2000, "path": blob["path"]}]
        current = call(home, port, {"action": "read", "args": {"item_id": "item-0"}})[1]["result"]
        assert current["blobs"] == []
        missing = append(1)
        missing["args"]["blob_hashes"] = ["0" * 64]
        assert call(home, port, missing)[0] == 400
        assert call(home, port, {"action": "read", "args": {"item_id": "item-1"}})[0] == 404
        backup = subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_backup.py")),
                                 "backup", str(tmp_path / "unsafe.sqlite3"), "--home", str(home)],
                                capture_output=True, text=True)
        assert backup.returncode != 0
        assert not (tmp_path / "unsafe.sqlite3").exists()
        bundle = tmp_path / "complete.zip"
        command = [sys.executable, str(SERVICE.with_name("slider_context_backup.py"))]
        subprocess.run(command + ["backup-bundle", str(bundle), "--home", str(home)],
                       capture_output=True, text=True, check=True)
        restored = tmp_path / "restored"
        subprocess.run(command + ["restore-bundle", str(bundle), "--home", str(restored)],
                       capture_output=True, text=True, check=True)
        assert (restored / blob["path"]).read_bytes() == artifact.read_bytes()
        restored_process, restored_port = start(restored)
        try:
            assert call(restored, restored_port, request) == accepted
            restored_old = call(restored, restored_port, {
                "action": "read", "args": {"item_id": "item-0", "revision": 1}})[1]["result"]
            assert restored_old["blobs"] == old["blobs"]
        finally:
            stop(restored_process)
        corrupted = tmp_path / "corrupt.zip"
        with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(corrupted, "w") as target:
            for name in source.namelist():
                target.writestr(name, b"damaged" if name.startswith("blobs/") else source.read(name))
        rejected = tmp_path / "rejected"
        result = subprocess.run(command + ["restore-bundle", str(corrupted), "--home", str(rejected)],
                                capture_output=True, text=True)
        assert result.returncode != 0
        assert not (rejected / "context.sqlite3").exists()
        # Правильный SHA архива не заменяет проверку внешних ключей SQLite.
        invalid_db = tmp_path / "invalid.sqlite3"
        with zipfile.ZipFile(bundle) as source:
            invalid_db.write_bytes(source.read("context.sqlite3"))
            manifest = json.loads(source.read("manifest.json"))
        with sqlite3.connect(invalid_db) as db:
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("UPDATE revision_blobs SET blob_hash=?", ("0" * 64,))
        invalid_bytes = invalid_db.read_bytes()
        manifest["database"] = [hashlib.sha256(invalid_bytes).hexdigest(), len(invalid_bytes)]
        invalid_archive = tmp_path / "invalid-fk.zip"
        with zipfile.ZipFile(bundle) as source, zipfile.ZipFile(invalid_archive, "w") as target:
            for name in source.namelist():
                content = (invalid_bytes if name == "context.sqlite3" else
                           json.dumps(manifest).encode() if name == "manifest.json" else source.read(name))
                target.writestr(name, content)
        invalid_home = tmp_path / "invalid-home"
        result = subprocess.run(command + ["restore-bundle", str(invalid_archive), "--home", str(invalid_home)],
                                capture_output=True, text=True)
        assert result.returncode != 0 and "BACKUP_INVALID" in result.stderr
        assert not (invalid_home / "context.sqlite3").exists()
        # Такой же дефект в исходнике не должен публиковать backup.
        with sqlite3.connect(restored / "context.sqlite3") as db:
            db.execute("UPDATE revision_blobs SET blob_hash=?", ("0" * 64,))
        invalid_backup = tmp_path / "invalid-backup.zip"
        result = subprocess.run(command + ["backup-bundle", str(invalid_backup), "--home", str(restored)],
                                capture_output=True, text=True)
        assert result.returncode != 0 and "BACKUP_INVALID" in result.stderr
        assert not invalid_backup.exists()
        (home / blob["path"]).unlink()
        assert call(home, port, request) == accepted
    finally:
        stop(process)


def test_legacy_cli_import_replays_and_preserves_unread_source_gap(tmp_path):
    source = tmp_path / "legacy"
    source.mkdir()
    artifact = source / "wiki.txt"
    artifact.write_text("Проверенное требование", encoding="utf-8")
    manifest = source / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "task_id": 123, "sources": [
        {"id": "wiki", "path": "wiki.txt", "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()},
        {"id": "missing", "path": "missing.txt", "sha256": "0" * 64},
    ]}))
    identities = source / "identities.json"
    identities.write_text(json.dumps({"wiki": "wiki:org:page", "missing": "attachment:123:1"}))
    home = tmp_path / "store"
    process, port = start(home)
    try:
        command = [sys.executable, str(SERVICE.with_name("slider_context_import.py")),
                   str(manifest), "--source-root", str(source), "--apply", "--identities",
                   str(identities), "--home", str(home)]
        first = subprocess.run(command, capture_output=True, text=True)
        second = subprocess.run(command, capture_output=True, text=True)
        assert first.returncode == second.returncode == 2
        result = json.loads(first.stdout)
        assert result["imported"] is True
        assert result["receipt"] == json.loads(second.stdout)["receipt"]
        status, content = call(home, port, {"action": "read", "args": {"item_id": "wiki:org:page"}})
        assert status == 200
        assert content["result"]["content"] == {"text": "Проверенное требование"}
        observation = "legacy-observation:" + result["manifest_sha256"]
        status, observed = call(home, port, {"action": "read", "args": {"item_id": observation}})
        assert status == 200
        assert observed["result"]["content"]["sources"][1]["gaps"] == ["ARTIFACT_MISSING"]
        assert call(home, port, {"action": "read", "args": {"item_id": "attachment:123:1"}})[0] == 404
    finally:
        stop(process)


def test_legacy_identity_plan_and_import_exclude_bitrix_transport_secrets(tmp_path, monkeypatch):
    source = tmp_path / "legacy"
    source.mkdir()
    # Канонический портал и маршрут берутся из того же публичного контракта reader.
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    from bitrix_readonly_intake import resolve_task_id
    task_url = resolve_task_id(123).canonical_url
    marker = "signed-transport-canary"
    artifact = source / "bitrix.json"
    artifact.write_text(json.dumps({"task_id": 123, "url": task_url, "title": "Карточка",
        "description": "Требование", "chat_status": "complete", "messages": [],
        "attachments": [{"object_id": "file-1", "name": "image.png",
                         "href": "https://example.invalid/?token=" + marker}],
        "links": [{"kind": "FIGMA", "url": "https://www.figma.com/design/abc/mock?node-id=1-2"}]}))
    manifest = source / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "task_id": 123, "task_url": task_url,
        "sources": [{"id": "bitrix:card", "kind": "BITRIX_CARD", "path": "bitrix.json",
                     "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()},
                    {"id": "figma:1:2", "kind": "FIGMA_DESIGN", "path": None},
                    {"id": "unknown", "kind": "FIGMA_DESIGN", "path": None}]}))
    importer = [sys.executable, str(SERVICE.with_name("slider_context_import.py")),
                str(manifest), "--source-root", str(source)]
    planned = subprocess.run(importer + ["--plan-identities"], capture_output=True, text=True)
    assert planned.returncode == 2, planned.stderr
    plan = json.loads(planned.stdout)["identity_plan"]
    assert plan["identities"]["figma:1:2"] == "figma:abc:1:2"
    assert plan["unresolved"] == [{"source_id": "unknown", "gap": "SOURCE_IDENTITY_UNKNOWN"}]
    identities = source / "identities.json"
    identities.write_text(json.dumps(plan["identities"]))
    home = tmp_path / "store"
    process, port = start(home)
    try:
        command = importer + ["--apply", "--identities", str(identities),
                              "--retain-unresolved", "--home", str(home)]
        first = subprocess.run(command, capture_output=True, text=True)
        replay = subprocess.run(command, capture_output=True, text=True)
        assert first.returncode == replay.returncode == 2, first.stderr
        result = json.loads(first.stdout)
        assert result["imported"] is True
        assert result["receipt"] == json.loads(replay.stdout)["receipt"]
        item_id = plan["identities"]["bitrix:card"]
        content = call(home, port, {"action": "read", "args": {"item_id": item_id}})[1]["result"]["content"]
        assert content["description"] == "Требование"
        assert content["coverage"]["attachment_content"] == "NOT_READ"
        with sqlite3.connect(home / "context.sqlite3") as db:
            stored = " ".join(row[0] for row in db.execute("SELECT body FROM contents"))
            assert marker not in stored and "SOURCE_IDENTITY_UNKNOWN" in stored
            assert db.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0
    finally:
        stop(process)


def test_import_is_atomic_and_shared_content_keeps_each_observation(tmp_path):
    process, port = start(tmp_path)
    try:
        record = {"item_id": "source:shared", "content": {"text": "Требование"},
                  "provenance": {"manifest": "first"}}
        request = {"operation_id": "import-first", "session_id": "importer",
                   "action": "import_records", "args": {"scope_id": "task:first", "records": [record]}}
        status, first = call(tmp_path, port, request)
        assert status == 200
        assert call(tmp_path, port, request)[1] == first
        request["operation_id"] = "import-second"
        request["args"]["scope_id"] = "task:second"
        record["provenance"] = {"manifest": "second"}
        status, second = call(tmp_path, port, request)
        assert status == 200
        assert first["result"]["records"][0]["revision_id"] == second["result"]["records"][0]["revision_id"]
        assert second["result"]["records"][0]["provenance"] == {"manifest": "second"}
        request["operation_id"] = "import-conflict"
        request["args"]["records"] = [
            {"item_id": "source:new", "content": "Новое", "provenance": {"manifest": "third"}},
            {**record, "content": "Конфликтующая редакция"},
        ]
        assert call(tmp_path, port, request)[0] == 409
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "source:new"}})[0] == 404
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] == 2
    finally:
        stop(process)


def test_shared_source_link_does_not_copy_revision_or_invalidate_existing_scope(tmp_path):
    process, port = start(tmp_path)
    try:
        original = call(tmp_path, port, append(0))[1]["result"]
        link = {"operation_id": "link", "session_id": "other", "action": "link",
                "args": {"item_id": "item-0", "scopes": ["task:other"], "expected_revision": 1}}
        assert call(tmp_path, port, link)[0] == 200
        link["operation_id"] = "link-again"
        assert call(tmp_path, port, link)[1]["result"]["linked_scopes"] == []
        for scope in ("task:example", "task:other"):
            result = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": scope}})[1]["result"]
            assert result["state"]["scope_revision"] == 1
            assert [item["id"] for item in result["items"]] == [original["revision_id"]]
        link["operation_id"] = "stale-link"
        link["args"]["expected_revision"] = 2
        assert call(tmp_path, port, link)[0] == 409
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 1
    finally:
        stop(process)


def test_independent_clone_changes_identity_and_invalidates_active_work(tmp_path):
    home, cloned = tmp_path / "original", tmp_path / "clone"
    command = [sys.executable, str(SERVICE.with_name("slider_context_backup.py"))]
    process, port = start(home)
    clone_process = None
    def write(action, args, operation):
        return call(home, port, {"action": action, "args": args,
            "operation_id": operation, "session_id": "owner"})[1]["result"]
    try:
        original = call(home, port, append(0))[1]["result"]
        attempt = write("start_refresh", {"source_id": "item-0"}, "fetch")["attempt_id"]
        write("finish_refresh", {"attempt_id": attempt, "status": "NOT_MODIFIED"}, "checked")
        snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1}, "snapshot")
        run = write("start_stage", {"snapshot_id": snapshot["snapshot_id"], "phase": "analysis",
            "obligations": ["review"], "required_sources": ["item-0"]}, "stage")
        archive = tmp_path / "bundle.zip"
        subprocess.run(command + ["backup-bundle", str(archive), "--home", str(home)], check=True,
                       capture_output=True)
        result = subprocess.run(command + ["clone-bundle", str(archive), "--home", str(cloned)],
                                check=True, capture_output=True, text=True)
        receipt = json.loads(result.stdout)
        assert receipt["store_id"] != original["store_id"]
        assert receipt["lineage"]["parent_store_id"] == original["store_id"]
        clone_process, clone_port = start(cloned)
        replay = call(cloned, clone_port, append(0))[1]["result"]
        assert replay == dict(original, store_id=receipt["store_id"])
        assert call(home, port, append(0))[1]["result"] == original
        stage = call(cloned, clone_port, {"action": "get_stage", "args": {"run_id": run["run_id"]}})[1]["result"]
        assert stage["status"] == "INTERRUPTED"
        assert stage["checkpoint"]["reason"] == "STORE_CLONED_RECHECK_REQUIRED"
        source = call(cloned, clone_port, {"action": "get_source", "args": {"source_id": "item-0"}})[1]["result"]
        assert source["freshness"] == "UNKNOWN" and source["last_successful_check"] is None
        assert call(home, port, {"action": "get_source", "args": {"source_id": "item-0"}})[1]["result"]["freshness"] == "FRESH"
        assert call(cloned, clone_port, {"action": "get_event", "args": {
            "store_id": original["store_id"], "event_id": original["event_id"]}})[0] == 404
        assert call(cloned, clone_port, {"action": "get_event", "args": {
            "store_id": receipt["store_id"], "event_id": original["event_id"]}})[0] == 200
        assert call(cloned, clone_port, append(1))[0] == 200
        assert call(home, port, {"action": "read", "args": {"item_id": "item-1"}})[0] == 404
    finally:
        if clone_process is not None:
            stop(clone_process)
        stop(process)


def test_online_backup_restores_identity_and_pinned_revision(tmp_path):
    home, restored = tmp_path / "original", tmp_path / "restored"
    backup = tmp_path / "backup.sqlite3"
    command = [sys.executable, str(SERVICE.with_name("slider_context_backup.py"))]
    process, port = start(home)
    try:
        original = call(home, port, append(0))[1]["result"]
        snapshot = call(home, port, {"operation_id": "snapshot", "session_id": "owner",
            "action": "snapshot", "args": {"scope_id": "task:example", "expected_revision": 1}})[1]["result"]
        subprocess.run(command + ["backup", str(backup), "--home", str(home)], check=True,
                       capture_output=True, text=True)
        assert subprocess.run(command + ["restore", str(backup), "--home", str(home)],
                              capture_output=True).returncode != 0
    finally:
        stop(process)
    subprocess.run(command + ["restore", str(backup), "--home", str(restored)], check=True,
                   capture_output=True, text=True)
    process, port = start(restored)
    try:
        assert call(restored, port, append(0))[1]["result"] == original
        pinned = call(restored, port, {"action": "list_context",
            "args": {"snapshot_id": snapshot["snapshot_id"]}})[1]["result"]
        assert [item["id"] for item in pinned["items"]] == [original["revision_id"]]
        assert pinned["read_receipt"]["store_id"] == original["store_id"]
    finally:
        stop(process)
    assert subprocess.run(command + ["restore", str(backup), "--home", str(restored)],
                          capture_output=True).returncode != 0


def test_concurrent_acknowledgements_survive_crash_and_retry(tmp_path):
    process, port = start(tmp_path)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as clients:
            results = list(clients.map(lambda n: call(tmp_path, port, append(n)), range(40)))
        assert all(status == 200 for status, _ in results)
        assert len({body["result"]["event_id"] for _, body in results}) == 40
    finally:
        stop(process)
    process, port = start(tmp_path)
    try:
        assert call(tmp_path, port, append(0)) == results[0]
        conflicting = append(0)
        conflicting["args"]["content"] = "Другие данные"
        assert call(tmp_path, port, conflicting)[0] == 409
        for number in range(40):
            status, body = call(tmp_path, port, {"action": "read", "args": {"item_id": f"item-{number}"}})
            assert status == 200
            assert body["result"]["provenance"] == {"source": f"observation-{number}"}
        # Проверяется независимый инвариант атомарного журнала и дедупликации.
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT COUNT(*) FROM contents").fetchone()[0] == 1
            assert db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0] == 40
            assert db.execute("SELECT COUNT(*) FROM events JOIN outbox ON events.id=outbox.event_id WHERE kind='context.append.committed'").fetchone()[0] == 40
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        stop(process)


def test_conflicting_revision_rolls_back_and_snapshot_keeps_original(tmp_path):
    process, port = start(tmp_path)
    try:
        assert call(tmp_path, port, append(0))[0] == 200
        _, observed = call(tmp_path, port, {"action": "read", "session_id": "reader-session",
                                          "args": {"item_id": "item-0"}})
        read_receipt = observed["result"]["read_receipt"]
        snapshot = {"operation_id": "snapshot", "session_id": "client-1", "action": "snapshot",
                    "args": {"scope_id": "task:example", "expected_revision": 1}}
        status, saved = call(tmp_path, port, snapshot)
        assert status == 200
        update = append(0)
        update["operation_id"] = "update"
        update["args"].update(content="Новая редакция", expected_revision=0)
        assert call(tmp_path, port, update)[0] == 409
        update["args"]["expected_revision"] = 1
        assert call(tmp_path, port, update)[0] == 200
        status, frozen = call(tmp_path, port, {"action": "list_context", "args": {
            "snapshot_id": saved["result"]["snapshot_id"]}})
        assert status == 200
        assert frozen["result"]["items"][0]["ordinal"] == 1
        status, current = call(tmp_path, port, {"action": "list_context", "args": {"scope_id": "function:example"}})
        assert status == 200
        assert current["result"]["items"][0]["ordinal"] == 2
        assert current["result"]["state"]["scope_revision"] == 2
        for query, expected_count in [("Общее требование", 0), ("Новая редакция", 1)]:
            status, found = call(tmp_path, port, {"action": "search", "args": {
                "query": query, "scope_id": "task:example"}})
            assert status == 200
            assert len(found["result"]["items"]) == expected_count
        status, event = call(tmp_path, port, {"action": "get_event", "args": {
            "store_id": saved["result"]["store_id"], "event_id": saved["result"]["event_id"]}})
        assert status == 200
        assert event["result"]["detail"]["snapshot_id"] == saved["result"]["snapshot_id"]
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            row = db.execute("SELECT r.ordinal FROM snapshot_items AS s JOIN revisions AS r ON r.id=s.revision_id WHERE s.snapshot_id=?",
                             (saved["result"]["snapshot_id"],)).fetchone()
            assert row == (1,)
            assert db.execute("SELECT COUNT(*) FROM events WHERE kind != 'context.read'").fetchone()[0] == 3
        status, event = call(tmp_path, port, {"action": "get_event", "args": read_receipt})
        assert status == 200
        assert event["result"]["session_id"] == "reader-session"
        assert event["result"]["detail"] == {
            "action": "read", "revision_ids": [observed["result"]["id"]], "attribution": "DECLARED"}
    finally:
        stop(process)


def test_client_retains_unacknowledged_write_and_drains_after_restart(tmp_path):
    process, port = start(tmp_path)
    stop(process)
    command = [sys.executable, str(CLIENT), "--home", str(tmp_path), "--port", str(port)]
    failed = subprocess.run(command, input=json.dumps(append(7)), capture_output=True, text=True, timeout=15)
    assert failed.returncode == 1
    assert len(list((tmp_path / "spool").glob("*.json"))) == 1
    process, port = start(tmp_path)
    try:
        command[-1] = str(port)
        pending_name = next((tmp_path / "spool").glob("*.json")).name
        delivered = subprocess.run(command + ["--drain", "--task-id", "example"],
                                   capture_output=True, text=True, timeout=15)
        assert delivered.returncode == 0, delivered.stderr
        assert json.loads(delivered.stdout) == {
            "preview": {
                "count": 1,
                "owners": ["example"],
                "entries": [pending_name],
            },
            "delivered": 1,
        }
        assert list((tmp_path / "spool").glob("*.json")) == []
        status, body = call(tmp_path, port, {"action": "read", "args": {"item_id": "item-7"}})
        assert status == 200
        assert body["result"]["provenance"] == {"source": "observation-7"}
    finally:
        stop(process)


def test_parallel_client_retries_keep_conflicting_payload_pending(tmp_path):
    process, port = start(tmp_path)
    try:
        command = [sys.executable, str(CLIENT), "--home", str(tmp_path)]
        def send(payload):
            return subprocess.run(command, input=json.dumps(payload),
                                  capture_output=True, text=True, timeout=15)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(send, [append(0) for _ in range(24)]))
        assert all(result.returncode == 0 for result in results)
        assert len({json.loads(result.stdout)["result"]["event_id"] for result in results}) == 1
        conflicting = append(0)
        conflicting["args"]["content"] = "Неподтверждённое изменение"
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            accepted, rejected = list(pool.map(send, [append(0), conflicting]))
        assert accepted.returncode == 0
        assert rejected.returncode == 1
        failure = json.loads(rejected.stderr)
        assert failure["http_status"] == 409
        assert failure["error_code"] == "IDEMPOTENCY_CONFLICT"
        assert failure["retryable"] is False
        pending = list((tmp_path / "spool").glob("*.json"))
        assert len(pending) == 1
        assert json.loads(pending[0].read_text()) == conflicting
        assert call(tmp_path, port, {"action": "read", "args": {"item_id": "item-0"}})[1]["result"]["ordinal"] == 1
    finally:
        stop(process)


def test_client_drain_continues_after_nonretryable_entry(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    import io
    import slider_context_client

    spool = tmp_path / "spool"
    spool.mkdir()
    blocked = {"action": "blocked", "args": {"item_id": "blocked-item"}}
    healthy = {"action": "healthy", "args": {"item_id": "healthy-item"}}
    (spool / "a.json").write_text(json.dumps(blocked))
    healthy_path = spool / "b.json"
    healthy_path.write_text(json.dumps(healthy))
    delivered = []

    def send(payload):
        if payload == blocked:
            raise urllib.error.HTTPError(
                "http://127.0.0.1/context", 413, "Too large", {},
                io.BytesIO(b'{"error":"INVALID_REQUEST_SIZE: fixture"}'))
        delivered.append(payload)
        healthy_path.unlink()

    client = slider_context_client.Client(tmp_path, 1234)
    monkeypatch.setattr(client, "send", send)
    result = client.drain(item_ids=["blocked-item", "healthy-item"])

    assert delivered == [healthy]
    assert result["delivered"] == 1 and result["pending"] == 1
    assert result["failed"] == [{
        "entry": "a.json", "error_type": "HTTPError", "http_status": 413,
        "error_code": "INVALID_REQUEST_SIZE", "retryable": False}]
    assert [path.name for path in spool.glob("*.json")] == ["a.json"]


def test_stage_requires_persisted_evidence_and_rejects_stale_snapshot(tmp_path):
    process, port = start(tmp_path)
    try:
        def write(action, args, key):
            return call(tmp_path, port, {"action": action, "args": args,
                "operation_id": key, "session_id": "stage-client"})

        _, item = call(tmp_path, port, append(0))
        _, snapshot = write("snapshot", {"scope_id": "task:example", "expected_revision": 1}, "snap")
        run_args = {"snapshot_id": snapshot["result"]["snapshot_id"],
                    "phase": "context-review", "obligations": ["source-evidence"]}
        _, run = write("start_stage", run_args, "start")
        run_id = run["result"]["run_id"]
        completion = {"run_id": run_id, "expected_revision": 1}
        assert write("complete_stage", completion, "missing")[0] == 409
        checkpoint = {"run_id": run_id, "checkpoint": {"next_action": "Ожидать testing"},
                      "evidence": {"source-evidence": [999999]}}
        assert write("checkpoint_stage", checkpoint, "bad-evidence")[0] == 400
        checkpoint["evidence"]["source-evidence"] = [item["result"]["revision_id"]]
        assert write("checkpoint_stage", checkpoint, "checkpoint")[0] == 200
        assert write("complete_stage", completion, "complete")[0] == 200
        _, stale = write("start_stage", run_args, "stale-start")
        checkpoint["run_id"] = stale["result"]["run_id"]
        assert write("checkpoint_stage", checkpoint, "stale-checkpoint")[0] == 200
        assert call(tmp_path, port, append(1))[0] == 200
        assert write("complete_stage", {"run_id": stale["result"]["run_id"],
                     "expected_revision": 1}, "stale-complete")[0] == 409
        with sqlite3.connect(tmp_path / "context.sqlite3") as db:
            assert db.execute("SELECT status FROM stage_runs WHERE id=?", (stale["result"]["run_id"],)).fetchone() == ("ACTIVE",)
        _, refreshed = write("snapshot", {"scope_id": "task:example", "expected_revision": 2}, "new-snap")
        rebase = {"run_id": checkpoint["run_id"], "expected_snapshot_id": run_args["snapshot_id"],
                  "snapshot_id": refreshed["result"]["snapshot_id"]}
        assert write("rebase_stage", rebase, "rebase")[0] == 200
        assert write("rebase_stage", rebase, "competing-rebase")[0] == 409
        status, resumed = call(tmp_path, port, {"action": "get_stage", "args": {"run_id": checkpoint["run_id"]}})
        assert status == 200
        assert resumed["result"]["checkpoint"] is None
        assert resumed["result"]["evidence"] == []
        completion = {"run_id": checkpoint["run_id"], "expected_revision": 2}
        assert write("complete_stage", completion, "unreviewed")[0] == 409
        assert write("checkpoint_stage", checkpoint, "reviewed-checkpoint")[0] == 200
        assert write("complete_stage", completion, "reviewed-complete")[0] == 200
    finally:
        stop(process)


def test_two_stdio_sessions_share_service_and_reject_second_service(tmp_path):
    process, port = start(tmp_path)
    try:
        duplicate = subprocess.run([sys.executable, str(SERVICE), "--home", str(tmp_path)],
                                   capture_output=True, text=True, timeout=10)
        assert duplicate.returncode != 0
        assert '"READY"' not in duplicate.stdout
        payload = append(9)
        arguments = dict(payload["args"], operation_id=payload["operation_id"], session_id="mcp-one")
        messages = [
            {"name": "slider_context_append", "arguments": arguments},
            {"name": "slider_context_read", "arguments": {"item_id": "item-9"}},
        ]
        responses = []
        for params in messages:
            result = subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_mcp.py"))],
                input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}) + "\n",
                capture_output=True, text=True, timeout=20,
                env=dict(os.environ, SLIDER_CONTEXT_HOME=str(tmp_path)))
            assert result.returncode == 0, result.stderr
            response = json.loads(result.stdout)["result"]
            assert response["isError"] is False, response
            responses.append(json.loads(response["content"][0]["text"]))
        assert responses[0]["revision"] == 1
        assert responses[1]["content"] == {"text": "Общее требование"}
        assert responses[1]["provenance"] == {"source": "observation-9"}
        arguments["content"] = "Конфликтующая редакция"
        rejected = subprocess.run([sys.executable, str(SERVICE.with_name("slider_context_mcp.py"))],
            input=json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                              "params": {"name": "slider_context_append", "arguments": arguments}}) + "\n",
            capture_output=True, text=True, timeout=20,
            env=dict(os.environ, SLIDER_CONTEXT_HOME=str(tmp_path)))
        failure = json.loads(rejected.stdout)["result"]
        assert failure["isError"] is True
        assert "IDEMPOTENCY_CONFLICT (HTTP 409)" in failure["content"][0]["text"]
    finally:
        stop(process)


def test_reviewed_media_accepts_top_level_task_file_ids(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SERVICE.parent))
    import slider_context_collect

    payload = b"reviewed"
    media = tmp_path / "media.bin"
    media.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    manifest = tmp_path / "reviewed-manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1, "task_id": 29040, "url": "https://example.invalid/tasks/29040",
        "files": [{"source": "TASK_FILE", "object_id": "7", "status": "downloaded",
                   "local_path": media.name, "sha256": digest}],
    }))
    raw = {
        "url": "https://example.invalid/tasks/29040",
        "attachments_status": "incomplete_task_files",
        "task_fields": {"fileIds": None},
        "task_file_ids": [7],
        "attachments": [],
        "chat_id": "",
    }
    review = slider_context_collect.verify_reviewed_media(manifest, raw, "29040", raw["url"], 2049)
    assert review["bitrix_revision_id"] == 2049
    assert review["files"] == [{"source": "TASK_FILE", "object_id": "7", "sha256": digest}]
