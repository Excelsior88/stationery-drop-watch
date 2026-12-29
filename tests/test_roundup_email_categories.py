"""Daily roundup email must keep every restock, including Tomoe River planners."""
import ast
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "alerts" / "send_roundup_email.py"


def load_roundup():
    spec = importlib.util.spec_from_file_location("send_roundup_email", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


roundup = load_roundup()


def restock(**extra):
    row = {
        "at": "2026-12-28T18:03:33+00:00",
        "store_id": "auraestelle",
        "store": "Aura Estelle (official)",
        "label": "Aura Estelle · 2027 Magnet Daily A5 · A5 / Brown",
        "url": "https://www.auraestelle.com/products/2027-a5-daily-magnet-planner?variant=48703315050728",
        "from": "sold_out",
        "to": "in_stock",
        "section": "tomoe",
    }
    row.update(extra)
    return row


def _build_site_sections():
    src = (ROOT / "scripts" / "build_site.py").read_text()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SECTIONS":
                    if not isinstance(node.value, ast.Dict):
                        raise AssertionError("build_site.SECTIONS is not a dict")
                    return {key.value for key in node.value.keys if isinstance(key, ast.Constant)}
    raise AssertionError("build_site.SECTIONS was not found")


def _ink_section():
    src = (ROOT / "scripts" / "ink_tracker.py").read_text()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SECTION":
                    return ast.literal_eval(node.value)
    raise AssertionError("ink_tracker.SECTION was not found")


def emitted_categories_from_code_and_config():
    """Categories the checkers can emit, derived from catalog config and tracker code."""
    stores = json.loads((ROOT / "stores.json").read_text())
    canonical = stores.get("canonical") or []
    other_brand = {c["id"] for c in canonical if c.get("brand")}
    canon_section = {c["id"]: c["section"] for c in canonical if c.get("section")}
    hobo_shops = {s["id"] for s in stores["stores"] if not s.get("brand") and not s.get("section")}
    cats = set()
    for store in stores["stores"]:
        for product in store.get("products") or []:
            section = product.get("section") or canon_section.get(product.get("canonical"))
            if not section:
                section = (
                    "dotgrid"
                    if (product.get("canonical") in other_brand or store["id"] not in hobo_shops)
                    else "hobonichi"
                )
            cats.add(section)
    cats.update(_build_site_sections())
    cats.add("hobonichi")
    cats.add(_ink_section())
    cats -= {"travelers", "midori"}
    return cats


class RoundupEmailCategoryTests(unittest.TestCase):
    def test_tomoe_restock_is_included_under_tomoe_river_planners(self):
        sterling = restock(
            store_id="sterlingink",
            store="Sterling Ink (official)",
            label="Sterling Ink · 2027 Common Planner · B6 Horizontal Compact Full Year · Mulberry / White",
            url="https://sterling-ink.com/products/b6-horizontal-compact-full-year-2027-common-planner?variant=45128771764247",
            at="2026-12-28T13:34:53+00:00",
        )
        aura = restock()
        rendered = roundup.render_roundup([sterling, aura])
        self.assertEqual(rendered["count"], 2)
        self.assertIn("Tomoe River planners", rendered["groups"])
        self.assertEqual(len(rendered["groups"]["Tomoe River planners"]), 2)
        self.assertIn(sterling["label"], rendered["text"])
        self.assertIn(aura["label"], rendered["text"])
        self.assertIn(sterling["label"], rendered["html"])
        self.assertIn(aura["label"], rendered["html"])
        self.assertNotIn("Other restocks", rendered["groups"])

    def test_unknown_category_still_appears_and_logs_a_warning(self):
        known = restock()
        mystery = restock(
            section="brand-new-tracker",
            label="Mystery Shop · Limited notebook",
            url="https://shop.example/mystery",
            store="Mystery Shop",
            store_id="mystery",
        )
        with self.assertLogs("send_roundup_email", level="WARNING") as captured:
            rendered = roundup.render_roundup([known, mystery])
        self.assertEqual(rendered["count"], 2)
        self.assertIn(mystery["label"], rendered["text"])
        self.assertIn(mystery["label"], rendered["html"])
        self.assertIn("Other restocks", rendered["groups"])
        self.assertEqual(rendered["groups"]["Other restocks"][0]["label"], mystery["label"])
        self.assertTrue(any("brand-new-tracker" in line for line in captured.output))
        self.assertTrue(any("unknown roundup category" in line for line in captured.output))

    def test_every_category_the_trackers_emit_is_mapped(self):
        emitted = emitted_categories_from_code_and_config()
        self.assertTrue(emitted, "expected the catalog and trackers to emit at least one category")
        missing = sorted(cat for cat in emitted if cat not in roundup.SECTION_LABELS)
        self.assertEqual(missing, [], f"roundup mapping is missing categories: {missing}")
        for cat in emitted:
            label = roundup.section_label(cat)
            self.assertNotEqual(label, roundup.GENERIC_SECTION_LABEL)
            self.assertEqual(label, roundup.SECTION_LABELS[cat])

    def test_unsectioned_hobonichi_and_dotgrid_rows_are_kept(self):
        stores = json.loads((ROOT / "stores.json").read_text())
        urls = roundup.catalog_index(stores)
        hobonichi_url = next(url for url, section in urls.items() if section == "hobonichi")
        dotgrid_url = next(url for url, section in urls.items() if section == "dotgrid")
        events = [
            restock(section=None, category=None, tracker=None, url=hobonichi_url,
                    label="Hobonichi Weeks fixture", store="Fixture Hobonichi shop", store_id="1101"),
            restock(section=None, category=None, tracker=None, url=dotgrid_url,
                    label="Dot grid fixture", store="Fixture dot grid shop", store_id="archerolive"),
        ]
        rendered = roundup.render_roundup(events, urls=urls)
        self.assertEqual(rendered["count"], 2)
        self.assertIn("Hobonichi", rendered["groups"])
        self.assertIn("Dot grid journals", rendered["groups"])
        self.assertIn("Hobonichi Weeks fixture", rendered["text"])
        self.assertIn("Dot grid fixture", rendered["text"])

    def test_render_cli_does_not_send(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
            json.dump([restock()], handle)
            events_path = handle.name
        try:
            self.assertEqual(roundup.main(["--events", events_path]), 0)
            self.assertEqual(roundup.main(["--events", events_path, "--send"]), 2)
        finally:
            Path(events_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
