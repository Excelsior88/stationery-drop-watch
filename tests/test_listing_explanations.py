"""Public check explanations and consistent navigation for the six main trackers."""
from scripts import build_site as site


def test_only_unchecked_rows_contribute_once_and_never_print_diagnostics():
    cases = [
        dict(gone_confirmed=True, error="HTTP 404 on .js, private"),
        dict(robots_paused=True, error="HTTP 404 on .js"),
        dict(error="named variants do not share one availability"),
        dict(error="HTTP 404 on .js"), dict(error="private"),
    ]
    text = site.unchecked_detail([dict(row, status="unknown") for row in cases] +
                                 [dict(status="sold_out", error="private")])
    assert "4 listings" in text and text.count("(1)") == 4
    assert "Shop data unavailable (1)" in text and "Listing no longer available" not in text
    assert "private" not in text and "404" not in text
    assert not site.unchecked_detail([dict(status="preorder")])


def test_tracker_first_action_precedes_sign_up_and_status_tiles():
    pages = [site.build_hobo_tracker(), site.build_inks()[1]]
    pages.extend(site.build_group(g, None)[1] for g in site.GROUPS
                 if g["slug"] in {site.SECTIONS[k]["slug"] for k in site.LIVE})
    assert len(pages) == 6
    for page in pages:
        assert page.count(site.LISTINGS_JUMP) == 1
        assert page.index(site.LISTINGS_JUMP) < page.index("kit-signup-form") < page.index("hero-check")
        if 'class="card print-drop-compact"' in page:
            assert '<details class="tracker-extra">' in page


def test_unavailable_and_unchecked_are_distinct_even_in_the_homepage_warning():
    gone = dict(status="unknown", gone_confirmed=True)
    rows = [gone, dict(status="unknown")] + [dict(status="sold_out")] * 9
    strip = site.trust_strip(rows)
    assert "9 of 11" in strip and "1 listing unavailable" in strip
    assert "1 couldn't be checked" in strip
    assert not site.scan_warning(rows)
    assert not site.unchecked_detail([gone])
    assert "1 listing" in site.unchecked_detail(rows)
    assert "2 of 11" in site.scan_warning([dict(status="unknown")] + rows[1:])


def test_link_only_designs_have_real_shop_links_and_no_empty_item_list():
    import json
    import re

    designs = [d for d in site.DESIGNS if site.design_is_link_only(d)]
    assert designs
    for design in designs:
        _, page = site.build_design(design)
        for row in site.link_listings(design["match"]):
            assert 'href="' + site.E(row["url"]) + '"' in page
        schemas = [json.loads(s) for s in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]
        assert any(block["@type"] == "BreadcrumbList" for block in schemas)
        assert all(block.get("itemListElement") for block in schemas if block["@type"] == "ItemList")
