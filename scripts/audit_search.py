#!/usr/bin/env python3
"""Read-only checks of a built SDW site. Usage: python3 scripts/audit_search.py path/to/site"""
from collections import Counter
from html import unescape
from pathlib import Path
import json
import re
import sys
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

BASE = "https://stationerydropwatch.com/"


def words(s):
    return " ".join(unescape(re.sub(r"<[^>]*>", "", s)).split())


def normalized(s):
    return "".join(words(s).split())


def audit(site):
    errors, counts = [], Counter()
    docs, ids, graph = {}, {}, {}
    urls = [loc.text for loc in ET.parse(site / "sitemap.xml").findall(".//{*}loc")]
    if len(urls) != len(set(urls)):
        errors.append("Repeated sitemap entries")
    if BASE not in urls:
        errors.append("No home URL in sitemap")
    if f"Sitemap: {BASE}sitemap.xml" not in (site / "robots.txt").read_text():
        errors.append("robots.txt does not reference the sitemap")
    for url in urls:
        u = urlsplit(url)
        if (not url.startswith(BASE) or u.query or u.fragment or not url.endswith("/")
                or ".." in u.path.split("/")):
            errors.append(f"Unexpected sitemap location {url}")
            continue
        file = site / u.path.strip("/") / "index.html"
        if not file.is_file():
            errors.append(f"Missing file for {url}")
            continue
        doc = docs[url] = file.read_text(encoding="utf8")
        ids[url] = set(re.findall(r'\sid="([^"]+)"', doc))
        graph[url] = set()
    labels = {"title": {}, "description": {}}
    for url, doc in docs.items():
        if re.findall(r'<link rel="canonical" href="([^"]+)"', doc) != [url]:
            errors.append(f"Canonical mismatch {url}")
        if re.search('name="robots" [^>]*noindex|http-equiv="refresh"', doc, re.I):
            errors.append(f"Noindex or redirect in sitemap {url}")
        for key, pattern in (("title", r"<title>(.*?)</title>"),
                             ("description", r'<meta name="description" content="([^"]+)"')):
            values = re.findall(pattern, doc, re.S)
            if len(values) != 1 or not words(values[0]):
                errors.append(f"Missing or repeated {key} at {url}")
                continue
            value = words(values[0])
            if value in labels[key]:
                errors.append(f"Duplicate {key} at {url} and {labels[key][value]}")
            labels[key][value] = url

        def local_link(href):
            parsed = urlsplit(urljoin(url, href))
            if parsed.netloc != urlsplit(BASE).netloc:
                return
            target = BASE + parsed.path.lstrip("/")
            if target not in docs:
                # File links and Cloudflare Pages Functions are outside the index.
                if ".." in parsed.path.split("/"):
                    errors.append(f"Unexpected path {href} on {url}")
                    return
                rel = parsed.path.lstrip("/")
                if (site / rel).exists() or (site / "functions" / (rel + ".js")).is_file():
                    return
                errors.append(f"Unresolved internal link {href} on {url}")
            elif parsed.fragment and unquote(parsed.fragment) not in ids[target]:
                errors.append(f"Unresolved fragment {href} on {url}")

        body = re.sub(r'<(script|style|noscript)\b[^>]*>.*?</\1>', " ", doc, flags=re.S | re.I)
        text = normalized(body)
        anchors = re.findall(r'<a\b[^>]*?\shref="([^"]+)"[^>]*>(.*?)</a>', body, re.S)
        for href, _ in anchors:
            href = unescape(href)
            local_link(href)
            parsed = urlsplit(urljoin(url, href))
            if parsed.netloc == urlsplit(BASE).netloc:
                counts["internal_links"] += 1
                target = BASE + parsed.path.lstrip("/")
                if target in docs:
                    graph[url].add(target)
        for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', doc, re.S):
            data = json.loads(raw)
            kind = data.get("@type")
            if kind == "FAQPage":
                counts["FAQ_pages"] += 1
                for q in data["mainEntity"]:
                    a = normalized(q["acceptedAnswer"]["text"])
                    if normalized(q["name"]) not in text:
                        errors.append(f"FAQ question missing at {url} — {q['name']}")
                    if a not in text:
                        # Resolve a link written as "Terms (URL)" or "(URL)" in JSON-LD.
                        for href, label in anchors:
                            absolute = urljoin(url, unescape(href))
                            name = normalized(label)
                            if absolute in a and name:
                                candidate = a.replace(f"{name}({absolute})", name).replace(f"({absolute})", f"({name})")
                                if candidate in text:
                                    a = candidate
                                    break
                        if a not in text:
                            errors.append(f"FAQ answer mismatch at {url} — {q['name']}")
                        else:
                            counts["answers_matched_with_links"] += 1
                    counts["FAQ_answers"] += 1
            if kind != "ItemList":
                continue
            counts["item_lists"] += 1
            entries = data["itemListElement"]
            if data.get("numberOfItems", len(entries)) != len(entries):
                errors.append(f"Incorrect item count at {url}")
            for e in entries:
                dest = e.get("url") or e.get("item")
                if isinstance(dest, str):
                    local_link(dest)
            if url == BASE + "sold-out-everywhere/":
                lists = "".join(re.findall(r'<ul class="link-list soldout-list">(.*?)</ul>', body, re.S))
                actual = [urljoin(url, unescape(h)) for h in re.findall(r'<li><a href="([^"]+)"', lists)]
                expected = [e.get("url") for e in entries if e.get("url")]
                counts["sold_out_destinations"] = len(actual)
                if expected != actual:
                    errors.append("Sold-out links differ between ItemList and the page")
    seen = {BASE}
    depth = 0
    while new := set().union(*(graph.get(u, set()) for u in seen)) - seen:
        seen.update(new)
        depth += 1
    for page in sorted(set(docs) - seen):
        errors.append(f"No internal path from homepage to {page}")
    return dict(sitemap_pages=len(docs), maximum_click_depth=depth, **counts), errors


if __name__ == "__main__":
    summary, problems = audit(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("site"))
    print(json.dumps(dict(summary, errors=problems), indent=2))
    sys.exit(bool(problems))
