# CodeMedic project guide

## Purpose
CodeMedic v1.0.0 is a zero-dependency Python (>=3.12) tool that reproduces Python test failures, ranks suspicious source lines, generates bounded source-only candidate patches, verifies them in fresh snapshots, and applies only explicitly approved exact diffs. It runs built-in synthetic fixtures in-process ("trusted") and reviewed external repositories through a fail-closed Docker runner.

## Layout
- `codemedic/engine.py` — `Snapshot`, `inspect`, `Runner`, `localize`, `generate`, `repair` (core pipeline).
- `codemedic/harness.py` — child-process test discovery/tracing for unittest and pytest; emits bounded JSON records.
- `codemedic/cli.py` — argparse CLI; `demo_report`, `export_patch`, `render_page`, `build_demo`.
- `codemedic/approval.py` — exact-diff approval and atomic apply.
- `codemedic/server.py` — loopback HTTP workspace (bundled fixtures only).
- `codemedic/jobs.py` — SQLite job lifecycle and history.
- `codemedic/fixtures.py` — 8 original fixtures (`CASES` + independent contracts).
- `codemedic/corpus.py` — 32 extended synthetic cases; `evaluate`, `compare_rankers`.
- `codemedic/benchmark.py` — historical held-out ranker benchmark.
- `codemedic/workspace.html` — single-page UI (recorded static or local loopback mode).
- `codemedic/experiment.json` — recorded experiment archive embedded into the UI (historical + `extended`).
- `docs/VALIDATION.md`, `docs/corpus-results.json` — recorded validation report and extended-corpus output.
- `tests/` — unittest suite plus Docker (`docker_host.py`), browser CDP (`browser_host.py`, `browser.cjs`), and release (`release_assets.py`) harnesses.
- `.github/workflows/check.yml` — CI: `routine`, `browser`, `research` (dispatch-only), `isolated-run`, `release-assets`, `publish`.
- `checkpoints/` — task/session checkpoints (see `checkpoints/2026-12-25-baseline.md`).

## Data flow
Snapshot (`Snapshot.read`) -> isolated runner (`Runner.run` + `harness.py`) -> baseline reproduction checks -> fault localization (`localize`) -> candidate generation (`generate`) -> fresh-snapshot verification (`targeted`, `regression`, `full_suite`, optional `independent` contract) -> SHA-256 approval (`approved_candidate`) -> atomic apply (`apply_patch`).

## CLI
`python -m codemedic <command>` (entry point `codemedic.cli:main`):
- `doctor` — report Python version and Docker readiness; on `RepairError` returns `"docker": "unavailable"` with exit 0 (fails closed, does not raise).
- `inspect <repo>` — AST summary `{local_dependencies, symbols, imports, calls}` per file.
- `repair <repo> [--framework unittest|pytest] [--accept-risk] [--budget 1..32 (default 16)]` — requires `--accept-risk`; imported execution requires Docker + prepared Linux image.
- `demo [fixture]` — run one bundled fixture (choices from `fixtures.CASES`).
- `benchmark` — print historical 8-fixture benchmark JSON.
- `evaluate` — print extended 32-case corpus JSON + ranker comparison.
- `build-demo <dir>` — write static recorded `index.html` with precomputed fixture reports and `experiment.json`.
- `serve [--port 8765]` — loopback workspace; SQLite DB at `Path.cwd()/codemedic.sqlite3`.
- `export <report> <dest> --approve-patch SHA256` — exclusive-create export of approved diff.
- `apply <report> <repo> --approve-patch SHA256` — approval + staleness-checked atomic one-file apply.
Errors print `CodeMedic: <message>` to stderr and exit 2.

## Hard invariants (do not weaken without explicit approval)
### Snapshot and source selection
- `Snapshot.read` rejects non-directories and any root/ancestor that is a symlink or reparse point (`unsafe_path`).
- Excluded: hidden dirs, `.git`, `.venv`, `venv`, `__pycache__`, `node_modules`, `dist`, `build`, nested git repositories, hidden files, non-`.py` files, names containing `secret` or `credential`, symlinks/reparse points.
- Limits: 5,000 inventory entries, 256,000 bytes/file, 2,000,000 bytes total, 300 files, non-empty snapshot. Exceeding any raises `RepairError`.
- `source()` excludes test dirs (`test`, `tests`), `test*`, `*_test.py`, `conftest.py`, `setup.py`, `_codemedic*` from localization/rewriting.
- `Snapshot.write` always targets a fresh temp directory; the `_codemedic_contract.py` contract file is created exclusively.

### Isolated execution (fail-closed)
- Untrusted `Runner()` requires `docker` on PATH, a present image (`python:3.12-slim` for unittest, `codemedic-pytest:3.12` for pytest), and image OS `linux`; otherwise raises `RepairError`.
- Docker flags: `--rm --pull=never --network=none --read-only --cap-drop=ALL --security-opt=no-new-privileges --user=65534:65534 --cpus=1 --memory=256m --pids-limit=32 --tmpfs=/tmp:rw,noexec,nosuid,size=16m --log-driver=none`; only two read-only bind mounts (`/work`, `/harness.py`); comma in mount paths rejected.
- Bounds: 12 s wall clock per run, cancellation polled ~0.15 s, process killed on timeout/cancel, stdout capped at 4,000,000 bytes, non-zero exit rejected, `docker rm -f` cleanup enforced in `finally` (cleanup failure raises).
- `harness.py`: <=250 tests, <=12,000 traced lines per test, <=750-char messages, <=20 in-root stack frames; pytest autoload disabled and private `pytest.ini`/`-p no:cacheprovider`; non-OK/TESTS_FAILED exits reported as `unsupported`.
- Trusted mode (`Runner(trusted=True)`) is for bundled fixtures, unit tests, and corpus/benchmark only; it runs host `python -IB`.

### Repair/verification semantics
- Baseline classification order: environment failures (`_FailedTest`, `unsupported`, `ModuleNotFoundError`/`ImportError`/`SyntaxError` messages) -> `unsupported-test-environment`; all pass/skip -> `no-failure`; baseline run twice must have identical `signature` else `nonreproducible`; optional contract must fail on original source else `RepairError`.
- Candidate generation edits only ranked lines (top 24 locations), only `OPPOSITES` operator swaps and ±1 on <=5-digit decimal literals, must parse/compile, exact AST node delta (0 for literals, 1 for ops), newline-terminated unified diff ending in newline, deduped, `budget` candidates max, 120 s overall repair cap.
- Candidate statuses: `rejected`, `test-suite-plausible` (full suite matches expected: baseline skip->skip, else->pass), `independently-validated` (contract test set matches and all pass), `execution-error`. Sorting: status priority (`independently-validated`, `test-suite-plausible`) then score desc. Report status is top candidate's passing status or `abstained`.
- A passing imported candidate without a contract is only `test-suite-plausible`, never `independently-validated`.

### Approval and apply
- `approved_candidate`: `patch_hash == digest == sha256(diff)`, and status in `{independently-validated, test-suite-plausible}`.
- `apply_patch`: re-snapshot repo and require identical `hashes`; patch path must exist in snapshot; regenerate with `generate(snapshot, [{path, line}], 32)` and require exact diff equality; write temp in target dir + `fsync`; re-check target/parents not links/reparse points and target bytes unchanged; preserve mode; `os.replace` one file only. Residual race with concurrent editors is documented in `SECURITY.md` — do not claim it is eliminated.
- `export_patch` uses exclusive-create (`"x"`), never overwrites.

### Loopback server, CSP, DOM
- Bind `127.0.0.1`; require `Host == 127.0.0.1:<port>`; POST also requires exact `Origin`, `X-CodeMedic-Action: run-fixture`, `Content-Length: 0`, no `Transfer-Encoding`.
- Headers: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, CSP `default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'`.
- Local server may only run bundled fixtures (`POST /api/demo/<fixture>`), poll/cancel jobs, read history; no apply/export endpoint.
- `render_page` embeds JSON with `ensure_ascii` and `<` escaped as `\u003c`; UI renders all report fields with `textContent`/DOM creation only, never `innerHTML`.

### SQLite job lifecycle (`jobs.Jobs`)
- Single active job (concurrent start returns `None` -> HTTP 409); daemon worker thread; progress stage updates; `stop` Event cancellation -> `JobCancelled` -> status `cancelled`.
- On init, `running` rows become `interrupted` / `Server restarted`; schema `user_version` migrates v1 `reports` table to v2 `jobs`; retains max 100 rows; `history()` returns latest 30; errors truncated to 500 chars; connection closed via `contextlib.closing`.

## Recorded results: do not edit blindly
- `docs/corpus-results.json` and `codemedic/experiment.json` (plus `docs/VALIDATION.md` numbers derived from them) are recorded evidence, not generated automatically by any CLI command (`evaluate` and `benchmark` print JSON to stdout).
- Never hand-edit these JSONs or `docs/VALIDATION.md` metrics to make a test/check pass. Regenerate by running `python -m codemedic evaluate` / `benchmark` and only replace recorded files with explicit approval after verifying the fresh output against `docs/VALIDATION.md`.
- `dist/` and `build/` are generated artifacts; do not treat them as source.

## Verification commands and last known status (2026-12-25, Python 3.12.10, Windows)
- `python -m unittest discover -s tests -v` — PASS: 20 tests, OK (skipped=1: optional pytest dependency unavailable), ~8.1 s.
- `python -m codemedic evaluate` — PASS and matched `docs/VALIDATION.md`: 21 independently-validated, 2 test-suite-plausible, 5 abstained, 4 no-failure; localization Top-1 0.8929 (25/28), Top-3/5 1.0, MRR 0.9345; held-out ranker split: score/ochiai/tarantula/all three sklearn models 0.8889 Top-1 / 0.9259 MRR; stack/frequency 0.5556 / 0.7593.
- `python -m codemedic benchmark` — PASS: 8/8 fixtures independently-validated; all rankers 0.0 Top-1, 1.0 Top-3/5, 0.3333 MRR.
- `python -m codemedic doctor` — Python 3.12.10; docker `"unavailable"` (fails closed; Docker Desktop Linux daemon pipe not found).
- `python -m codemedic build-demo $env:TEMP\codemedic-demo-check` — exit 0.
- `python -m compileall -q codemedic tests` — use as quick syntax gate before tests.

Remaining unverified gaps: hosted CI has never run; Docker daemon / `python -m tests.docker_host` unverified; pytest-backed test skipped locally (pytest not installed); Chrome CDP browser check (`tests/browser_host.py` + `tests/browser.cjs`) unverified locally (documented Chrome Crashpad error); Python 3.13 untested locally.
