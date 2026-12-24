"""Apply a previously reviewed, reproducible source-only candidate."""
import hashlib
import os
from pathlib import Path
import stat
import tempfile

from .engine import RepairError, Snapshot, generate, unsafe_path

PASSING_STATES = {"independently-validated", "test-suite-plausible"}


def approved_candidate(report, digest):
    for candidate in report["candidates"]:
        diff = candidate["diff"]
        if (candidate["patch_hash"] == digest
                and hashlib.sha256(diff.encode()).hexdigest() == digest):
            if candidate["status"] not in PASSING_STATES:
                raise RepairError("Only passing candidates can be approved")
            return candidate
    raise RepairError("Patch hash does not match a passing candidate")


def apply_patch(report, digest, repository):
    candidate = approved_candidate(report, digest)
    root = Path(repository).absolute()
    snapshot = Snapshot.read(root)
    if snapshot.hashes() != report["hashes"]:
        raise RepairError("Stale snapshot: Python source or tests changed")
    path = candidate["path"]
    if path not in snapshot.files:
        raise RepairError("Patch path is not in the snapshot")
    location = {"path": path, "line": candidate["line"]}
    for _, data, diff, _ in generate(snapshot, [location], 32):
        if diff == candidate["diff"]:
            break
    else:
        raise RepairError("Approved patch does not match a supported source transformation")

    target = root / path
    mode = stat.S_IMODE(target.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".codemedic-", delete=False) as output:
        temporary = Path(output.name)
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    try:
        if (unsafe_path(target) or any(unsafe_path(parent) for parent in target.parents)
                or target.read_bytes() != snapshot.files[path]):
            raise RepairError("Stale source: target changed during approval")
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
