# CodeMedic validation and case study

The local distributable carries version 1.0.0. GitHub rejected the commit request with an integration permissions error, so a verified stable commit, hosted CI, release URL and Cloudflare URL are unavailable.

## Results

| Evidence | Measured outcome |
| --- | --- |
| Original fixture suite | 8 cases with an independently validated repair |
| Extended synthetic corpus | 32 cases across arithmetic, boundary, Boolean, return, indexing, collection, ambiguous, unsupported and clean scenarios |
| Extended localization | Top 1 25/28, Top 3 and Top 5 28/28, MRR 0.935 |
| Extended repair outcomes | 21 independently validated, 2 plausible-only ambiguous cases, 5 abstentions, 4 clean cases |
| Extended candidate outcomes | 73 candidates, 30 full-suite passes, 21 independent passes, 13 regressions |
| Extended execution time | 0.50–1.78 seconds per measured repair case on the local machine |
| Extended held-out rankers | 14 training, 5 validation and 9 held-out programs by family. The combined ranker, Ochiai, Tarantula and all three learned models reached 8/9 Top 1, 9/9 Top 3 and MRR 0.926. Stack and frequency reached 5/9 Top 1. |
| Historical held-out rankers | Six training cases and two held-out cases grouped by operator family. Logistic regression, decision tree and random forest tied the statistical baselines at 0/2 Top 1, 2/2 Top 3 and MRR 0.333. |

Research inputs are synthetic. The historical learned-ranker comparison remains separate from the extended corpus. The independent tests execute after plausible candidates are generated. The recorded fault labels are used for scoring, and the program snapshot excludes those labels. The extended corpus does not establish performance on external projects. Real-world bug validation, resource profiling and broader ML evaluation remain open.

## Recorded workspace captures

[Desktop](workspace-desktop.png) · [Tablet](workspace-tablet.png) · [Mobile](workspace-mobile.png)

## Case study

A capacity function rejects a request whose usage exactly equals its capacity. The initial suite detects the boundary failure. Both an inclusive comparison and an equality-only comparison pass the public examples. The independent contract also exercises usage below capacity, where the equality-only candidate fails. The accepted patch changes a single operator. This case shows why ordinary suite success establishes plausibility and independent evidence can change the result.

## Verification limits

Windows ran 20 tests with 19 passing and one skipped because pytest was unavailable. Main-thread executable-line tracing measured 82.2% for the engine and 89.1% for patch approval. These measurements omit child-process and worker-thread coverage. Windows tests exercise the core engine, approval, runtime timeout, job persistence and cancellation, and the actual local HTTP workflow. The optional pytest test requires pytest in the testing environment. The recorded demo was inspected in Brave at desktop, 820 px tablet and 375 px mobile widths. Fixture navigation, candidate selection and approval gating were exercised in the browser. Automated browser verification encountered a Windows Chrome Crashpad startup error. Hosted CI includes Ubuntu Chrome and Docker verification and has not run. The local Docker Desktop Linux daemon was unavailable. Imported runs fail closed. Live loopback HTTP tests passed from the local test process. Brave could not connect to the loopback server started by the execution environment. Live browser job workflows, automated accessibility checks and cross-platform coverage remain unverified.

## Interview preparation

- Explain how Ochiai balances failing and passing test coverage, and why ranking identifies candidates for investigation rather than causal proof.
- Walk through the equality-only capacity patch and the independent example that rejects it.
- Explain what happens when a user approves a diff after editing the source checkout.
- Explain the fixture-only browser boundary and the Docker execution model for reviewed repositories.

## Portfolio bullets

- Built an automated Python repair engine combining AST-backed source inspection, per-test tracing, Ochiai and Tarantula diagnostics, and bounded source transformations.
- Verified candidates from clean snapshots across 40 synthetic cases, with independently validated repairs in 29 cases and explicit handling of ambiguous, unsupported and clean programs.
- Implemented an approval workflow using exact patch hashes, stale-source checks and one-file atomic replacement.
- Built a loopback repair workspace with SQLite-backed progress, cancellation, history and recorded static evidence.
