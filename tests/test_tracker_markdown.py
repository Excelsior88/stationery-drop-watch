"""Only the tracker HTML should describe current availability. Do not offer bulk Markdown files."""
from html import unescape
from pathlib import Path
import re

from scripts import build_site as site


ROOT = Path(__file__).resolve().parents[1] / "site"


def test_no_public_tracker_markdown_or_discovery_links():
    for filename in ("sitemap.xml", "llms.txt"):
        text = (ROOT / filename).read_text()
        assert "/data/availability/" not in text
        assert "Shop availability in Markdown" not in text
    assert not list((ROOT / "data").rglob("*.md"))
    for slug, _ in site.NAV_TRACKERS:
        doc = (ROOT / slug / "index.html").read_text()
        assert doc.count(f'<link rel="canonical" href="{site.BASE + slug}">') == 1
        for marker in ("/data/availability/", "text/markdown", "All tracked listings with check times"):
            assert marker not in doc
        summary = doc.split("Stock and check times by shop</summary>", 1)[1].split("</details>", 1)[0]
        assert "<strong>" in summary and "<time " in summary
        assert "<a " not in summary and "download=" not in summary


def test_reused_build_output_cannot_keep_previous_tracker_exports(tmp_path, monkeypatch):
    monkeypatch.setattr(site, "SITE", tmp_path)
    old = tmp_path / "data" / "availability"
    old.mkdir(parents=True)
    exports = [old / (slug.rstrip("/") + ".md") for slug, _ in site.NAV_TRACKERS]
    for export in exports:
        export.write_text("old tracker file")
    keep = old / "other.txt"
    keep.write_text("unrelated")
    site.remove_old_tracker_exports()
    site.remove_old_tracker_exports()
    assert not any(export.exists() for export in exports)
    assert keep.read_text() == "unrelated"


def test_shop_summary_exposes_no_listing_urls_or_diagnostics():
    rows = [listing(status="unknown", error="internal diagnostic"),
            listing(gone_confirmed=True, url="https://example.org/removed"),
            listing(store="Example <script>", title="Private title", checked_at=None)]
    summary = site.availability_details(site.HOBO_TRACKER, rows)
    assert "Example &lt;script&gt;" in summary
    for marker in ("example.org", "internal diagnostic", "Private title", "<script>", "Observed "):
        assert marker not in summary


def listing(**overrides):
    return dict({"label": "Weeks · Bow & Tie", "title": "Japanese edition", "store": "Sample shop",
                 "store_id": "test", "url": "https://example.org/p(a)?variant=22&size=b",
                 "status": "in_stock", "checked_at": "2026-12-30T20:10:00+00:00"}, **overrides)


def test_calendar_points_to_verified_stock_without_promising_a_restock_date():
    doc = (ROOT / "hobonichi-2027/index.html").read_text()
    answer = doc.split("When will Hobonichi 2027 restock?</h2>", 1)[1].split("</p>", 1)[0]
    assert "no single date" in answer
    for dest in ("hobonichi-techo-2027-original-a6", "hobonichi-techo-2027-cousin-a5", "hobonichi-weeks-2027"):
        assert f'href="/{dest}/"' in answer


def test_paused_shop_is_distinct_from_a_failed_check():
    paused = listing(status="unknown", robots_paused=True)
    html = site.availability_details(site.HOBO_TRACKER, [paused])
    assert "Check paused" in html and "couldn" not in html.lower()
    assert "Observed " not in html and "<time" not in html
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

def test_display_range_keeps_latest_timestamp_when_same_minute(monkeypatch):
    monkeypatch.setattr(site, "stock", {"run_started": "2026-12-30T20:00:00Z"})
    early = listing(checked_at="2026-12-30T20:10:01+00:00")
    later = listing(checked_at="2026-12-30T20:10:58+00:00")
    for render in (site.checked_line, lambda ls: site.availability_details(site.HOBO_TRACKER, ls)):
        line = render([early, later])
        assert line.count("<time ") == 1 and later["checked_at"] in line
        assert render([early, listing(checked_at="2026-12-30T20:11:00+00:00")]).count("<time ") == 2
        # Both local clocks show 1:10 at the autumn transition, an hour apart.
        fall = [listing(checked_at=f"2026-11-01T{hour}:10:00+00:00") for hour in ("05", "06")]
        assert render(fall).count("<time ") == 2


def test_comparisons_agree_with_mixed_scan_summary(monkeypatch):
    end = "2026-12-30T20:10:00+00:00"
    monkeypatch.setattr(site, "stock", dict(run_started="2026-12-30T20:00:00Z",
                                          run_finished=end, checkpoint_shops=["test"]))
    for kwargs, expected in [
        ({}, "Previous observation"),
        ({"checked_at": "2026-12-30T20:10:01+00:00"}, "Observed"),
        ({"status": "unknown"}, "Attempted"),
        ({"status": "unknown", "robots_paused": True}, "Check paused"),
        ({"status": "unknown", "gone_confirmed": True}, "Listing unavailable"),
    ]:
        row = listing(type="book", **kwargs)
        packed = site.tracker_rows([row])
        assert bool(packed[0].get("previous")) == (expected == "Previous observation")
        for html in (site.compare_product(packed), site.status_rows([row])):
            assert expected in html
            if expected != "Observed":
                assert "Observed " not in html
            if expected in ("Check paused", "Listing unavailable"):
                assert "Attempted " not in html
