"""Reproducible synthetic repair and grouped localization experiments."""
import statistics
from time import perf_counter

from .engine import Runner, repair
from .fixtures import CASES, fixture

GROUPS = {
    "capacity": "ordered-boundary", "threshold": "ordered-boundary",
    "interval": "ordered-boundary", "difference": "additive",
    "addition": "additive", "remainder": "multiplicative",
    "boolean": "logical", "equality": "equality",
}
TRAIN = {"ordered-boundary", "additive", "equality"}
HELD_OUT = {"multiplicative", "logical"}
FEATURES = ("ochiai", "tarantula", "stack", "ef", "ep")


def metrics(ranks):
    return {
        **{f"top_{k}": sum(rank <= k for rank in ranks) / len(ranks) for k in (1, 3, 5)},
        "mrr": statistics.mean(1 / rank for rank in ranks),
    }


def benchmark():
    reports = {}
    for name in CASES:
        with fixture(name) as (snapshot, contract):
            reports[name] = repair(snapshot, Runner(trusted=True), contract=contract)

    def evaluate(score, names):
        ranks = []
        started = perf_counter()
        for name in names:
            rows = reports[name]["ranking"]
            ranked = sorted(rows, key=lambda row: (-score(row), row["line"]))
            ranks.append(next((i for i, row in enumerate(ranked, 1) if row["line"] == 4), float("inf")))
        return {**metrics(ranks), "total_ranking_ms": (perf_counter() - started) * 1000}

    train = [name for name in CASES if GROUPS[name] in TRAIN]
    test = [name for name in CASES if GROUPS[name] in HELD_OUT]
    outcomes = {key: evaluate(lambda row: row[key], test)
                for key in ("ochiai", "tarantula", "stack", "frequency", "score")}
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.tree import DecisionTreeClassifier
        from sklearn.ensemble import RandomForestClassifier
    except ImportError:
        outcomes["learned"] = {"status": "optional scikit-learn dependency unavailable"}
    else:
        def vector(row):
            return [row[key] for key in FEATURES]

        rows = [row for name in train for row in reports[name]["ranking"]]
        for model in (LogisticRegression(random_state=42), DecisionTreeClassifier(max_depth=3, random_state=42),
                      RandomForestClassifier(n_estimators=24, max_depth=3, random_state=42)):
            model.fit([vector(row) for row in rows], [row["line"] == 4 for row in rows])
            outcomes[type(model).__name__] = evaluate(
                lambda row: float(model.predict_proba([vector(row)])[0, 1]), test
            )
    return {
        "seed": 42, "train": train, "held_out": test, "groups": GROUPS,
        "metrics": outcomes, "operational_ranker": "score",
        "cases": {name: {
            "status": report["status"], "seconds": report.get("seconds"),
            "candidates": len(report["candidates"]),
            "plausible": sum(c["stages"].get("full_suite") == "pass" for c in report["candidates"]),
            "independently_validated": sum(c["status"] == "independently-validated" for c in report["candidates"]),
            "regressions": sum(c["stages"].get("regression") == "fail" for c in report["candidates"]),
        } for name, report in reports.items()},
    }
