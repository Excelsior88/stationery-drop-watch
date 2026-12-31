"""Read the built files just as a consumer without JavaScript would."""
from collections import Counter
from datetime import datetime
from html import unescape
import json
from pathlib import Path
import re

from scripts import build_site as site
from scripts.require_tested_code import is_allowed_data_path

ROOT = Path(__file__).resolve().parents[1] / "site"


def test_every_tracker_publishes_a_discoverable_same_build_alternative():
    llms = (ROOT / "llms.txt").read_text()
    sitemap = (ROOT / "sitemap.xml").read_text()
    paths = set()
    for fname, _ in site.NAV_TRACKERS:
        doc = (ROOT / fname / "index.html").read_text()
        path = f"data/availability/{fname.rstrip('/')}.md"
        url = site.BASE + path
        paths.add(ROOT / path)
        assert is_allowed_data_path("site/" + path)
        assert doc.count(f'<link rel="alternate" type="text/markdown" href="{url}">') == 1
        assert doc.count(f'<link rel="canonical" href="{site.BASE + fname}">') == 1
        assert url in llms and url not in sitemap
        # The edge converter can discard all of these, including the fallback shop list.
        visible = re.sub(r"<(noscript|script|style|header|nav|footer)\b[^>]*>.*?</\1>",
                         "", doc, flags=re.S | re.I)
        assert f'<a href="{url}" type="text/markdown">' in visible
        assert "Stock and check times by shop" in visible
        assert "Observed " in visible
        blocks = [json.loads(s) for s in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S)]
        page, = [b for b in blocks if b["@type"] == "CollectionPage"]
        media = page["associatedMedia"]
        assert media["contentUrl"] == url and media["encodingFormat"] == "text/markdown"
        md = (ROOT / path).read_text()
        assert f"[Stationery Drop Watch]({site.BASE + fname})" in md
        for instant in media.get("temporalCoverage", "").split("/"):
            if instant:
                assert instant in md
    assert set((ROOT / "data/availability").glob("*.md")) == paths


def test_markdown_covers_public_feeds_once_with_exact_destination_status_and_time():
    # Compare against the published feeds, independently of the Markdown renderer.
    expected, actual = Counter(), Counter()
    for feed in ("stock.json", "inks/stock.json"):
        for row in json.loads((ROOT / "data" / feed).read_text())["products"]:
            if row.get("gone_confirmed"):
                expected[("", site.GONE_LABEL, "")] += 1
                continue
            label = "Check paused" if row.get("robots_paused") else site.STATUS[row["status"]]
            checked = row.get("checked_at")
            at = datetime.fromisoformat(checked).isoformat() if checked and not row.get("robots_paused") else ""
            expected[(row["url"], label, at)] += 1
    for file in (ROOT / "data/availability").glob("*.md"):
        for line in file.read_text().splitlines():
            if not line.startswith("- "):
                continue
            shop, result = line.rsplit(" — **", 1)
            url = re.search(r"\]\(<(https://[^>]+)>\)$", shop)
            status, stamp = result.split("**", 1)
            at = re.search(r" \d{4}-\d\d-\d\dT\S+$", stamp)
            actual[(unescape(url[1]) if url else "", status, at[0].strip() if at else "")] += 1
    assert actual == expected


def listing(**overrides):
    return dict({"label": "Weeks · Bow & Tie", "title": "Japanese edition", "store": "Sample shop",
                 "store_id": "test", "url": "https://example.org/p(a)?variant=22&size=b",
                 "status": "in_stock", "checked_at": "2026-12-30T20:10:00+00:00"}, **overrides)


def test_checkpoint_distinguishes_individual_variants_even_at_the_same_shop(monkeypatch):
    monkeypatch.setattr(site, "stock", dict(run_started="2026-12-30T20:00:00Z",
                                            run_finished="2026-12-30T20:10:00Z", checkpoint_shops=["test"]))
    md = site.availability_markdown(site.HOBO_TRACKER, "Weeks", [
        listing(), listing(status="preorder", checked_at="2026-12-30T15:11:00-05:00",
                           title="English edition", url="https://example.org/p(a)?variant=11&size=b"),
    ])
    assert "scan is in progress" in md
    assert "Bow & Tie · Japanese edition" in md and "variant=22&size=b" in md
    assert "**In stock** · Previous observation 2026-12-30T20:10:00+00:00" in md
    assert "English edition" in md and "variant=11&size=b" in md
    assert "**Preorder** · Observed 2026-12-30T15:11:00-05:00" in md


def test_carried_ink_never_takes_the_new_stationery_time(monkeypatch):
    monkeypatch.setattr(site, "INK_CARRIED", True)
    monkeypatch.setattr(site, "INK_STOCK", {"run_started": "2026-12-30T20:00:00Z"})
    monkeypatch.setattr(site, "stock", {"run_started": "2026-12-30T22:00:00Z"})
    ink = listing(ink="Inkvent", label="Sample Blue", color="Ocean", title="50 ml")
    for pending in (False, True):
        if pending:
            monkeypatch.setitem(site.stock, "checkpoint_shops", ["test"])
        md = site.availability_markdown(site.INK_SLUG + "/", "Ink", [ink])
        assert ("pending" in md) == pending
        assert ("failed" in md) != pending
        assert "Inkvent · Sample Blue · Ocean · 50 ml" in md
        assert "Previous observation 2026-12-30T20:10:00+00:00" in md
        assert "22:00" not in md


def test_unverified_and_gone_rows_cannot_create_stock_evidence_or_inject_markdown():
    rows = [listing(status="unknown", error="private-error", title="A\n# <script> [label](bad)"),
            listing(status="unknown", robots_paused=True, url="javascript:void(0)"),
            listing(gone_confirmed=True, url="https://example.org/dead")]
    md = site.availability_markdown(site.HOBO_TRACKER, "Weeks", rows)
    assert "Couldn't check** · Attempted" in md and "**Check paused**" in md
    assert site.GONE_LABEL in md
    assert not site.observation_bounds(rows)
    for bad in ("private-error", "<script>", "[label](bad)", "\n# ", "javascript:", "/dead",
                "**Sold out**", "**In stock**", "Observed "):
        assert bad not in md
    missing = site.availability_markdown(site.HOBO_TRACKER, "Weeks", [listing(checked_at=None)])
    assert "Check time unavailable" in missing and "Observed " not in missing


def test_calendar_points_to_verified_stock_without_promising_a_restock_date():
    doc = (ROOT / "hobonichi-2027/index.html").read_text()
    answer = doc.split("When will Hobonichi 2027 restock?</h2>", 1)[1].split("</p>", 1)[0]
    assert "no single date" in answer
    for dest in ("hobonichi-techo-2027-original-a6", "hobonichi-techo-2027-cousin-a5", "hobonichi-weeks-2027"):
        assert f'href="/{dest}/"' in answer


def test_paused_shop_is_distinct_from_a_failed_check_in_html_and_markdown():
    paused = listing(status="unknown", robots_paused=True)
    html = site.availability_details(site.HOBO_TRACKER, [paused])
    assert "Check paused" in html and "couldn" not in html.lower()
    assert "Observed " not in html and "<time" not in html
    md = site.availability_markdown(site.HOBO_TRACKER, "Weeks", [paused])
    assert "**Check paused**" in md and "Attempted" not in md
    mixed = site.availability_details(site.HOBO_TRACKER, [paused, listing(status="unknown")])
    assert "Check paused" in mixed and "1 couldn" in mixed and "2 couldn" not in mixed


def test_checkpoint_shop_splits_previous_from_new_observations(monkeypatch):
    old = "2026-12-30T20:10:00+00:00"
    new = "2026-12-30T20:11:00+00:00"
    monkeypatch.setattr(site, "stock", dict(run_started="2026-12-30T20:00:00Z",
                                          run_finished=old, checkpoint_shops=["test"]))
    earlier = listing(checked_at=old)
    html = site.availability_details(site.HOBO_TRACKER, [earlier])
    assert "Previous observation" in html and "Observed " not in html
    mixed = site.availability_details(site.HOBO_TRACKER,
                                      [earlier, listing(status="preorder", checked_at=new)])
    assert re.search(r'Previous observation <time [^>]*datetime="' + re.escape(old) + '"', mixed)
    assert re.search(r'Observed <time [^>]*datetime="' + re.escape(new) + '"', mixed)
    assert mixed.count("<time ") == 2
    assert "1 preorder" in mixed and "1 in stock" in mixed


def test_carried_ink_shop_has_no_fresh_observation_even_within_ink_run(monkeypatch):
    monkeypatch.setattr(site, "INK_CARRIED", True)
    monkeypatch.setattr(site, "INK_STOCK", {"run_started": "2026-12-30T20:00:00Z"})
    monkeypatch.setattr(site, "stock", {"checkpoint_shops": ["test"]})
    for checkpoint in (True, False):
        if not checkpoint:
            monkeypatch.delitem(site.stock, "checkpoint_shops")
        html = site.availability_details(site.INK_SLUG + "/", [listing()])
        assert "Previous observation" in html and "Observed " not in html
        assert 'datetime="2026-12-30T20:10:00+00:00"' in html


def test_ink_filter_keeps_shop_title_and_variant_once_in_search_payload():
    row = listing(ink_id="ink", store="Example Pens", title="Bottle", label="Cobalt")
    fields = unescape(site.listings_attr([row])).split('"')[1].split("|")
    assert fields[5] == "Example Pens"
    assert fields[6] == "Bottle Cobalt"
