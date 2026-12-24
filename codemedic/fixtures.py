"""Project-owned benchmark fixtures, with separate semantic contracts."""
from contextlib import contextmanager
from pathlib import Path
import tempfile

from .engine import Snapshot

CASES = {
    "capacity": ("return used < limit", "return used <= limit", [(3, 3, True), (4, 3, False)], [(2, 3, True), (0, 0, True)]),
    "threshold": ("return amount <= floor", "return amount >= floor", [(4, 3, True), (3, 3, True)], [(2, 3, False), (-2, -3, True)]),
    "difference": ("return total + discount", "return total - discount", [(12, 3, 9), (7, 0, 7)], [(5, 8, -3), (0, -2, 2)]),
    "interval": ("return start > finish", "return start < finish", [(1, 2, True), (2, 2, False)], [(3, 2, False), (-3, -2, True)]),
    "remainder": ("return value // size", "return value % size", [(9, 4, 1), (1, 2, 1)], [(10, 3, 1), (-1, 4, 3)]),
    "boolean": ("return enabled or ready", "return enabled and ready", [(True, False, False), (True, True, True)], [(False, True, False), (False, False, False)]),
    "equality": ("return item != expected", "return item == expected", [(3, 3, True), (4, 3, False)], [("", "", True), (0, 1, False)]),
    "addition": ("return base - increment", "return base + increment", [(2, 3, 5), (8, 0, 8)], [(-3, -7, -10), (1, -5, -4)]),
}


def test_module(examples):
    lines = ["import unittest", "from subject import evaluate", "", "class Examples(unittest.TestCase):"]
    for index, (first, second, expected) in enumerate(examples):
        lines.extend([f"    def test_case_{index}(self):",
                      f"        self.assertEqual(evaluate({first!r}, {second!r}), {expected!r})"])
    return ("\n".join(lines) + "\n").encode()


@contextmanager
def fixture(name):
    broken, corrected, examples, independent = CASES[name]
    parameters = broken.split()[1::2]
    first, second = parameters
    with tempfile.TemporaryDirectory(prefix="codemedic-fixture-") as directory:
        root = Path(directory)
        code = (
            f"def evaluate({first}, {second}):\n"
            f"    {first} = normalize({first})\n"
            f"    {second} = normalize({second})\n"
            f"    {broken}\n\n"
            "def normalize(value):\n"
            "    return value\n"
        )
        (root / "subject.py").write_text(code, encoding="utf-8")
        (root / "test_subject.py").write_bytes(test_module(examples))
        yield Snapshot.read(root), test_module(independent)

