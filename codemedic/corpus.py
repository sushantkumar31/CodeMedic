"""Additional independently specified program contracts for repair evaluation."""
from dataclasses import dataclass
from textwrap import dedent
import statistics

from .benchmark import FEATURES, metrics
from .engine import Runner, Snapshot, repair
from .fixtures import test_module


@dataclass(frozen=True)
class Case:
    name: str
    family: str
    source: str
    public: list
    contract: list | None
    outcome: str = "repairable"


CASES = [
    Case("inventory_remaining", "arithmetic", """
        def evaluate(stock, reserved):
            remaining = stock + reserved  # fault
            return max(0, remaining)
        """, [(11, 4, 7), (0, 0, 0)], [(4, 8, 0), (90, 23, 67)]),
    Case("turns_in_cycle", "modular", """
        def evaluate(turn, period):
            if period <= 0:
                return None
            return turn // period  # fault
        """, [(9, 4, 1), (9, 0, None)], [(12, 4, 0), (-1, 4, 3)]),
    Case("batch_count", "arithmetic", """
        def evaluate(total, size):
            if size == 0:
                return None
            return (total + size - 1) * size  # fault
        """, [(9, 4, 3), (2, 0, None)], [(12, 4, 3), (1, 10, 1)]),
    Case("word_quota", "boundary", """
        def evaluate(text, maximum):
            count = len(text.split())
            return count < maximum  # fault
        """, [("a b", 2, True), ("a b c", 2, False)], [("", 0, True), ("a", 2, True)]),
    Case("minimum_stock", "boundary", """
        def evaluate(items, minimum):
            return len(items) <= minimum  # fault
        """, [([1, 2, 3], 2, True), ([1], 2, False)], [([], 0, True), ([1, 2, 3], 2, True)]),
    Case("expiry_instant", "comparison", """
        def evaluate(now, deadline):
            if deadline is None:
                return False
            return now > deadline  # fault
        """, [(100, 100, True), (100, None, False)], [(1, 1, True), (0, 1, False)]),
    Case("named_user", "comparison", """
        def evaluate(actual, expected):
            return actual.strip().casefold() != expected.casefold()  # fault
        """, [(" Alice ", "alice", True), ("alice", "bob", False)], [("BOB", "Bob", True), ("", "x", False)]),
    Case("review_access", "boolean", """
        def evaluate(is_member, is_approved):
            allowed = is_member or is_approved  # fault
            return "allowed" if allowed else "denied"
        """, [(True, False, "denied"), (True, True, "allowed")], [(False, True, "denied"), (False, False, "denied")]),
    Case("fallback_contact", "boolean", """
        def evaluate(primary, backup):
            return primary and backup  # fault
        """, [("a", "b", "a"), ("", "", "")], [("", "b", "b"), ("a", "", "a")]),
    Case("latest_score", "indexing", """
        def evaluate(scores, default):
            if not scores:
                return default
            return scores[-2]  # fault
        """, [([2, 8], -1, 8), ([], -1, -1)], [([11], 0, 11), ([5, 1, 9], 0, 9)]),
    Case("first_column", "indexing", """
        def evaluate(rows, default):
            return [row[1] if row else default for row in rows]  # fault
        """, [([[4, 8], []], -1, [4, -1]), ([], 0, [])], [([[7], [2, 5]], 0, [7, 2]), ([[19, 21]], 0, [19])]),
    Case("after_header", "collection", """
        def evaluate(lines, count):
            first = 2  # fault
            return lines[first:first + count]
        """, [(["h", "a", "b"], 1, ["a"]), ([], 2, [])], [(["h", "x", "y"], 2, ["x", "y"]), (["h"], 3, [])]),
    Case("trim_sentinel", "collection", """
        def evaluate(values, marker):
            return [value for value in values if value == marker]  # fault
        """, [([0, 1, 0, 2], 0, [1, 2]), ([], 0, [])], [([7], 9, [7]), ([8, 8], 8, [])]),
    Case("nonempty_buckets", "collection", """
        def evaluate(groups, floor):
            return {key: value for key, value in groups.items() if len(value) > floor}  # fault
        """, [({"a": [2], "b": []}, 1, {"a": [2]}), ({}, 1, {})], [({"x": []}, 0, {"x": []}), ({"a": [0]}, 2, {})]),
    Case("ladder_steps", "off-by-one", """
        def evaluate(start, stop):
            output = []
            for value in range(start, stop + 0):  # fault
                output.append(value)
            return output
        """, [(3, 5, [3, 4, 5]), (7, 5, [])], [(4, 4, [4]), (-1, 1, [-1, 0, 1])]),
    Case("tax_surcharge", "arithmetic", """
        def evaluate(amount, rate):
            return round(amount - amount * rate, 2)  # fault
        """, [(40, 0.25, 50), (0, 0.25, 0)], [(7.25, 0.1, 7.97), (200, 0.25, 250)]),
    Case("refund_label", "return", """
        def evaluate(amount, limit):
            if amount > limit:  # fault
                return "review"
            return "automatic"
        """, [(10, 10, "review"), (3, 10, "automatic")], [(0, 0, "review"), (20, 10, "review")]),
    Case("buffer_start", "indexing", """
        def evaluate(values, start):
            if start >= len(values):
                return []
            return values[start + 1:]  # fault
        """, [([1, 4, 9], 1, [4, 9]), ([7], 1, [])], [([5, 6], 0, [5, 6]), ([0, 8, 9], 2, [9])]),
    Case("ratio_guard", "comparison", """
        def evaluate(numerator, denominator):
            if denominator != 0:  # fault
                return None
            return numerator / denominator
        """, [(10, 2, 5), (0, 1, 0)], [(4, 0, None), (-6, -3, 2)]),
    Case("quota_position", "off-by-one", """
        def evaluate(value, group_size):
            return divmod(value - 0, group_size)  # fault
        """, [(4, 4, (0, 3)), (1, 4, (0, 0))], [(10, 3, (3, 0)), (6, 3, (1, 2))]),
    Case("repeated_email", "variable", """
        def evaluate(email, comparison):
            normalized = email.strip().lower()
            other = comparison.strip().lower()
            return normalized == normalized  # fault
        """, [("a", "b", False), (" A ", "a", True)], [("B", "c", False), ("x", "X", True)], "unsupported"),
    Case("prefix_parse", "unsupported", """
        def evaluate(text, delimiter):
            return text.split(delimiter)[-1]  # fault
        """, [("key=value", "=", "key"), ("x", "=", "x")], [("a:b:c", ":", "a"), ("one/two", "/", "one")]),
    Case("unnamed_status", "return", """
        def evaluate(valid, detail):
            if valid:
                return detail
            return "unknown"  # fault
        """, [(False, "ok", "invalid"), (True, "ok", "ok")], [(False, "", "invalid"), (True, "y", "y")], "unsupported"),
    Case("remove_duplicates", "unsupported", """
        def evaluate(values, ignore):
            return list(values)  # fault
        """, [([1, 1, 2], None, [1, 2]), ([], None, [])], [([3, 2, 3], None, [3, 2]), ([1, 1], None, [1])], "unsupported"),
    Case("sort_last_first", "unsupported", """
        def evaluate(names, order):
            return sorted(names)  # fault
        """, [(["a", "b"], True, ["b", "a"]), ([], True, [])], [(["c", "b", "a"], True, ["c", "b", "a"]), (["d", "c"], False, ["c", "d"])], "unsupported"),
    Case("agreed_boundary", "ambiguous", """
        def evaluate(total, limit):
            return total < limit  # fault
        """, [(5, 5, True)], None, "ambiguous"),
    Case("ambiguous_rebate", "ambiguous", """
        def evaluate(amount, factor):
            return amount * factor  # fault
        """, [(6, 2, 3)], None, "ambiguous"),
    Case("normalize_labels", "clean", """
        def evaluate(names, skip):
            return [name.strip().lower() for name in names if name != skip]
        """, [([" A ", "X"], "X", ["a"]), ([], "", [])], None, "clean"),
    Case("median_pair", "clean", """
        def evaluate(first, second):
            return (first + second) / 2
        """, [(2, 8, 5), (-2, 2, 0)], None, "clean"),
    Case("matching_lengths", "clean", """
        def evaluate(first, second):
            return len(first) == len(second)
        """, [([3], [4], True), ([], [5], False)], None, "clean"),
    Case("active_names", "clean", """
        def evaluate(entries, wanted):
            return sorted(name for name, enabled in entries.items() if enabled == wanted)
        """, [({"b": True, "a": True, "c": False}, True, ["a", "b"]), ({}, False, [])], None, "clean"),
    Case("parse_file_extension", "unsupported", """
        def evaluate(name, delimiter):
            return name.partition(delimiter)[2]  # fault
        """, [("a.b.c", ".", "c"), ("none", ".", "")], [("v1.tar.gz", ".", "gz"), ("a.b.c", ".", "c")], "unsupported"),
]


def compare_rankers(examples):
    split = {
        "training": {"arithmetic", "boundary", "collection", "return", "unsupported"},
        "validation": {"comparison", "off-by-one"},
        "held_out": {"ambiguous", "boolean", "indexing", "modular", "variable"},
    }
    subsets = {group: [row for row in examples if row[0].family in families]
               for group, families in split.items()}

    def vector(row):
        return [row[key] for key in FEATURES]

    def score_batch(score, cases):
        ranks = []
        for _, fault, locations in cases:
            scores = score(locations)
            ordered = sorted(zip(scores, locations, strict=True),
                             key=lambda pair: (-pair[0], pair[1]["path"], pair[1]["line"]))
            ranks.append(next((index for index, (_, row) in enumerate(ordered, 1)
                               if row["line"] == fault), float("inf")))
        return metrics(ranks)

    def compare(score):
        return {name: score_batch(score, cases) for name, cases in subsets.items()
                if name != "training"}

    result = {
        "split": {name: [entry[0].name for entry in cases] for name, cases in subsets.items()},
        "models": {name: compare(lambda rows: [row[name] for row in rows])
                   for name in ("stack", "ochiai", "tarantula", "frequency", "score")},
        "operational_ranker": "score",
    }
    try:
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.linear_model import LogisticRegression
        from sklearn.tree import DecisionTreeClassifier
    except ImportError:
        result["learned_status"] = "scikit-learn unavailable"
    else:
        training = [(vector(row), row["line"] == fault)
                    for _, fault, locations in subsets["training"] for row in locations]
        features, labels = zip(*training, strict=True)
        for model in (
            LogisticRegression(random_state=42),
            DecisionTreeClassifier(max_depth=3, random_state=42),
            RandomForestClassifier(n_estimators=24, max_depth=3, random_state=42),
        ):
            model.fit(features, labels)
            result["models"][type(model).__name__] = compare(
                lambda rows: model.predict_proba([vector(row) for row in rows])[:, 1] if rows else []
            )
    return result


def evaluate():
    rows = []
    rank_values = []
    examples = []
    for case in CASES:
        raw = dedent(case.source).strip() + "\n"
        fault = next((i for i, line in enumerate(raw.splitlines(), 1) if "# fault" in line), None)
        source = raw.replace("  # fault", "")
        snapshot = Snapshot({"subject.py": source.encode(), "test_subject.py": test_module(case.public)})
        contract = test_module(case.contract) if case.contract else None
        report = repair(snapshot, Runner(trusted=True), contract=contract)
        rank = next((i for i, row in enumerate(report["ranking"], 1) if row["line"] == fault), None)
        if fault is not None:
            rank_values.append(rank)
            examples.append((case, fault, report["ranking"]))
        patches = report["candidates"]
        rows.append(dict(name=case.name, family=case.family, expected=case.outcome,
                         status=report["status"], rank=rank, seconds=report.get("seconds"),
                         candidates=len(patches),
                         plausible=sum(p["stages"].get("full_suite") == "pass" for p in patches),
                         independent=sum(p["status"] == "independently-validated" for p in patches),
                         regressions=sum(p["stages"].get("regression") == "fail" for p in patches)))
    return {
        "cases": rows,
        "ranker_comparison": compare_rankers(examples),
        "localization": {
            **{f"top_{size}": sum(rank is not None and rank <= size for rank in rank_values) / len(rank_values)
               for size in (1, 3, 5)},
            "mrr": statistics.mean(1 / rank if rank else 0 for rank in rank_values),
        },
    }

