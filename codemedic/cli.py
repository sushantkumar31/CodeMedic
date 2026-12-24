"""CLI entry points shared by local and recorded execution."""
import argparse
import json
from pathlib import Path
import sys

from .approval import apply_patch, approved_candidate
from .engine import RepairError, Runner, Snapshot, inspect, repair
from .fixtures import CASES, fixture


def demo_report(name, cancelled=lambda: False, progress=lambda stage: None):
    with fixture(name) as (snapshot, contract):
        report = repair(snapshot, Runner(trusted=True, cancelled=cancelled), contract=contract, progress=progress)
        report["fixture"] = name
        report["source"] = snapshot.files["subject.py"].decode()
        return report


def export_patch(report, patch_hash, destination):
    candidate = approved_candidate(report, patch_hash)
    with Path(destination).open("x", encoding="utf-8", newline="") as stream:
        stream.write(candidate["diff"])


def render_page(reports, local=False):
    template = Path(__file__).with_name("workspace.html").read_text(encoding="utf-8")
    archive = Path(__file__).with_name("experiment.json").read_text(encoding="utf-8")
    payload = json.dumps(reports, ensure_ascii=True).replace("<", "\\u003c")
    result = template.replace("__CODEMEDIC_EVIDENCE__", payload).replace(
        "__CODEMEDIC_EXPERIMENT__", archive.replace("<", "\\u003c")
    )
    return result.replace('data-mode="recorded"', 'data-mode="local"') if local else result


def build_demo(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    reports = {name: demo_report(name) for name in CASES}
    (destination / "index.html").write_text(render_page(reports), encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="codemedic")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    inspect_cmd = commands.add_parser("inspect")
    inspect_cmd.add_argument("repository", type=Path)
    import_cmd = commands.add_parser("repair")
    import_cmd.add_argument("repository", type=Path)
    import_cmd.add_argument("--framework", choices=("unittest", "pytest"), default="unittest")
    import_cmd.add_argument("--accept-risk", action="store_true")
    import_cmd.add_argument("--budget", type=int, choices=range(1, 33), default=16)
    demo = commands.add_parser("demo")
    demo.add_argument("fixture", choices=CASES, nargs="?", default="capacity")
    commands.add_parser("benchmark")
    commands.add_parser("evaluate")
    static = commands.add_parser("build-demo")
    static.add_argument("directory", type=Path)
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    export = commands.add_parser("export")
    export.add_argument("report", type=Path)
    export.add_argument("destination", type=Path)
    export.add_argument("--approve-patch", required=True, metavar="SHA256")
    apply = commands.add_parser("apply")
    apply.add_argument("report", type=Path)
    apply.add_argument("repository", type=Path)
    apply.add_argument("--approve-patch", required=True, metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            try:
                Runner()
                result = {"python": sys.version.split()[0], "docker": "prepared"}
            except RepairError as exc:
                result = {"python": sys.version.split()[0], "docker": "unavailable", "reason": str(exc)}
        elif args.command == "inspect":
            result = inspect(Snapshot.read(args.repository.absolute()))
        elif args.command == "repair":
            if not args.accept_risk:
                raise RepairError("Imported execution requires --accept-risk for a repository you trust")
            result = repair(Snapshot.read(args.repository.absolute()), Runner(framework=args.framework), args.budget)
        elif args.command == "demo":
            result = demo_report(args.fixture)
        elif args.command == "benchmark":
            from .benchmark import benchmark
            result = benchmark()
        elif args.command == "evaluate":
            from .corpus import evaluate
            result = evaluate()
        elif args.command == "build-demo":
            build_demo(args.directory)
            return 0
        elif args.command == "serve":
            from .server import run_server
            run_server(args.port)
            return 0
        elif args.command == "apply":
            path = apply_patch(json.loads(args.report.read_text(encoding="utf-8-sig")),
                               args.approve_patch, args.repository)
            result = {"applied": str(path), "patch_hash": args.approve_patch}
        else:
            export_patch(json.loads(args.report.read_text(encoding="utf-8-sig")),
                         args.approve_patch, args.destination)
            return 0
        print(json.dumps(result, indent=2))
        return 0
    except (RepairError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"CodeMedic: {exc}", file=sys.stderr)
        return 2
