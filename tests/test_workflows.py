import importlib.util
import json
from pathlib import Path
import tempfile
from threading import Event, Thread
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from codemedic.approval import apply_patch
from codemedic.cli import demo_report, render_page
from codemedic.engine import JobCancelled, RepairError, Runner, Snapshot, generate, repair
from codemedic.fixtures import fixture
from codemedic.jobs import Jobs
from codemedic.server import create_server


class WorkflowTests(unittest.TestCase):
    def test_apply_requires_exact_diff_and_fresh_snapshot(self):
        report = demo_report("capacity")
        digest = report["candidates"][0]["patch_hash"]
        with fixture("capacity") as (snap, _), tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            snap.write(directory)
            unrelated = directory / "notes.txt"
            unrelated.write_text("preserve")
            with self.assertRaisesRegex(RepairError, "hash"):
                apply_patch(report, "0" * 64, directory)
            old_tests = snap.files["test_subject.py"]
            tests = directory / "test_subject.py"
            tests.write_bytes(old_tests + b"\n")
            with self.assertRaisesRegex(RepairError, "Stale"):
                apply_patch(report, digest, directory)
            tests.write_bytes(old_tests)
            target = apply_patch(report, digest, directory)
            self.assertIn("used <= limit", target.read_text())
            self.assertEqual(unrelated.read_text(), "preserve")
            self.assertEqual(tests.read_bytes(), old_tests)
            with self.assertRaisesRegex(RepairError, "Stale"):
                apply_patch(report, digest, directory)

    def test_inspect_resolves_package_dependencies(self):
        from codemedic.engine import inspect

        snapshot = Snapshot({
            "pkg/__init__.py": b"",
            "pkg/service.py": b"from . import helpers\nfrom pkg.tools import clean\nimport external\n",
            "pkg/helpers.py": b"",
            "pkg/tools.py": b"def clean(value): return value",
        })
        service = inspect(snapshot)["pkg/service.py"]
        self.assertEqual(service["local_dependencies"], ["pkg/__init__.py", "pkg/helpers.py", "pkg/tools.py"])
        self.assertIn("external", service["imports"])

    def test_literal_repair_is_bounded(self):
        snapshot = Snapshot({"main.py": b"def offset(index):\n    return index + 2\n"})
        row = {"path": "main.py", "line": 2}
        changes = list(generate(snapshot, [row, row], 6))
        self.assertEqual(len(changes), 3)
        self.assertEqual(len({entry[2] for entry in changes}), 3)
        self.assertTrue(any(b"index + 1" in entry[1] for entry in changes))

    def test_cancel_before_running(self):
        with self.assertRaises(JobCancelled):
            Runner(trusted=True, cancelled=lambda: True).run(Snapshot({"test.py": b""}))

    def test_timeout_cleans_child_process(self):
        snapshot = Snapshot({"test_wait.py": b"import time\ntime.sleep(30)\n"})
        with self.assertRaisesRegex(RepairError, "timed out"):
            Runner(trusted=True, timeout=0.3).run(snapshot)

    def test_job_progress_cancel_and_history_persist(self):
        started = Event()

        def work(fixture_name, cancelled, progress):
            progress("Verifying")
            started.set()
            for _ in range(200):
                if cancelled():
                    raise JobCancelled("cancelled")
                time.sleep(0.01)
            self.fail("Job never received cancellation")

        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory, "jobs.sqlite3")
            jobs = Jobs(database, run=work)
            job_id = jobs.start("capacity")
            self.assertTrue(started.wait(2))
            self.assertEqual(jobs.get(job_id)["stage"], "Verifying")
            self.assertIsNone(jobs.start("threshold"))
            self.assertTrue(jobs.cancel(job_id))
            for _ in range(100):
                if jobs.get(job_id)["status"] == "cancelled":
                    break
                time.sleep(0.02)
            self.assertEqual(Jobs(database).history()[0]["status"], "cancelled")

    def test_running_job_recovers_as_interrupted(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory, "jobs.sqlite3")
            jobs = Jobs(database)
            with jobs.connect() as db:
                db.execute("INSERT INTO jobs (id, fixture, status, stage) VALUES ('example', 'capacity', 'running', 'Verifying')")
            self.assertEqual(Jobs(database).get("example")["status"], "interrupted")

    def test_untrusted_text_cannot_close_evidence_script(self):
        payload = {"capacity": {"source": "</script><script>unexpected</script>"}}
        page = render_page(payload)
        self.assertNotIn(payload["capacity"]["source"], page)
        match = page.split('id="records" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(match), payload)

    def test_loopback_action_origin_and_history(self):
        with tempfile.TemporaryDirectory() as directory:
            with create_server(0, Path(directory, "http.sqlite3")) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                origin = f"http://127.0.0.1:{server.server_port}"
                url = origin + "/api/demo/capacity"
                try:
                    bad = Request(url, method="POST", headers={
                        "Origin": "https://example.invalid", "X-CodeMedic-Action": "run-fixture",
                    })
                    with self.assertRaises(HTTPError) as refused:
                        urlopen(bad, timeout=3)
                    self.assertEqual(refused.exception.code, 403)
                    refused.exception.close()
                    good = Request(url, method="POST", headers={
                        "Origin": origin, "X-CodeMedic-Action": "run-fixture",
                    })
                    with urlopen(good, timeout=3) as response:
                        self.assertEqual(response.status, 202)
                        job = json.load(response)["id"]
                    for _ in range(100):
                        with urlopen(origin + "/api/jobs/" + job, timeout=3) as response:
                            result = json.load(response)
                        if result["status"] != "running":
                            break
                        time.sleep(0.05)
                    self.assertEqual(result["status"], "completed")
                    self.assertEqual(result["report"]["status"], "independently-validated")
                    with urlopen(origin + "/", timeout=3) as response:
                        self.assertIn(b'data-mode="local"', response.read())
                finally:
                    server.shutdown()
                    thread.join()

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "optional pytest dependency unavailable")
    def test_pytest_repository(self):
        snapshot = Snapshot({
            "main.py": b"def fits(value, limit):\n    return value < limit\n",
            "test_main.py": b"from main import fits\ndef test_boundary():\n    assert fits(3, 3)\n",
        })
        report = repair(snapshot, Runner(trusted=True, framework="pytest"))
        self.assertEqual(report["status"], "test-suite-plausible", report)
        self.assertIn("test_boundary", report["baseline"][0]["test"])
        self.assertEqual(report["ranking"][0]["path"], "main.py")
