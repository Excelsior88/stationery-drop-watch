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
    assert "5 listings" in text and text.count("(1)") == 5
    assert "Shop data unavailable (1)" in text and "Listing no longer available (1)" in text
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
