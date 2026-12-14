#!/usr/bin/env python3
"""Skip a checker publish when the DMCA agent secrets are not in this run.

Dec 14, 2026, Actions run 49225820971: a push was rejected, the job reset onto
the commit that reads the agent name, phone and email from Actions secrets, and
that already-running job did not have those secrets. build_site.py stopped
instead of writing placeholder contact details, and the job went red.

Exit 2 and skip_publish=true mean the same safe stop, without a red job.
Exit 0 when the secrets are present. Secret values are never printed.
"""
import os
import sys

# Same names as DMCA_ENV in scripts/build_site.py. tests/test_dmca_publish_guard.py checks that.
KEYS = ("SDW_DMCA_AGENT_NAME", "SDW_DMCA_PHONE", "SDW_DMCA_EMAIL")


def missing_secrets(env, keys=KEYS):
    """Names that are unset or blank. Order follows keys."""
    return [key for key in keys if not (env.get(key) or "").strip()]


def notice(missing):
    listed = ", ".join(missing)
    return (f"DMCA agent secrets are not in this run ({listed}). "
            "Skipping publish so placeholder contact details are not deployed.")


def emit(skip, message):
    if skip:
        print(f"::notice::{message}")
    else:
        print(message)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"skip_publish={'true' if skip else 'false'}\n")


def main():
    missing = missing_secrets(os.environ)
    if missing:
        emit(True, notice(missing))
        return 2
    emit(False, "DMCA agent secrets are present. Continuing the build.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
