#!/usr/bin/env python3
"""Build the daily restock roundup email body from checker change events.

The roundup groups restocks by tracker category and never drops a restock
because its category is missing from the section map. An unknown category is
filed under a generic section and logged as a warning.

This module only renders the email. It does not send, schedule, or throttle.
"""
from __future__ import annotations

import argparse
import ast
import html
import json
import logging
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from restock_rule import is_restock_event  # noqa: E402

log = logging.getLogger("send_roundup_email")

# Visible section labels match the site tracker names (nav / signup copy).
SECTION_LABELS = {
    "hobonichi": "Hobonichi",
    "dotgrid": "Dot grid journals",
    "everyday": "Everyday notebooks",
    "fieldnotes": "Field Notes",
    "tomoe": "Tomoe River planners",
    "inks": "Limited-edition inks",
}

# Kit tag slugs and other spellings the checkers or alert payloads may emit.
CATEGORY_ALIASES = {
    "dot-grid": "dotgrid",
    "dot_grid": "dotgrid",
    "everyday-notebooks": "everyday",
    "field-notes": "fieldnotes",
    "tomoe-river-planners": "tomoe",
    "limited-edition-inks": "inks",
    "inks": "inks",
}

GENERIC_SECTION_LABEL = "Other restocks"
TAKEDOWN_SECTIONS = ("travelers", "midori")

SECTION_ORDER = (
    "hobonichi",
    "dotgrid",
    "everyday",
    "fieldnotes",
    "tomoe",
    "inks",
)


def _load_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text())


def _build_site_sections():
    """Section ids declared in build_site.SECTIONS, without importing the site builder."""
    src = (ROOT / "scripts" / "build_site.py").read_text()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SECTIONS":
                    if not isinstance(node.value, ast.Dict):
                        raise RuntimeError("build_site.SECTIONS is not a dict")
                    keys = []
                    for key in node.value.keys:
                        if isinstance(key, ast.Constant):
                            keys.append(key.value)
                    return set(keys)
    raise RuntimeError("build_site.SECTIONS was not found")


def _ink_section():
    src = (ROOT / "scripts" / "ink_tracker.py").read_text()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SECTION":
                    return ast.literal_eval(node.value)
    raise RuntimeError("ink_tracker.SECTION was not found")


def catalog_index(stores=None):
    """URL -> inferred tracker category, using the same rules as the site."""
    stores = stores if stores is not None else _load_json(ROOT / "stores.json", {"stores": [], "canonical": []})
    canonical = stores.get("canonical") or []
    other_brand = {c["id"] for c in canonical if c.get("brand")}
    canon_section = {c["id"]: c["section"] for c in canonical if c.get("section")}
    hobo_shops = {s["id"] for s in stores.get("stores") or [] if not s.get("brand") and not s.get("section")}
    by_url = {}
    for store in stores.get("stores") or []:
        for product in store.get("products") or []:
            section = product.get("section") or canon_section.get(product.get("canonical"))
            if not section:
                section = (
                    "dotgrid"
                    if (product.get("canonical") in other_brand or store["id"] not in hobo_shops)
                    else "hobonichi"
                )
            by_url[product["url"]] = section
    return by_url


def emitted_categories(stores=None):
    """Every category the stock and ink checkers can put on a restock event."""
    stores = stores if stores is not None else _load_json(ROOT / "stores.json", {"stores": [], "canonical": []})
    cats = set(catalog_index(stores).values())
    cats.update(_build_site_sections())
    cats.add("hobonichi")
    cats.add(_ink_section())
    cats -= set(TAKEDOWN_SECTIONS)
    return cats


def normalize_category(raw):
    if raw is None:
        return None
    key = str(raw).strip()
    if not key:
        return None
    return CATEGORY_ALIASES.get(key, key)


def category_of(event, urls=None):
    """Tracker category for one change event."""
    for field in ("category", "section", "tracker"):
        value = normalize_category(event.get(field))
        if value:
            return value
    urls = urls if urls is not None else catalog_index()
    url = event.get("url")
    if url and url in urls:
        return urls[url]
    return None


def section_label(category):
    """Section heading for a category. Unknown categories stay visible."""
    key = normalize_category(category)
    if key in SECTION_LABELS:
        return SECTION_LABELS[key]
    shown = key if key else "(missing)"
    log.warning(
        "unknown roundup category %r; filing under %s so the restock is not dropped",
        shown,
        GENERIC_SECTION_LABEL,
    )
    return GENERIC_SECTION_LABEL


def restock_events(changes):
    out = []
    for change in changes or []:
        if not is_restock_event(change):
            continue
        section = normalize_category(change.get("section") or change.get("category") or change.get("tracker"))
        if section in TAKEDOWN_SECTIONS:
            continue
        out.append(change)
    return out


def group_restocks(events, urls=None):
    """Group restocks by section label. Every input restock appears in exactly one group."""
    urls = urls if urls is not None else catalog_index()
    groups = OrderedDict()
    for key in SECTION_ORDER:
        groups[SECTION_LABELS[key]] = []
    extras = OrderedDict()
    kept = []
    for event in restock_events(events):
        category = category_of(event, urls)
        label = section_label(category)
        kept.append(event)
        if label in groups:
            groups[label].append(event)
        else:
            extras.setdefault(label, []).append(event)
    grouped = OrderedDict((label, items) for label, items in groups.items() if items)
    grouped.update(extras)
    return grouped, kept


def _item_line(event):
    label = event.get("label") or event.get("title") or event.get("url") or "Restock"
    store = event.get("store") or event.get("store_id") or ""
    status = event.get("to") or ""
    bits = [label]
    if store:
        bits.append(f"at {store}")
    if status:
        bits.append(f"({status.replace('_', ' ')})")
    return " ".join(bits)


def render_roundup(events, urls=None):
    """Return subject, text, html, grouped items, and warnings. Never sends."""
    grouped, kept = group_restocks(events, urls)
    dropped = len(restock_events(events)) - len(kept)
    if dropped:
        raise RuntimeError(f"roundup dropped {dropped} restock(s); refusing to continue")

    lines = ["Daily restock roundup", ""]
    html_parts = ["<h1>Daily restock roundup</h1>"]
    if not kept:
        lines.append("No restocks in this roundup.")
        html_parts.append("<p>No restocks in this roundup.</p>")
    for label, items in grouped.items():
        lines.append(label)
        html_parts.append(f"<h2>{html.escape(label)}</h2><ul>")
        for event in items:
            line = _item_line(event)
            lines.append(f"- {line}")
            href = event.get("url") or ""
            if href:
                html_parts.append(
                    f'<li><a href="{html.escape(href, quote=True)}">{html.escape(line)}</a></li>'
                )
            else:
                html_parts.append(f"<li>{html.escape(line)}</li>")
        html_parts.append("</ul>")
        lines.append("")

    count = len(kept)
    noun = "restock" if count == 1 else "restocks"
    subject = f"Daily restock roundup: {count} {noun}"
    return {
        "subject": subject,
        "text": "\n".join(lines).rstrip() + "\n",
        "html": "\n".join(html_parts) + "\n",
        "groups": grouped,
        "items": kept,
        "count": count,
    }


def load_default_events():
    stock = _load_json(ROOT / "data" / "changes.json", [])
    if isinstance(stock, dict):
        stock = stock.get("changes") or stock.get("events") or []
    inks = _load_json(ROOT / "data" / "inks" / "changes.json", [])
    if isinstance(inks, dict):
        inks = inks.get("changes") or inks.get("events") or []
    tagged = []
    for change in inks:
        row = dict(change)
        row.setdefault("section", "inks")
        row.setdefault("tracker", "inks")
        tagged.append(row)
    return list(stock) + tagged


def main(argv=None):
    parser = argparse.ArgumentParser(description="Render the daily restock roundup. Does not send email.")
    parser.add_argument("--events", help="JSON file of change events (list). Defaults to data/changes.json plus ink changes.")
    parser.add_argument("--send", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.send:
        log.error("refusing to send: this command only renders the roundup")
        return 2

    if args.events:
        events = _load_json(args.events, [])
        if isinstance(events, dict):
            events = events.get("changes") or events.get("events") or []
    else:
        events = load_default_events()

    rendered = render_roundup(events)
    sys.stdout.write(rendered["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
