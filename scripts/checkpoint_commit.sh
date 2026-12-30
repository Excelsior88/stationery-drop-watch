#!/usr/bin/env bash
# Only in the disposable checker checkout. A single normal fast-forward,
# never a retry on top of a different observation or a code change.
set -euo pipefail
scan="$RUNNER_TEMP/stock-scan"
base=$(git rev-parse HEAD)
git fetch --no-tags origin main
python scripts/require_tested_code.py check "$TESTED_SHA" origin/main
if [[ "$base" != "$(git rev-parse origin/main)" ]]; then
  echo "::warning::Main moved. Deferring the checkpoint to the full scan."
  exit 1
fi
case "$1" in
  save)
    paths=(data/stock.json data/changes.json data/pending-webhooks.json)
    ;;
  receipt)
    test -f "$scan/saved"
    paths=(data/pending-webhooks.json)
    git diff --quiet HEAD -- "${paths[@]}" && exit 0
    ;;
  *) exit 1 ;;
esac
git config user.name drop-watch-bot
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -- "${paths[@]}"
git commit --only -m "data: stock checkpoint $1 $(date -u +%Y-%m-%dT%H:%MZ)" -- "${paths[@]}"
if ! git push origin HEAD:main; then
  # Keep HEAD at the original inputs for the normal compare/retry guards.
  # An ambiguous push is also protected by the observation-base check.
  git reset --mixed "$base"
  exit 1
fi
if [[ "$1" == save ]]; then
  git rev-parse HEAD > "$scan/saved"
  echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"
fi
