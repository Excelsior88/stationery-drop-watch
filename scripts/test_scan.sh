#!/usr/bin/env bash
# Exact safety suites, no discovery of unrelated page tests. A missing
# required suite or an empty selection fails pytest. No production secrets.
set -euo pipefail
checks=(
  tests/test_inventory_snapshot.py::SnapshotTests
  tests/test_shop_scan.py
  tests/test_robots_blocks.py
  tests/test_robots_forbidden.py
  tests/test_checker_curl_fallback.py
  tests/test_listing_review.py::FallbackTests
  tests/test_dead_link_checks.py::GoneDetectionTests
  tests/test_dead_link_checks.py::GoneStateTests
  tests/test_ink_tracker.py::StatusTests
  tests/test_ink_tracker.py::BaselineTests
  tests/test_ink_tracker.py::RetireTests
  tests/test_ink_alert_trigger.py
  tests/test_audit_pr1_checker_webhooks_deploy.py
  tests/test_alert_catalog_guard.py
  tests/test_alert_speed.py
  tests/test_unknown_gap_events.py
  tests/test_sdw11_preorder_restock_dec26.py
  tests/test_live_observation_ready.py
  tests/test_sdw02_pending_before_commit.py
  tests/test_sdw23_unknown_pending.py
  tests/test_runner_403_guards.py::MassBlockGuardTests
  tests/test_stock_checkpoint.py
  tests/test_shared_restock_upload.py
  tests/test_publication_guards.py
  tests/test_require_fresh_pages_artifact.py
  tests/test_sdw03_tested_revision.py
)
# The retailer reader and integrity guard can land independently. Once the
# corresponding code is present, require its tests too.
if grep -q '^def classify_shopify_listing(' scripts/checker.py; then
  checks+=(tests/test_invalid_shop_observations.py)
fi
if [[ -f scripts/feed_integrity.py ]]; then
  checks+=(tests/test_feed_integrity.py)
fi
python -m pytest -q "${checks[@]}"
