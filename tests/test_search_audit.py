"""Check the generated HTML as crawlers and readers receive it, without network calls."""
from html import unescape
import json
from pathlib import Path
import re

from scripts.audit_search import BASE, audit


def test_built_search_and_answer_parity():
    root = Path(__file__).resolve().parents[1] / "site"
    counts, errors = audit(root)
    assert errors == [], errors[:12]
    assert counts["sitemap_pages"] > 1
    assert counts["FAQ_answers"] >= counts["FAQ_pages"] > 0
    assert counts["item_lists"] > 0


def test_built_pages_never_link_confirmed_removals():
    root = Path(__file__).resolve().parents[1] / "site"
    gone = {r["url"] for feed in ("stock.json", "inks/stock.json")
            for r in json.loads((root / "data" / feed).read_text())["products"] if r.get("gone_confirmed")}
    for path in root.rglob("*.html"):
        doc = path.read_text()
        links = {unescape(u) for u in re.findall(r'<a\b[^>]*\shref="([^"]+)"', doc)}
        assert not (links & gone), (path, links & gone)
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S):
            data = json.loads(block)
            if data.get("@type") == "ItemList":
                entries = data["itemListElement"]
                assert data.get("numberOfItems", len(entries)) == len(entries), path
                for pos, entry in enumerate(entries, 1):
                    assert entry.get("position", pos) == pos, path
                    assert entry.get("url") not in gone, (path, entry)


def test_reject_wrong_canonical_broken_anchor_and_misleading_answers(tmp_path):
    sold = BASE + "sold-out-everywhere/"
    (tmp_path / "robots.txt").write_text(f"Sitemap: {BASE}sitemap.xml")
    (tmp_path / "sitemap.xml").write_text(
        f"<urlset><url><loc>{BASE}</loc></url><url><loc>{sold}</loc></url></urlset>")
    (tmp_path / "index.html").write_text(
        '<title>Home</title><meta name="description" content="One">'
        f'<link rel="canonical" href="{sold}"><a href="{sold}#missing">Stock</a>')
    page = tmp_path / "sold-out-everywhere"
    page.mkdir()
    faq = {"@type": "FAQPage", "mainEntity": [
        {"name": "In stock?", "acceptedAnswer": {"text": "Yes"}}]}
    items = {"@type": "ItemList", "numberOfItems": 2, "itemListElement": [{"url": sold}]}
    (page / "index.html").write_text(
        '<title>Stock</title><meta name="description" content="Two">'
        f'<link rel="canonical" href="{sold}"><p>In stock? No</p>'
        '<ul class="link-list soldout-list"><li><a href="/">Item</a></li></ul>'
        + "".join(f'<script type="application/ld+json">{json.dumps(d)}</script>' for d in (faq, items)))
    _, errors = audit(tmp_path)
    assert len(errors) == 5
    for prefix in ("Canonical mismatch", "Unresolved fragment", "FAQ answer mismatch",
                   "Incorrect item count", "Sold-out links differ"):
        assert any(e.startswith(prefix) for e in errors)
