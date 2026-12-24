"""Validate the production runner against a real Linux Docker daemon."""
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
from threading import Event
import time

from codemedic.engine import JobCancelled, RepairError, Runner, Snapshot
from codemedic.fixtures import fixture
from codemedic.engine import repair


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=8)


def containers():
    return set(docker("ps", "-aq", "--filter", "name=codemedic-").split())


def check_interrupt(cancel, timeout, expected):
    stop = Event()
    runner = Runner(timeout=timeout, cancelled=stop.is_set)
    snapshot = Snapshot({"test_hold.py": b"import time\ntime.sleep(60)\n"})
    baseline = containers()
    with ThreadPoolExecutor(max_workers=1) as worker:
        running = worker.submit(runner.run, snapshot)
        deadline = time.monotonic() + 8
        while not (new := containers() - baseline) and time.monotonic() < deadline:
            time.sleep(0.1)
        assert len(new) == 1, new
        config = json.loads(docker("inspect", new.pop()))[0]
        host = config["HostConfig"]
        assert host["NetworkMode"] == "none"
        assert host["ReadonlyRootfs"] and not host["Privileged"]
        assert host["CapDrop"] == ["ALL"]
        assert any(option.startswith("no-new-privileges") for option in host["SecurityOpt"])
        assert host["NanoCpus"] == 1_000_000_000
        assert host["Memory"] == 256 * 1024**2
        assert host["PidsLimit"] == 32
        assert config["Config"]["User"] == "65534:65534"
        mounts = config["Mounts"]
        assert {mount["Destination"] for mount in mounts} == {"/work", "/harness.py"}
        assert all(mount["Type"] == "bind" and not mount["RW"] for mount in mounts)
        if cancel:
            stop.set()
        try:
            running.result(timeout=timeout + 10)
        except expected as error:
            if not cancel:
                assert "timed out" in str(error)
        else:
            raise AssertionError("Execution did not stop as requested")
    assert containers() == baseline, "Container leaked after exit"


def main():
    with fixture("capacity") as (snapshot, contract):
        report = repair(snapshot, Runner(), contract=contract)
        assert report["status"] == "independently-validated", report
    snapshot = Snapshot({
        "main.py": b"def fits(value, limit):\n    return value < limit\n",
        "test_main.py": b"from main import fits\ndef test_boundary():\n    assert fits(3, 3)\n",
    })
    hashes = snapshot.hashes()
    result = repair(snapshot, Runner(framework="pytest"))
    assert result["status"] == "test-suite-plausible", result
    assert snapshot.hashes() == hashes
    check_interrupt(True, 20, JobCancelled)
    check_interrupt(False, 10, RepairError)
    print("Docker-backed unittest and pytest, isolation settings, timeout, cancellation and cleanup verified")


if __name__ == "__main__":
    main()
