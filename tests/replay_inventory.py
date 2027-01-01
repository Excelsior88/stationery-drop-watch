"""Slow, offline replay for catalog reviews. Run with python -B tests/replay_inventory.py.

Rebuild the affected page once per single removal. Exercise the reviewed catalog
assertions for one Shopify handle at a time, including all sibling variants.
No checker requests, files, history or test approvals are persisted.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import build_site as site
import test_baum_exact_variants as baum
import test_checker_politeness_nov20 as pen
import test_full_store_coverage as coverage
import test_hon_sheep_weeks_designs as hon
import test_indie_tomoe_river_planners_dec26 as planners
import test_laywines_leuchtturm_dec13 as lay
import test_snufkin_poppy_red_pages as designs
import test_starlight_weeks as star
import test_tracker_accuracy_pr3_dec26 as tracker
import test_weeks_colors_va as weeks
from reviewed_urls import APPROVED_MOVES, reviewed_url


def removals():
    group = next(g for g in site.GROUPS if g["slug"] == site.TOMOE_SLUG)
    tomoe = site.section_products("tomoe")
    books = [row for row in site.stock["products"] if row["store_id"] != "1101"
             and row.get("canonical") in ("weeks-moomin-snufkin", "weeks-mega-poppy-red")]
    gone = dict(status="unknown", gone=True, gone_confirmed=True)
    case = planners.IndieTomoeRiverPageTests()
    for row in tomoe:
        with patch.dict(row, gone):
            case.doc = site.build_group(group)[1]
            case.test_collapsible_brand_accordions_in_owner_order()
            case.test_in_stock_before_sold_out()
    print(f"Tomoe single removals: {len(tomoe)} passed", flush=True)
    designs.SnufkinPoppyRedTests.setUpClass()
    for row in books:
        with patch.dict(row, gone):
            designs.SnufkinPoppyRedTests().test_built_pages_show_stores_signup_and_approximate_restock_times()
    print(f"Snufkin and Poppy Red single removals: {len(books)} passed", flush=True)


def fox_red():
    group = next(g for g in site.GROUPS if g["slug"] == site.EVERYDAY_SLUG)
    row = next(r for r in site.stock["products"] if r.get("canonical") == "lt-hardcover-a5-ruled"
               and r["store_id"] == "buchan" and "Fox Red" in r["label"])
    cases = json.loads((ROOT / "tests/fixtures/inventory/scenarios.json").read_text())
    for state in cases["observations"]:
        with patch.dict(row, dict({"gone": False, "gone_confirmed": False}, **state)):
            page = site.build_group(group)[1]
            with patch.object(Path, "read_text", return_value=page):
                tracker.PerListingFilterTests().test_ruled_card_reflects_each_current_listing()
    print(f"Fox Red page states: {len(cases['observations'])} passed", flush=True)


def moves():
    cfg = json.loads((ROOT / "stores.json").read_text())
    stock = json.loads((ROOT / "data/stock.json").read_text())
    saved = {row["url"]: row for row in stock["products"]}
    pins = set().union(*(d.values() for d in weeks.URLS.values()), hon.NEW_URLS,
                       designs.SNUFKIN.values(), designs.POPPY.values(), lay.NEW_URLS, star.URLS.values())
    bases = {reviewed_url(url).split("?")[0] for url in pins if url}
    groups = {}
    for shop in cfg["stores"]:
        if shop.get("platform") != "shopify" or shop.get("link_only"):
            continue
        for item in shop["products"]:
            base = item["url"].split("?")[0]
            if base in bases:
                groups.setdefault(base, []).append((shop["id"], item))
    if not groups:
        raise AssertionError("No reviewed Shopify products found")

    # Use the same inputs in each catalog assertion. The histories stay under
    # their original URLs. This exercises test expectations, not a data migration.
    test_cases = (weeks.WeeksColorsVaTests(), hon.HonSheepWeeksDesignsTests(), designs.SnufkinPoppyRedTests(),
                  star.StarlightWeeksTests(), lay.LaywinesLeuchtturmTests(), baum.BaumExactVariantTests(),
                  pen.CatalogFixTests(), coverage.FullStoreCoverageTests())
    w, h, d, s, l, b, p, c = test_cases
    for case in test_cases:
        case.cfg = case.stores = cfg
        case.stock = stock
        case.changes = site.changes
    l.lay = next(shop for shop in cfg["stores"] if shop["id"] == "laywines")
    original_for = {new: old for old, (new, _, _) in APPROVED_MOVES.items()}
    for base, products in groups.items():
        with ExitStack() as stack:
            stack.enter_context(patch.dict(APPROVED_MOVES))
            for sid, item in products:
                old = item["url"]
                new = old.replace(base, base + "-reviewed", 1)
                APPROVED_MOVES[original_for.get(old, old)] = (new, sid, item["canonical"])
                stack.enter_context(patch.dict(item, url=new))
                stack.enter_context(patch.dict(saved[old], url=new))
            w.test_catalog_keeps_each_design_and_the_old_urls()
            h.test_verified_shop_urls_and_conflicts_left_out()
            h.test_new_rows_are_first_observations_only()
            d.test_catalog_lists_exactly_the_verified_shops()
            d.test_standard_size_poppy_red_is_not_on_the_mega_page()
            s.test_catalog_lists_the_verified_shops_once()
            l.expected_urls = {reviewed_url(url) for url in lay.NEW_URLS}
            l.rows = [item for item in l.lay["products"] if item["url"] in l.expected_urls]
            l.stock = {row["url"]: row for row in stock["products"]}
            l.test_twenty_nine_rows_match_variant_conventions()
            l.test_checker_classified_every_new_row()
            b.test_aggregate_urls_are_gone_and_each_variant_is_separate()
            p.test_pen_boutique_hon_a6_labels_are_distinct_and_history_stays()
            c.test_new_rows_are_baseline_and_old_history_stays()
    print(f"Reviewed Shopify handles: {len(groups)} passed ({sum(map(len, groups.values()))} listings)", flush=True)


if __name__ == "__main__":
    moves()
    fox_red()
    removals()
