import json
import os
import unittest

from preflight.pages import render_index_html, render_pages_html
from preflight.stress import run_stress

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return json.load(handle)


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class Polish(unittest.TestCase):
    def test_dashboard(self):
        scenario = load("examples/scenario-healthy.json")
        page = render_pages_html(scenario, run_stress(scenario))
        for text in [
            "Pre-launch testing for Bittensor subnets",
            "github.com/pedieth/subnet-preflight", "Use in CI",
            "rel='icon'", "name='description'", "og:image", "tabular-nums",
            "read-only, no wallet", "MIT", "Updated daily", "HHI", "Gini",
            "concentration", "inequality",
        ]:
            self.assertIn(text, page)
        self.assertRegex(page, r"Miner \d+ takes [\d.]+%")

    def test_index(self):
        scenario = load("examples/scenario-healthy.json")
        first = dict(scenario, source={"netuid": 1})
        second = dict(scenario, source={"netuid": 3})
        page = render_index_html([first, second])
        self.assertIn("Subnet", page)
        self.assertIn("WARN", page.upper())

    def test_repo_files(self):
        self.assertFalse(os.path.exists(os.path.join(ROOT, "PLAN.md")))
        self.assertFalse(os.path.exists(os.path.join(ROOT, "REGISTRATION.md")))
        ci = read(".github/workflows/ci.yml")
        self.assertNotIn("PLAN.md", ci)
        self.assertNotIn("REGISTRATION.md", ci)
        readme = read("README.md")
        for text in [
            "actions/workflows/ci.yml/badge.svg",
            "actions/workflows/pages.yml/badge.svg", "License-MIT",
            "Python-3.10", "zero dependencies", "dashboard.png",
            "pedieth.github.io/subnet-preflight",
        ]:
            self.assertIn(text, readme)
        self.assertNotIn("PLAN.md", readme)
        action = read("action.yml")
        for text in ("branding:", "icon:", "color:"):
            self.assertIn(text, action)
        self.assertTrue(os.path.exists(os.path.join(ROOT, "dashboard.png")))
        self.assertTrue(os.path.exists(os.path.join(ROOT, "social-preview.png")))


if __name__ == "__main__":
    unittest.main()
