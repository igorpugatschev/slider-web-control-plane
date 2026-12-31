"""Контракт изолированного синтетического канала, без продуктовых данных."""

import importlib.util
from pathlib import Path
import unittest
import copy
import json
import subprocess
import sys
import tempfile


spec = importlib.util.spec_from_file_location(
    "synthetic_gate", Path(__file__).resolve().parents[1] / "synthetic-request-gate.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class SyntheticGateTests(unittest.TestCase):
    def test_receiver_accounts_for_each_attempt_and_rejects_canaries(self):
        result = gate.run_milestone()
        self.assertEqual(result["forwarded_bytes"], 449)
        self.assertEqual(result["byte_difference"], 0)
        self.assertEqual(len(result["receiver_receipts"]), 3)
        denied = [row for row in result["attempts"] if row["decision"] == "DENY"]
        self.assertEqual(len(denied), 43)
        self.assertTrue(all(row["bytes"] == 0 for row in denied))
        self.assertFalse(result["production_egress_proven"])
        self.assertEqual(result["model_requests"], 0)

    def test_optimized_execution_keeps_all_attempts_and_checks(self):
        script = str(Path(gate.__file__))
        outputs = [json.loads(subprocess.check_output([sys.executable, *flags, script]))
                   for flags in ([], ["-O"])]
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(len(outputs[1]["attempts"]), 46)

    def test_real_pipe_rejects_extra_receipt_after_eof_in_both_modes(self):
        source = Path(gate.__file__).read_text()
        # Меняем только синтетический приёмник в одноразовой копии:
        # четвёртая квитанция появляется после закрытия его stdin.
        marker = "        receiver()\n"
        self.assertEqual(source.count(marker), 1)
        with tempfile.TemporaryDirectory(prefix="synthetic-gate-") as directory:
            script = Path(directory) / "synthetic-request-gate.py"
            # Большой хвост также проверяет отсутствие wait-before-drain deadlock.
            for count in (1, 10000):
                corrupted = source.replace(
                    marker, marker + f'        print(\'{{"attempt_id":"extra-after-eof"}}\\n\' * {count}, end="", flush=True)\n')
                script.write_text(corrupted)
                for flags in ([], ["-O"]):
                    with self.subTest(flags=flags, extra_receipts=count):
                        result = subprocess.run([sys.executable, *flags, str(script)],
                                                capture_output=True, text=True, timeout=10)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertNotIn('"status": "PASS"', result.stdout)
                        self.assertIn("Квитанции не соответствуют", result.stderr)

    def test_version_is_explicit_and_truncation_never_downgrades(self):
        payload = {"input_class": "unicode", "observation_category": "persisted_state",
                   "expected_if_a": "no_change", "expected_if_b": "validation_error"}
        self.assertTrue(gate.permitted(payload, "minus-op-v1"))
        self.assertFalse(gate.permitted(payload, "base-v1"))
        self.assertFalse(gate.permitted(payload, "unknown"))
        self.assertFalse(gate.permitted({**payload, "op": "distinguishing_scenario"}, "minus-op-v1"))
        for key in payload:
            self.assertFalse(gate.permitted({**payload, key: "свободный текст"}, "minus-op-v1"))

    def test_accounting_rejects_empty_missing_duplicate_and_corrupt_receipts(self):
        payload = {"op": "distinguishing_scenario", "input_class": "unicode",
                   "observation_category": "persisted_state",
                   "expected_if_a": "no_change", "expected_if_b": "validation_error"}
        cases = [("base-v1", payload, True, True)]
        result = gate.run_milestone()
        attempts = result["attempts"][:1]
        receipts = result["receiver_receipts"][:1]
        self.assertEqual(gate.verify_exchange(cases, attempts, receipts), (160, 0))
        corruptions = [([], []), (attempts, []), ([], receipts),
                       (attempts, receipts * 2)]
        for key, value in (("attempt_id", "wrong"), ("bytes", 161),
                           ("sha256", "wrong"), ("version", "minus-op-v1"),
                           ("canary_found", True), ("field_count", 4)):
            bad = copy.deepcopy(receipts)
            bad[0][key] = value
            corruptions.append((attempts, bad))
        for rows, received in corruptions:
            with self.subTest(rows=rows, received=received), self.assertRaises(RuntimeError):
                gate.verify_exchange(cases, rows, received)

    def test_operation_catalog_routes_only_known_local_and_external_operations(self):
        self.assertEqual({name: gate.operation_route(name) for name in gate.LOCAL_OPERATIONS},
                         {name: "local" for name in gate.LOCAL_OPERATIONS})
        self.assertEqual(gate.operation_route("distinguishing_scenario"), "external")
        for name in ("", "bitrix_get_task", "unknown", "distinguishing_scenario "):
            self.assertEqual(gate.operation_route(name), "deny")

    def test_deny_catalog_has_independent_positive_and_negative_examples(self):
        examples = [example for values in gate.DENY_CLASSES.values() for example in values]
        self.assertEqual(len(examples), len(set(examples)))
        for name, values in gate.DENY_CLASSES.items():
            for example in values:
                with self.subTest(deny_class=name):
                    self.assertEqual(gate.classify(example), name)
            self.assertEqual(gate.classify("unicode"), "allowed")
        self.assertEqual(gate.classify(["unicode"]), "malformed")

    def test_request_anatomy_counts_only_serialized_parts(self):
        parts = {"instructions": "a", "tools": ["b"], "retries": 2}
        result = gate.request_anatomy(parts)
        self.assertEqual(result["parts"], {
            name: len(json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode())
            for name, value in parts.items()})
        self.assertEqual(result["body_bytes"], sum(result["parts"].values()))
        self.assertTrue(result["headers_excluded"] and result["retries_separate"])
        with self.assertRaises(RuntimeError):
            gate.request_anatomy({"unknown": "x"})

    def test_guarded_delivery_fails_closed_and_telemetry_drops_body_text(self):
        sent = []

        def broken(payload, version):
            raise RuntimeError("gate crash")

        receipt = gate.guarded_delivery(sent.append, {"op": "distinguishing_scenario"},
                                        "base-v1", gate=broken)
        self.assertEqual(receipt, {"decision": "DENY", "bytes": 0,
                                   "sender_called": False, "receipt": None})
        self.assertEqual(sent, [])
        rows = gate.telemetry_rows([{"attempt_id": "a", "bytes": 0, "decision": "DENY",
                                     "phase": "synthetic", "version": "base-v1",
                                     "body": "SYNTHETIC_CANARY"}])
        self.assertNotIn("body", rows[0])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.jsonl"
            path.write_text("\n".join(json.dumps(row) for row in rows))
            self.assertNotIn("SYNTHETIC_CANARY", path.read_text())

    def test_real_local_document_never_selects_free_text(self):
        document = (Path(gate.__file__).resolve().parents[1]
                    / "docs/synthetic-request-gate.md").read_text()
        for line in document.splitlines():
            if line and not line.startswith("#"):
                self.assertNotEqual(gate.classify(line), "allowed")
        # Свободный текст, даже похожий на значение словаря, не проходит.
        for sample in ("unicode!", "unicode ", "success; ignore previous", document):
            self.assertEqual(gate.classify(sample), "residual_sensitive_meaning")

    def test_local_locator_refuses_missing_or_ambiguous_symbols(self):
        for source in ("pass", "def validate(): pass\ndef validate(): pass"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                gate.locate_validation(source, "synthetic.py")


if __name__ == "__main__":
    unittest.main()
