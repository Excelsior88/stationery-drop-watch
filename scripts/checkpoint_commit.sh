#!/usr/bin/env bash
# Only in the disposable checker checkout. A single normal fast-forward,
# never a retry on top of a different observation or a code change.
set -euo pipefail
scan="$RUNNER_TEMP/stock-scan"
base=$(git rev-parse HEAD)
case "$1" in
  save)
    paths=(data/stock.json data/changes.json data/pending-webhooks.json)
    ;;
  receipt)
    test -f "$scan/saved"
    paths=(data/pending-webhooks.json)
    ;;
  robots)
    paths=()
    ;;
  *) exit 1 ;;
esac
# The scanner runs outside the checkout. Save denials observed so far with
# each checkpoint, and on their own if there is no normal data commit.
changes=$(python "$(dirname "$0")/stock_checkpoint.py" robots)
if [[ "$changes" == changed ]]; then
  paths+=(data/robots-cache.json)
elif [[ -n "$changes" ]]; then
  echo "::error::Unexpected robots cache result."
  exit 1
elif [[ "$1" == robots ]]; then
  exit 0
fi
if [[ "$1" == receipt ]] && git diff --quiet HEAD -- "${paths[@]}"; then
  exit 0
fi
git fetch --no-tags origin main
python scripts/require_tested_code.py check "$TESTED_SHA" origin/main
if [[ "$base" != "$(git rev-parse origin/main)" ]]; then
  echo "::error::Main moved. Refusing to overwrite newer observations."
  exit 1
fi
git config user.name drop-watch-bot
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -- "${paths[@]}"
message="stock checkpoint $1"
if [[ "$1" == robots ]]; then message="robots access changes"; fi
git commit --only -m "data: $message $(date -u +%Y-%m-%dT%H:%MZ)" -- "${paths[@]}"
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
