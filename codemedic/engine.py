"""Snapshot, localize and verify a bounded set of source-only changes."""
import ast
from collections import Counter
from dataclasses import dataclass
import difflib
import hashlib
import io
from importlib.util import resolve_name
import json
import math
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tokenize
import uuid

HARNESS = Path(__file__).with_name("harness.py")
OPPOSITES = {
    "<": ("<=", ">", ">=", "=="), "<=": ("<", ">=", ">"), ">": (">=", "<", "<="),
    ">=": (">", "<=", "<"), "==": ("!=",), "!=": ("==",),
    "+": ("-",), "-": ("+",), "*": ("/", "//"), "/": ("*", "//"),
    "//": ("/", "%"), "%": ("//",), "and": ("or",), "or": ("and",),
}
IGNORED = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build"}
IMAGES = {"unittest": "python:3.12-slim", "pytest": "codemedic-pytest:3.12"}


class RepairError(Exception):
    pass


class JobCancelled(RepairError):
    pass


@dataclass(frozen=True)
class Snapshot:
    files: dict[str, bytes]

    @classmethod
    def read(cls, root):
        root = Path(root)
        if not root.is_dir() or unsafe_path(root) or any(unsafe_path(p) for p in root.parents):
            raise RepairError("Choose a regular directory without links or junctions")
        files = {}
        total = 0
        entries = 0
        for directory, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORED
                             and not unsafe_path(Path(directory, d)))
            if Path(directory) != root and (Path(directory) / ".git").exists():
                dirs.clear()
                continue
            entries += len(dirs) + len(names)
            if entries > 5000:
                raise RepairError("Repository inventory exceeds the entry limit")
            for name in sorted(names):
                path = Path(directory, name)
                if (path.suffix != ".py" or name.startswith(".") or unsafe_path(path)
                        or "secret" in name.lower() or "credential" in name.lower()):
                    continue
                if not path.is_file():
                    continue
                with path.open("rb") as stream:
                    data = stream.read(256_001)
                total += len(data)
                if len(data) > 256_000 or total > 2_000_000 or len(files) >= 300:
                    raise RepairError("Python snapshot exceeds the size or file count limit")
                files[path.relative_to(root).as_posix()] = data
        if not files:
            raise RepairError("No supported Python files found")
        return cls(files)

    def hashes(self):
        return {name: hashlib.sha256(data).hexdigest() for name, data in self.files.items()}

    def write(self, root, change=None, contract=None):
        for name, data in self.files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(change[1] if change and change[0] == name else data)
        if contract is not None:
            with (root / "_codemedic_contract.py").open("xb") as stream:
                stream.write(contract)


def unsafe_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def source(path):
    parts = Path(path).parts
    name = parts[-1]
    return (not any(p.lower() in {"test", "tests"} for p in parts[:-1])
            and not name.startswith(("test", "_codemedic"))
            and not name.endswith("_test.py") and name not in {"conftest.py", "setup.py"})


def inspect(snapshot):
    modules = {}
    module_paths = {}
    for filename in snapshot.files:
        parts = Path(filename).with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        if module:
            module_paths[module] = filename
    for name, data in snapshot.files.items():
        try:
            tree = ast.parse(data, filename=name)
        except (ValueError, SyntaxError) as exc:
            modules[name] = {"error": str(exc)}
            continue
        package = ".".join(Path(name).parts[:-1])
        references = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                references.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    try:
                        base = resolve_name("." * node.level + base, package)
                    except ImportError:
                        continue
                if base:
                    references.add(base)
                    references.update(f"{base}.{alias.name}" for alias in node.names)
        modules[name] = {
            "local_dependencies": sorted({module_paths[ref] for ref in references
                                          if ref in module_paths and module_paths[ref] != name}),
            "symbols": [{"name": n.name, "line": n.lineno, "kind": type(n).__name__}
                        for n in ast.walk(tree)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))],
            "imports": sorted({alias.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                               for alias in n.names} |
                              {"." * n.level + (n.module or "") for n in ast.walk(tree)
                               if isinstance(n, ast.ImportFrom)}),
            "calls": [{"name": ast.unparse(n.func), "line": n.lineno}
                      for n in ast.walk(tree) if isinstance(n, ast.Call)
                      and isinstance(n.func, (ast.Name, ast.Attribute))][:100],
        }
    return modules


class Runner:
    def __init__(self, trusted=False, timeout=12, framework="unittest", cancelled=lambda: False):
        self.trusted = trusted
        self.timeout = timeout
        self.framework = framework
        self.cancelled = cancelled
        if framework not in IMAGES:
            raise RepairError("Unsupported test framework")
        image = IMAGES[framework]
        if not trusted:
            if shutil.which("docker") is None:
                raise RepairError("Docker is required for imported repository execution")
            try:
                check = subprocess.run(
                    ["docker", "image", "inspect", "--format", "{{.Os}}", image],
                    capture_output=True, timeout=10, check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise RepairError("Docker execution is unavailable") from exc
            if check.returncode or check.stdout.strip() != b"linux":
                raise RepairError(f"Docker and a prepared Linux image ({image}) are required")

    def run(self, snapshot, change=None, contract=None):
        if self.cancelled():
            raise JobCancelled("Repair cancelled")
        with tempfile.TemporaryDirectory(prefix="codemedic-") as directory:
            root = Path(directory)
            work = root / "work"
            work.mkdir()
            snapshot.write(work, change, contract)
            pattern = "_codemedic_contract.py" if contract is not None else "test*.py"
            framework = "unittest" if contract is not None else self.framework
            identifier = f"codemedic-{uuid.uuid4().hex}"
            if self.trusted:
                command = [sys.executable, "-IB", str(HARNESS), pattern, framework]
            else:
                if any("," in str(p) for p in (work, HARNESS)):
                    raise RepairError("Docker mount paths cannot contain commas")
                command = [
                    "docker", "run", "--rm", "--name", identifier, "--pull=never",
                    "--network=none", "--read-only", "--cap-drop=ALL",
                    "--security-opt=no-new-privileges", "--user=65534:65534",
                    "--cpus=1", "--memory=256m", "--pids-limit=32",
                    "--tmpfs=/tmp:rw,noexec,nosuid,size=16m", "--log-driver=none",
                    "--mount", f"type=bind,source={work},target=/work,readonly",
                    "--mount", f"type=bind,source={HARNESS},target=/harness.py,readonly",
                    "-w", "/work", IMAGES[self.framework], "python", "-IB", "/harness.py", pattern, framework,
                ]
            started = time.monotonic()
            try:
                with (root / "stderr").open("wb") as errors:
                    with subprocess.Popen(command, cwd=work, stdout=subprocess.PIPE,
                                          stderr=errors if self.trusted else subprocess.DEVNULL) as process:
                        # Drain with a bounded reader while enforcing the wall-clock limit.
                        from threading import Thread

                        output = bytearray()

                        def read_output():
                            output.extend(process.stdout.read(4_000_001))
                            if len(output) > 4_000_000:
                                process.kill()

                        reader = Thread(target=read_output, daemon=True)
                        reader.start()
                        try:
                            deadline = started + self.timeout
                            while process.poll() is None:
                                if self.cancelled():
                                    raise JobCancelled("Repair cancelled")
                                remaining = deadline - time.monotonic()
                                if remaining <= 0:
                                    raise subprocess.TimeoutExpired(command, self.timeout)
                                try:
                                    process.wait(timeout=min(0.15, remaining))
                                except subprocess.TimeoutExpired:
                                    continue
                        except (subprocess.TimeoutExpired, JobCancelled):
                            process.kill()
                            process.wait()
                            raise
                        finally:
                            reader.join(timeout=2)
                        if reader.is_alive() or len(output) > 4_000_000 or process.returncode:
                            raise RepairError("Test execution failed or exceeded its evidence limit")
                records = json.loads(output)
                if not isinstance(records, list) or not records:
                    raise RepairError("No discoverable unittest cases produced evidence")
                return records, round(time.monotonic() - started, 4)
            except subprocess.TimeoutExpired as exc:
                raise RepairError("Test execution timed out") from exc
            except (OSError, ValueError) as exc:
                raise RepairError(f"Test execution failed: {type(exc).__name__}") from exc
            finally:
                if not self.trusted:
                    try:
                        subprocess.run(["docker", "rm", "-f", identifier],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       timeout=8, check=False)
                    except (OSError, subprocess.TimeoutExpired) as exc:
                        raise RepairError("Docker cleanup could not be confirmed") from exc


def signature(records):
    return sorted((r["test"], r["status"], r["message"]) for r in records)


def localize(records, paths):
    failures = [r for r in records if r["status"] in {"fail", "error"}]
    passes = [r for r in records if r["status"] == "pass"]
    failing = Counter(tuple(line) for r in failures for line in r["lines"])
    passing = Counter(tuple(line) for r in passes for line in r["lines"])
    frames = Counter(tuple(line) for r in failures for line in r["frames"][-5:])
    rows = []
    for path, line in failing.keys() | frames.keys():
        if path not in paths or not source(path):
            continue
        ef, ep = failing[path, line], passing[path, line]
        ochiai = ef / math.sqrt(len(failures) * (ef + ep)) if ef else 0
        fail_rate = ef / len(failures)
        pass_rate = ep / len(passes) if passes else 0
        tarantula = fail_rate / (fail_rate + pass_rate) if fail_rate else 0
        stack = frames[path, line] / len(failures)
        rows.append(dict(path=path, line=line, ef=ef, ep=ep,
                         nf=len(failures) - ef, np=len(passes) - ep,
                         ochiai=ochiai, tarantula=tarantula, frequency=fail_rate,
                         stack=stack, score=0.75 * ochiai + 0.25 * stack))
    return sorted(rows, key=lambda r: (-r["score"], r["path"], r["line"]))


def generate(snapshot, ranking, budget):
    used = set()
    for row in ranking[:24]:
        name, line = row["path"], row["line"]
        original = snapshot.files[name]
        try:
            original.decode("utf-8")
            tree = ast.parse(original)
        except (UnicodeError, SyntaxError, ValueError):
            continue
        lines = original.splitlines(keepends=True)
        for token in tokenize.tokenize(io.BytesIO(original).readline):
            if token.start[0] != line:
                continue
            if token.type in {tokenize.OP, tokenize.NAME}:
                replacements = OPPOSITES.get(token.string, ())
            elif token.type == tokenize.NUMBER and token.string.isascii() and token.string.isdecimal() and len(token.string) <= 5:
                number = int(token.string)
                replacements = tuple(str(value) for value in (number - 1, number + 1) if value >= 0)
            else:
                continue
            old_line = lines[line - 1]
            unicode_line = old_line.decode("utf-8")
            for replacement in replacements:
                changed_line = (unicode_line[:token.start[1]] + replacement
                                + unicode_line[token.end[1]:]).encode("utf-8")
                changed = b"".join(lines[:line - 1] + [changed_line] + lines[line:])
                key = name, changed
                if key in used:
                    continue
                try:
                    candidate = ast.parse(changed)
                    compile(candidate, name, "exec")
                except (SyntaxError, ValueError):
                    continue
                original_nodes = Counter(type(n) for n in ast.walk(tree))
                candidate_nodes = Counter(type(n) for n in ast.walk(candidate))
                expected_delta = 0 if token.type == tokenize.NUMBER else 1
                if (sum((original_nodes - candidate_nodes).values()) != expected_delta
                        or sum((candidate_nodes - original_nodes).values()) != expected_delta):
                    continue
                diff = "".join(difflib.unified_diff(
                    original.decode().splitlines(keepends=True),
                    changed.decode().splitlines(keepends=True),
                    fromfile=f"a/{name}", tofile=f"b/{name}",
                ))
                if not diff.endswith("\n") or not old_line.endswith(b"\n"):
                    continue
                used.add(key)
                yield name, changed, diff, row
                if len(used) >= budget:
                    return


def repair(snapshot, runner, budget=16, contract=None, progress=lambda stage: None):
    started = time.monotonic()
    progress("Reproducing failure")
    baseline, baseline_seconds = runner.run(snapshot)
    summary = [{key: value for key, value in r.items() if key != "lines"} for r in baseline]
    report = dict(status="no-failure", hashes=snapshot.hashes(), baseline=summary,
                  baseline_seconds=baseline_seconds, ranking=[], candidates=[])
    if any(r["test"].startswith("unittest.loader._FailedTest") or r["status"] == "unsupported"
           or r["message"].startswith(("ModuleNotFoundError:", "ImportError:", "SyntaxError:"))
           for r in baseline):
        report["status"] = "unsupported-test-environment"
        return report
    if all(r["status"] in {"pass", "skip"} for r in baseline):
        return report
    repeated, _ = runner.run(snapshot)
    if signature(baseline) != signature(repeated):
        report["status"] = "nonreproducible"
        return report
    if contract is not None:
        contract_baseline, _ = runner.run(snapshot, contract=contract)
        if not any(r["status"] == "fail" for r in contract_baseline):
            raise RepairError("Independent fixture must detect the original defect")
    progress("Ranking source locations")
    report["ranking"] = localize(baseline, snapshot.files)
    report["status"] = "abstained"
    expected = {r["test"]: "skip" if r["status"] == "skip" else "pass" for r in baseline}
    previous_passes = {r["test"] for r in baseline if r["status"] == "pass"}
    for index, (path, data, diff, evidence) in enumerate(
        generate(snapshot, report["ranking"], budget), 1
    ):
        if time.monotonic() - started > 120:
            report["budget_exhausted"] = True
            break
        progress(f"Verifying candidate {index}")
        entry = dict(diff=diff, patch_hash=hashlib.sha256(diff.encode()).hexdigest(),
                     path=path, line=evidence["line"], score=evidence["score"],
                     stages={"syntax": "pass", "structure": "pass"})
        report["candidates"].append(entry)
        try:
            observed, seconds = runner.run(snapshot, (path, data))
            actual = {r["test"]: r["status"] for r in observed}
            entry["seconds"] = seconds
            entry["stages"]["targeted"] = (
                "pass" if all(actual.get(test) == "pass" for test, state in expected.items()
                              if test not in previous_passes and state == "pass") else "fail"
            )
            entry["stages"]["regression"] = (
                "pass" if all(actual.get(test) == "pass" for test in previous_passes) else "fail"
            )
            entry["stages"]["full_suite"] = "pass" if actual == expected else "fail"
            entry["status"] = "rejected"
            if actual == expected:
                entry["status"] = "test-suite-plausible"
                if contract is not None:
                    independent, _ = runner.run(snapshot, (path, data), contract)
                    passed = ({r["test"] for r in independent} ==
                              {r["test"] for r in contract_baseline} and
                              all(r["status"] == "pass" for r in independent))
                    entry["stages"]["independent"] = "pass" if passed else "fail"
                    entry["status"] = "independently-validated" if passed else "rejected"
        except JobCancelled:
            raise
        except RepairError as exc:
            entry.update(status="execution-error", error=str(exc))
    priority = {"independently-validated": 0, "test-suite-plausible": 1}
    report["candidates"].sort(key=lambda r: (priority.get(r["status"], 2), -r["score"]))
    if report["candidates"] and report["candidates"][0]["status"] in priority:
        report["status"] = report["candidates"][0]["status"]
    report["seconds"] = round(time.monotonic() - started, 4)
    return report

