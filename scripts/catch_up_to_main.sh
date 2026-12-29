#!/usr/bin/env bash
# Move this run's checkout onto the latest main code while keeping this run's checked data files.
# Used before a mid-run site publish (stock and ink restock pings): a run that started on an
# older main must not deploy old templates over a newer code deploy (Dec 16, 2026, PR #261).
# Only the checker's own output files are carried over. Nothing is committed.
# SDW-03: catch up only when main's code is still the revision this run tested. Data-only
# commits (stock/ink snapshots) may land after that SHA. Untested code is not checked out
# and is not published (exit 2).
set -euo pipefail
tested="${TESTED_SHA:-}"
if ! [[ "$tested" =~ ^[0-9a-f]{40}$ ]]; then
  echo "TESTED_SHA is missing or not a 40-character commit sha. Not catching up."
  exit 1
fi
git fetch --no-tags origin main
set +e
python3 scripts/require_tested_code.py check "$tested" origin/main
tested_code=$?
set -e
if [ "$tested_code" -eq 2 ]; then
  echo "Main has code that did not pass this run's regression tests. Not catching up and not publishing that revision."
  exit 2
fi
if [ "$tested_code" -ne 0 ]; then
  echo "Could not confirm that main still matches the tested code revision."
  exit "$tested_code"
fi
if [ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ]; then
  echo "Already on the latest main ($(git rev-parse --short HEAD))."
  exit 0
fi
# With no local work, adopt the newer data outright. Otherwise the fresh
# events already collected against HEAD must still describe the same inputs.
local_data=$(git status --porcelain --untracked-files=all -- data/)
if [ -z "$local_data" ]; then
  git reset --hard origin/main
  git clean -fd -- site
  exit 0
fi
python3 scripts/require_tested_code.py observations HEAD origin/main
results=$(mktemp -d)
for f in data/stock.json data/changes.json data/robots-blocks.json data/dead-links.json \
         data/pending-webhooks.json data/robots-cache.json \
         data/inks/stock.json data/inks/changes.json data/inks/retired.json; do
  if [ -f "$f" ]; then
    mkdir -p "$results/$(dirname "$f")"
    cp "$f" "$results/$f"
  fi
done
echo "Main moved during this run; moving from $(git rev-parse --short HEAD) to $(git rev-parse --short origin/main) with this run's data."
git reset --hard origin/main
git clean -fd -- site
# Latest main may already have checked listings this run started too early to see.
main_stock=$(mktemp)
cp data/stock.json "$main_stock"
cp -a "$results/." .
python3 scripts/keep_unseen_catalog_stock.py "$main_stock"
