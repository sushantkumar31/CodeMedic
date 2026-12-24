import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from codemedic.cli import demo_report, export_patch
from codemedic.engine import RepairError, Runner, Snapshot, inspect, localize, repair
from codemedic.fixtures import fixture


class CoreTests(unittest.TestCase):
    def test_snapshot_excludes_non_python_and_hidden_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".env").write_text("secret")
            (root / ".hidden.py").write_text("secret")
            (root / "credentials.py").write_text("secret")
            (root / "main.py").write_text("def foo(): return 1")
            snapshot = Snapshot.read(root)
            self.assertEqual(list(snapshot.files), ["main.py"])
            self.assertEqual(inspect(snapshot)["main.py"]["symbols"][0]["name"], "foo")

    def test_snapshot_rejects_large_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.py").write_bytes(b"#" * 256001)
            with self.assertRaisesRegex(RepairError, "size"):
                Snapshot.read(root)

    def test_docker_unavailable_fails_closed(self):
        with patch.object(shutil, "which", return_value=None):
            with self.assertRaisesRegex(RepairError, "Docker is required"):
                Runner()

    def test_spectrum(self):
        rows = localize([
            dict(status="fail", lines=[["main.py", 9]], frames=[["main.py", 9]]),
            dict(status="pass", lines=[["main.py", 9]], frames=[]),
        ], {"main.py"})
        self.assertAlmostEqual(rows[0]["ochiai"], 2 ** -0.5)
        self.assertEqual(rows[0]["tarantula"], 0.5)
        self.assertEqual(rows[0]["stack"], 1)

    def test_pipeline_checks_independent_evidence_and_regressions(self):
        report = demo_report("capacity")
        self.assertEqual(report["status"], "independently-validated")
        self.assertTrue(any(p["stages"]["regression"] == "fail" for p in report["candidates"]))
        self.assertTrue(any(p["stages"].get("independent") == "fail" for p in report["candidates"]))
        self.assertTrue(all(p["path"] == "subject.py" for p in report["candidates"]))

    def test_imported_suite_has_plausible_outcome_without_contract(self):
        with fixture("capacity") as (snapshot, _):
            result = repair(snapshot, Runner(trusted=True))
        self.assertEqual(result["status"], "test-suite-plausible")

    def test_failed_test_import_is_environment_failure(self):
        snapshot = Snapshot({"test_sample.py": b"import unavailable_example_dependency"})
        result = repair(snapshot, Runner(trusted=True))
        self.assertEqual(result["status"], "unsupported-test-environment")

    def test_no_failure_produces_no_candidates(self):
        snapshot = Snapshot({"test_sample.py": b"import unittest\nclass T(unittest.TestCase):\n def test_ok(self): pass\n"})
        result = repair(snapshot, Runner(trusted=True))
        self.assertEqual((result["status"], result["candidates"]), ("no-failure", []))

    def test_approval_bound_to_exact_patch_and_exclusive_destination(self):
        text = "--- a/source.py\n+++ b/source.py\n"
        digest = hashlib.sha256(text.encode()).hexdigest()
        report = {"candidates": [{"diff": text, "patch_hash": digest, "status": "test-suite-plausible"}]}
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory, "patch.diff")
            with self.assertRaises(RepairError):
                export_patch(report, "0" * 64, destination)
            export_patch(report, digest, destination)
            self.assertEqual(destination.read_text(), text)
            with self.assertRaises(FileExistsError):
                export_patch(report, digest, destination)
            report["candidates"][0]["diff"] += "+"
            with self.assertRaises(RepairError):
                export_patch(report, digest, destination)

    def test_compile_and_runtime_error_logged(self):
        snapshot = Snapshot({"test_sample.py": b"import unittest\nclass T(unittest.TestCase):\n def test_no(self): raise RuntimeError('boom')\n"})
        rows, seconds = Runner(trusted=True).run(snapshot)
        self.assertIn("RuntimeError: boom", rows[0]["message"])
        self.assertEqual(json.loads(json.dumps(rows))[0]["status"], "error")
        self.assertGreater(seconds, 0)
