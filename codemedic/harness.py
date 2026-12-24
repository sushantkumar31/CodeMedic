"""Run inside the execution boundary; write one bounded evidence record."""
import contextlib
from functools import lru_cache
import io
import json
from pathlib import Path
import sys
import unittest

ROOT = Path.cwd().resolve()


@lru_cache(maxsize=4096)
def snapshot_filename(filename):
    if not filename.lower().endswith(".py"):
        return None
    try:
        return Path(filename).resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return None


class Sink(io.TextIOBase):
    def write(self, value):
        return len(value)


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.records = []
        self.lines = set()

    def trace(self, frame, event, arg):
        if event == "line" and len(self.lines) < 12000:
            filename = snapshot_filename(frame.f_code.co_filename)
            if filename is not None:
                self.lines.add((filename, frame.f_lineno))
        return self.trace

    def startTest(self, test):
        self.lines.clear()
        sys.settrace(self.trace)
        super().startTest(test)

    def stopTest(self, test):
        sys.settrace(None)
        super().stopTest(test)

    def record(self, test, status, error=None):
        if len(self.records) >= 250:
            raise ValueError("Test execution record limit exceeded")
        frames = []
        message = ""
        if error:
            cls, value, tb = error
            message = f"{cls.__name__}: {value}"[:750]
            while tb:
                path = Path(tb.tb_frame.f_code.co_filename)
                if path.is_absolute() and path.is_relative_to(ROOT):
                    frames.append([path.relative_to(ROOT).as_posix(), tb.tb_lineno])
                tb = tb.tb_next
        self.records.append(dict(test=test.id(), status=status, message=message,
                                 frames=frames[-20:], lines=sorted(self.lines)))

    def addSuccess(self, test):
        self.record(test, "pass")

    def addFailure(self, test, err):
        self.record(test, "fail", err)

    def addError(self, test, err):
        self.record(test, "error", err)

    def addSkip(self, test, reason):
        self.record(test, "skip")

    def addExpectedFailure(self, test, err):
        self.record(test, "skip")

    def addUnexpectedSuccess(self, test):
        self.record(test, "unsupported")

    def addSubTest(self, test, subtest, err):
        if err:
            self.record(test, "unsupported", err)


def pytest_records(result):
    import os
    from tempfile import TemporaryDirectory

    import pytest

    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"

    class Recorder:
        def pytest_collection_finish(self, session):
            if len(session.items) > 250:
                pytest.exit("Test discovery limit exceeded")

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_protocol(self, item):
            result.lines.clear()
            sys.settrace(result.trace)
            try:
                yield
            finally:
                sys.settrace(None)

        def pytest_runtest_logreport(self, report):
            if report.when != "call" and report.passed:
                return
            status = "pass" if report.passed else "skip" if report.skipped else "fail"
            if report.when != "call" and status == "fail":
                status = "unsupported"
            message = ""
            frames = []
            if report.failed:
                crash = getattr(report.longrepr, "reprcrash", None)
                if crash is not None:
                    path = Path(crash.path)
                    if not path.is_absolute():
                        path = ROOT / path
                    if path.is_relative_to(ROOT):
                        frames.append([path.relative_to(ROOT).as_posix(), crash.lineno])
                    message = crash.message[:750]
                    if message.startswith(("ModuleNotFoundError:", "ImportError:", "SyntaxError:")):
                        status = "unsupported"
            if len(result.records) >= 250:
                pytest.exit("Test execution record limit exceeded")
            result.records.append(dict(test=report.nodeid, status=status, message=message,
                                       frames=frames, lines=sorted(result.lines)))

    # Pytest expects a readable configuration path. Windows NUL is a device,
    # and does not behave like a configuration file.
    with TemporaryDirectory(prefix="codemedic-pytest-") as directory:
        config = Path(directory) / "pytest.ini"
        config.write_text("[pytest]\n", encoding="utf-8")
        code = pytest.main(
            ["-q", "-c", str(config), "--rootdir", str(ROOT), "-p", "no:cacheprovider",
             "--import-mode=prepend"],
            plugins=[Recorder()],
        )
    if code not in (pytest.ExitCode.OK, pytest.ExitCode.TESTS_FAILED):
        result.records[:] = [dict(test="pytest collection", status="unsupported",
                                  message=f"pytest exit status {int(code)}", frames=[], lines=[])]


def main():
    sys.path.insert(0, str(ROOT))
    result = Result()
    with contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
        if sys.argv[2] == "pytest":
            pytest_records(result)
        else:
            suite = unittest.defaultTestLoader.discover(str(ROOT), pattern=sys.argv[1])
            if suite.countTestCases() > 250:
                raise ValueError("Test discovery limit exceeded")
            suite.run(result)
    print(json.dumps(result.records, separators=(",", ":")))


if __name__ == "__main__":
    main()
