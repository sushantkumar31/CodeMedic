# Security model

CodeMedic assumes an operator-controlled, quiescent checkout and reviewed provenance. A repository can still influence or falsify its test results through Python runtime behavior. Treat resulting patches as suggestions that require review.

Imported execution requires explicit CLI acceptance and a prepared Linux Docker image. Containers use network-disabled execution, a non-root user, dropped capabilities, no privilege escalation, a read-only root and snapshot, and resource and time bounds. Only disposable source and the harness are mounted. The Docker socket, host environment files and credentials are excluded. Docker shares a kernel with its host and requires current security updates. Docker runtime properties need validation on an available engine.

The original repository is excluded from test mounts. Analysis and candidate verification operate on copies. Direct application requires approval of an exact diff SHA-256, checks all snapshotted source and test hashes, regenerates the candidate, and atomically replaces the affected source file. The check and replacement cannot prevent edits from noncooperating processes during the final filesystem operation, so avoid concurrent changes while applying. Reports are local operator input and filenames can carry private details. Keep imported reports private and inspect them before sharing.

The local workspace only runs bundled fixtures. It binds to loopback, checks Host and Origin, requires a custom action header, and renders untrusted evidence as text. It stores up to 100 fixture jobs locally. The public static build includes only project-owned fixture evidence and benchmark comparisons.
