# Scan checks and release tests

A push rebuild, a test ping and any dispatch without matching release evidence use
the full site build, Python tests and Node checks. The independent regression
workflow still runs the complete suite on pull requests and pushes to main.

A normal main dispatch can run `bash scripts/test_scan.sh` instead when the
latest push run of the regression workflow on main completed successfully for
the same code. The check compares the checked-out SHA and the tested commit,
allowing only plain files in the existing generated data and site paths.
Actions access for this lookup is read-only. Unavailable evidence, a failed
or pending run, changed code, or an inconclusive comparison selects full tests.

The dedicated suite checks observations, retailer rules, restock transitions,
webhook state, checkpoints, revision safety and publication gates without
building pages or starting a browser. A failed required step stops the job.
A shortened check cannot authorize another code revision. The production job
still validates the revision after syncing main and retains its build,
artifact, publication and alert checks.

Run the dedicated suite from the repository root with the Python development
requirements installed. Its HTTP fixtures need loopback access. Include new
scan-critical test files in the explicit suite when changing checker behavior.
