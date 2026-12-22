import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from argparse import Namespace

from preflight.cli import cmd_pages
from preflight.explain import badge_endpoint, badge_markdown, badge_svg, explain
from preflight.pages import render_pages_html
from preflight.scan import risk_level, risk_score, summarize
from preflight.stress import run_stress


def scenario(netuid, copies=4, whale=100):
    validators = [
        {"uid": uid, "stake": 100, "weights": [0.6, 0.3, 0.1]}
        for uid in range(1, copies + 1)
    ]
    validators.append({"uid": 90, "stake": whale, "weights": [0.1, 0.3, 0.6]})
    return {
        "name": f"subnet {netuid}",
        "source": {"netuid": netuid, "block": 7},
        "miners": [{"uid": 10}, {"uid": 11}, {"uid": 12}],
        "validators": validators,
    }


class ExplainTests(unittest.TestCase):
    def test_factors_average_to_score_and_driver_is_largest(self):
        row = summarize(scenario(3))
        info = explain(row)
        values = [f["value"] for f in info["factors"]]
        self.assertAlmostEqual(sum(values) / 3, risk_score(row), places=6)
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(info["driver"], info["factors"][0]["code"])
        self.assertAlmostEqual(sum(f["share"] for f in info["factors"]), 1.0)
        self.assertEqual({f["code"] for f in info["factors"]}, {"stake", "hhi", "copy"})
        for factor in info["factors"]:
            self.assertTrue(factor["fix"])
            self.assertIn("sn3.json", factor["fix"])
        self.assertIn("--netuid 3", info["reproduce"])

    def test_whale_subnet_is_driven_by_stake(self):
        row = summarize(scenario(5, copies=1, whale=100000))
        self.assertEqual(explain(row)["driver"], "stake")

    def test_explain_does_not_change_score_or_band(self):
        row = summarize(scenario(4))
        before = dict(row)
        explain(row)
        badge_svg(row)
        self.assertEqual(row, before)
        self.assertEqual(row["risk"], risk_level(row["risk_score"]))

    def test_all_zero_row_has_no_driver(self):
        row = {"netuid": 1, "validators": 1, "copy_pairs": 0, "whale_share": 0.0,
               "hhi": 0.0, "top_miner_share": 0.0, "risk": "low", "risk_score": 0.0}
        self.assertIsNone(explain(row)["driver"])


class BadgeTests(unittest.TestCase):
    def test_shown_score_never_crosses_a_band_edge(self):
        from preflight.explain import score_text
        self.assertEqual(score_text(0.7496), "0.74")
        self.assertEqual(score_text(0.75), "0.75")
        self.assertEqual(score_text(0.4499), "0.44")
        row = {"netuid": 9, "risk": risk_level(0.7496), "risk_score": 0.7496}
        self.assertIn("medium 0.74", badge_svg(row))

    def test_svg_is_valid_xml_and_names_band(self):
        row = summarize(scenario(8))
        svg = badge_svg(row)
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn("subnet 8 risk", svg)
        self.assertIn(f"{row['risk_score']:.2f}", svg)

    def test_shields_endpoint_shape(self):
        data = badge_endpoint(summarize(scenario(8)))
        self.assertEqual(data["schemaVersion"], 1)
        self.assertEqual(set(data), {"schemaVersion", "label", "message", "color"})

    def test_markdown_links_badge_to_permalink(self):
        md = badge_markdown(12)
        self.assertIn("badge/netuid-12.svg", md)
        self.assertIn("netuid-12.html#risk", md)


class PageTests(unittest.TestCase):
    def test_page_without_row_has_no_risk_card(self):
        sc = scenario(2)
        page = render_pages_html(sc, run_stress(sc))
        self.assertNotIn("id='risk'", page)

    def test_page_with_row_has_card_badge_and_escapes(self):
        sc = scenario(2)
        page = render_pages_html(sc, run_stress(sc), summarize(sc))
        self.assertIn("id='risk'", page)
        self.assertIn("Main driver", page)
        self.assertIn("badge/netuid-2.svg", page)
        self.assertIn("Fix:", page)
        self.assertNotIn("<script>alert", page)

    def test_cli_writes_badges_for_ranked_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for netuid in (1, 2):
                path = os.path.join(tmp, f"s{netuid}.json")
                with open(path, "w") as handle:
                    json.dump(scenario(netuid), handle)
                paths.append(path)
            skipped = os.path.join(tmp, "scan.json")
            with open(skipped, "w") as handle:
                json.dump({"skipped": []}, handle)
            site = os.path.join(tmp, "site")
            cmd_pages(Namespace(scenario=paths, html=os.path.join(site, "index.html"),
                                skipped=skipped))
            for netuid in (1, 2):
                svg = os.path.join(site, "badge", f"netuid-{netuid}.svg")
                ET.parse(svg)
                with open(os.path.join(site, "badge", f"netuid-{netuid}.json")) as handle:
                    self.assertEqual(json.load(handle)["schemaVersion"], 1)
                with open(os.path.join(site, f"netuid-{netuid}.html")) as handle:
                    self.assertIn("id='risk'", handle.read())

    def test_small_card_dashboard_writes_no_badges(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for netuid in (1, 2):
                path = os.path.join(tmp, f"s{netuid}.json")
                with open(path, "w") as handle:
                    json.dump(scenario(netuid), handle)
                paths.append(path)
            site = os.path.join(tmp, "site")
            cmd_pages(Namespace(scenario=paths, html=os.path.join(site, "index.html"),
                                skipped=None))
            self.assertFalse(os.path.exists(os.path.join(site, "badge")))


if __name__ == "__main__":
    unittest.main()
