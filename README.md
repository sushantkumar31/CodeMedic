# CodeMedic

CodeMedic reproduces Python test failures, ranks suspicious source lines, proposes focused edits, and verifies candidates in fresh snapshots. It provides a local workspace for project-owned examples and a Docker-backed CLI for repositories you have reviewed.

![Recorded Capacity patch review on desktop](docs/workspace-desktop.png)

**Stable release:** [CodeMedic v1.0.0](https://github.com/sushantkumar31/CodeMedic/releases/tag/v1.0.0) · [Standalone ZIP](https://github.com/sushantkumar31/CodeMedic/releases/download/v1.0.0/CodeMedic-source.zip)

**Live demo:** [codemedic.pages.dev](https://codemedic.pages.dev/)

## Start locally

Use Python 3.12 or 3.13. Extract the standalone ZIP and open a terminal in the extracted CodeMedic folder.

    python -m codemedic serve

Open [the workspace](http://127.0.0.1:8765/). Run **Capacity** to see a reproduced failing assertion and compare the accepted boundary patch with a candidate rejected by an independent contract. The workspace shows source, candidate changes, verification stages and recent repair history. It can cancel a running fixture and export an explicitly approved patch.

## Diagnose a repository

    python -m codemedic inspect C:\path\to\project
    docker pull python:3.12-slim
    python -m codemedic doctor
    python -m codemedic repair C:\path\to\project --accept-risk | Set-Content -Encoding utf8 report.json

For a supported pytest project, build the dedicated image from the CodeMedic folder, then select the pytest framework.

    docker build -f Dockerfile.pytest -t codemedic-pytest:3.12 .
    python -m codemedic repair C:\path\to\project --framework pytest --accept-risk | Set-Content -Encoding utf8 report.json

Imported projects must fit the source-only snapshot. Discoverable imports, standard-library dependencies and Python fixtures are supported by design. The pytest image adds pytest and its dependencies. Project-specific dependency installation, pytest plugins, arbitrary configuration and data-file fixtures are outside the supported setup. Verify your environment with the Docker-backed checks before relying on imported results.

Approve the SHA-256 shown for the exact passing diff you reviewed.

    python -m codemedic export report.json approved.diff --approve-patch PATCH_SHA256
    python -m codemedic apply report.json C:\path\to\project --approve-patch PATCH_SHA256

Apply compares the current snapshot with the original hashes, regenerates the exact candidate from the current source, and replaces one file only after the approval and freshness checks. Use a quiescent checkout under your control. A passing imported candidate remains test-suite-plausible unless it has been checked against an independent contract.

## Architecture

```mermaid
flowchart LR
    S["Source snapshot"] --> E["Isolated test runner"]
    S --> A["AST inspection"]
    E --> R["Fault ranking"]
    A --> R
    R --> G["Candidate generator"]
    G --> V["Fresh-snapshot verification"]
    V --> H["Human review and approval"]
```

The parent process organizes the snapshot and the harness traces individual tests. Localization records Ochiai, Tarantula, failing-test frequency and stack evidence. The deterministic ranker combines Ochiai and stack evidence. The generator edits comparison, arithmetic and Boolean operators and selected small integer literals. For both test frameworks, candidates run the full discovered suite from a clean snapshot. The verifier classifies targeted and regression outcomes from that run and runs a separate contract when one is available.

## Reproduce the evidence

    python -m unittest discover -s tests -v
    python -m codemedic evaluate
    python -m codemedic benchmark
    python -m codemedic build-demo dist/site

Install the optional research extra to compare the learned rankers locally.

    python -m pip install ".[research]"

The project includes eight original fixtures and 32 additional synthetic cases. The extended set includes repairable, ambiguous, unsupported and clean programs. Read the [validation report](docs/VALIDATION.md) and [security threat model](SECURITY.md) for the measured results and limits.

## Deploy the recorded demo

Configure Cloudflare Pages Git integration for CodeMedic only. Use main as the production branch, repository root as the root directory, `python3 -m codemedic build-demo dist/site` as the build command, and `dist/site` as the output directory. The demo uses precomputed fixture evidence and contains no live execution or patch application endpoints.
