import json
import os
import tempfile
import unittest
from unittest import mock

from preflight import cli
from preflight.chain import ChainDecodeError
from preflight.pages import render_index_html
from preflight.rpc import RpcError
from preflight.scan import ScanError, parse_netuids, rank, risk_key, scan
from preflight.simulate import ScenarioError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path):
    with open(os.path.join(ROOT, path)) as handle:
        return json.load(handle)


def neuron(uid, netuid, permit=False, stake=0, weights=(), incentive=0):
    return {
        "uid": uid, "netuid": netuid, "hotkey": f"hk{uid}", "active": True,
        "validator_permit": permit, "stake_rao": stake, "weights": list(weights),
        "bonds": [], "dividends": 0, "incentive": incentive, "emission": 0,
    }


def subnet(netuid):
    return [
        neuron(0, netuid, permit=True, stake=10**12, weights=[(1, 65535)]),
        neuron(1, netuid, incentive=65535),
        neuron(2, netuid),
    ]


class ParseNetuids(unittest.TestCase):
    def test_range_and_list(self):
        self.assertEqual(parse_netuids("1-3,8,3"), [1, 2, 3, 8])

    def test_rejects_bad_input(self):
        for bad in ["", "a", "5-1", "1,,2", "-1", "1-99999", None]:
            with self.assertRaises(ScanError):
                parse_netuids(bad)


class Scan(unittest.TestCase):
    def run_scan(self, fetch, netuids):
        sleeps = []
        result = scan("http://x", netuids, block=7, captured_at="t",
                      fetch=fetch, sleep=sleeps.append, pause=0.1)
        return result, sleeps

    def test_skips_missing_and_records_unscorable(self):
        def fetch(url, netuid):
            if netuid == 2:
                raise RpcError("netuid 2 does not exist on http://x")
            if netuid == 3:
                raise ChainDecodeError("netuid 3 returned no neurons")
            if netuid == 4:
                return [neuron(0, 4), neuron(1, 4)]
            return subnet(netuid)
        (scenarios, skipped), _ = self.run_scan(fetch, [1, 2, 3, 4])
        self.assertEqual([s["source"]["netuid"] for s in scenarios], [1])
        self.assertEqual([s["netuid"] for s in skipped], [3, 4])
        self.assertTrue(all(s["reason"] for s in skipped))

    def test_backs_off_on_rate_limit_then_succeeds(self):
        calls = {"n": 0}

        def fetch(url, netuid):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise RpcError("cannot reach http://x: HTTP Error 429: Too Many Requests")
            return subnet(netuid)
        (scenarios, skipped), sleeps = self.run_scan(fetch, [5])
        self.assertEqual(len(scenarios), 1)
        self.assertEqual(skipped, [])
        self.assertEqual(sleeps, [2, 4])

    def test_gives_up_after_retries_without_crashing(self):
        def fetch(url, netuid):
            raise RpcError("HTTP Error 429: Too Many Requests")
        (scenarios, skipped), sleeps = self.run_scan(fetch, [5, 6])
        self.assertEqual(scenarios, [])
        self.assertEqual([s["netuid"] for s in skipped], [5, 6])
        self.assertIn(0.1, sleeps)

    def test_partial_chain_incentive_subnet_is_scored_not_skipped(self):
        def fetch(url, netuid):
            return [
                neuron(0, netuid, permit=True, stake=10**12,
                       weights=[(1, 65535)], incentive=16384),
                neuron(1, netuid, incentive=16384),
                neuron(2, netuid),
            ]
        (scenarios, skipped), _ = self.run_scan(fetch, [101])
        self.assertEqual(skipped, [])
        self.assertEqual([s["source"]["netuid"] for s in scenarios], [101])
        self.assertAlmostEqual(
            scenarios[0]["source"]["chain_incentive_total"], 0.5, places=3
        )
        row = rank(scenarios)[0]
        self.assertTrue(row["chain_incentive_normalized"])
        self.assertAlmostEqual(row["raw_chain_incentive_total"], 0.5, places=3)

    def test_other_rpc_error_is_recorded_not_retried(self):
        calls = {"n": 0}

        def fetch(url, netuid):
            calls["n"] += 1
            raise RpcError("cannot reach http://x: timed out")
        (scenarios, skipped), _ = self.run_scan(fetch, [9])
        self.assertEqual(calls["n"], 1)
        self.assertEqual(skipped[0]["netuid"], 9)


def many(count):
    base = load("examples/scenario-healthy.json")
    return [dict(base, source={"netuid": n, "block": 100 + n}) for n in range(1, count + 1)]


class Ranking(unittest.TestCase):
    def test_rank_orders_riskiest_first(self):
        rows = rank(many(3) + [dict(load("examples/scenario-copycat.json"), source={"netuid": 9})])
        keys = [risk_key(r) for r in rows]
        self.assertEqual(keys, sorted(keys))
        for row in rows:
            self.assertIn(row["verdict"], ("pass", "warn", "fail"))
            self.assertTrue(0 <= row["whale_share"] <= 1)

    def test_rank_uses_combined_risk_not_stake_alone(self):
        low_stake_bad = {"netuid": 1, "verdict": "warn", "validators": 13,
                         "whale_share": 0.26, "hhi": 1.0, "copy_pairs": 78}
        high_stake_ok = {"netuid": 2, "verdict": "warn", "validators": 13,
                         "whale_share": 0.6, "hhi": 0.05, "copy_pairs": 0}
        rows = sorted([high_stake_ok, low_stake_bad], key=risk_key)
        self.assertEqual(rows[0]["netuid"], 1)

    def test_risk_bands(self):
        from preflight.scan import risk_level
        self.assertEqual(risk_level(0.9), "high")
        self.assertEqual(risk_level(0.75), "high")
        self.assertEqual(risk_level(0.5), "medium")
        self.assertEqual(risk_level(0.2), "low")
        for row in rank(many(3)):
            self.assertIn(row["risk"], ("high", "medium", "low"))
            self.assertTrue(0 <= row["risk_score"] <= 1)

    def test_index_switches_to_ranking_for_many_subnets(self):
        page = render_index_html(many(8))
        self.assertIn("ranked by risk", page)
        self.assertIn("netuid-8.html", page)
        self.assertIn("subnets scored", page)
        self.assertIn("theme-toggle", page)
        self.assertNotIn("class='card'", page)

    def test_ranking_summary_merges_duplicate_looking_stat_cards(self):
        page = render_index_html(many(8))
        self.assertEqual(page.count("class='summary'"), 1)
        self.assertNotIn("class='tile'", page)
        self.assertIn("subnets scored", page)
        self.assertRegex(page, r"<span class='fail'>\d+ high</span> · <span class='warn'>\d+ medium</span> · <span class='pass'>\d+ low risk</span>")
        self.assertIn(
            "<dt>Subnets with one validator over 50% stake</dt><dd>8</dd>",
            page,
        )
        self.assertIn(
            "<dt>Subnets with near-identical validators</dt><dd>0</dd>",
            page,
        )
        self.assertIn("Daily scan at block 108, riskiest first.", page)
        self.assertNotIn("stake concentration, then incentive concentration", page)
        self.assertIn(".summary{display:grid", page)
        self.assertIn("@media (max-width:600px){.summary{grid-template-columns:1fr}", page)

    def test_ranking_table_fits_phone_without_vertical_subnet_label(self):
        page = render_index_html(many(8))
        self.assertIn(".rank{table-layout:fixed;width:100%}", page)
        self.assertIn("white-space:nowrap;overflow-wrap:normal}", page)
        self.assertIn("<span class='short'>Validator</span>", page)
        self.assertIn("<span class='short'>Miner</span>", page)
        self.assertIn(".table-wrap{overflow-x:hidden}", page)
        self.assertIn("@media (max-width:600px){.rank{font-size:12.5px}", page)
        self.assertIn(".rank th:nth-child(2){width:27%}", page)

    def test_index_keeps_cards_for_few_subnets(self):
        page = render_index_html(many(2))
        self.assertIn("class='card'", page)

    def test_index_discloses_normalized_chain_incentive(self):
        scenarios = many(8)
        for scenario in scenarios:
            for miner in scenario["miners"]:
                miner["chain_incentive"] = 0.5 / len(scenario["miners"])
        page = render_index_html(scenarios)
        self.assertIn("zero-incentive set", page)
        self.assertIn("did not total 100%", page)
        self.assertIn("normalized before comparison", page)

    def test_skipped_listed_and_escaped(self):
        page = render_index_html(many(2), [{"netuid": 0, "reason": "<b>no weights</b>"}])
        self.assertIn("not scored", page)
        self.assertIn("&lt;b&gt;no weights", page)
        self.assertNotIn("<b>no weights", page)

    def test_bad_netuid_rejected(self):
        bad = many(7) + [dict(load("examples/scenario-healthy.json"), source={"netuid": "x"})]
        with self.assertRaises(ScenarioError):
            render_index_html(bad)


class SilentValidators(unittest.TestCase):
    def test_silent_whale_is_masked_out_of_consensus(self):
        from preflight.chain import scenario_from_neurons
        from preflight.simulate import run_scenario
        neurons = [
            neuron(0, 7, permit=True, stake=9 * 10**12),  # whale, no weights
            neuron(1, 7, permit=True, stake=10**12, weights=[(2, 65535)]),
            neuron(2, 7, incentive=65535),
        ]
        scenario = scenario_from_neurons(neurons, netuid=7, block=1,
                                         endpoint="x", captured_at="t")
        self.assertEqual([v["uid"] for v in scenario["validators"]], [1])
        self.assertEqual(scenario["source"]["silent_validators"], 1)
        result = run_scenario(scenario)
        top = max(result["miners"], key=lambda m: m["incentive"])
        self.assertEqual(top["uid"], 2)
        self.assertGreater(top["incentive"], 0.99)

    def test_all_silent_reports_no_weights(self):
        from preflight.chain import scenario_from_neurons
        with self.assertRaisesRegex(ChainDecodeError, "set no weights"):
            scenario_from_neurons([neuron(0, 7, permit=True, stake=10**12), neuron(1, 7)],
                                  netuid=7, block=1, endpoint="x", captured_at="t")


class ScanCli(unittest.TestCase):
    def test_cli_writes_scenarios_and_report_then_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "scan")

            def fetch(url, netuid):
                if netuid == 3:
                    raise RpcError("netuid 3 does not exist")
                return subnet(netuid)
            with mock.patch("preflight.cli.call", return_value=({"number": "0x10"}, 1)), \
                    mock.patch("preflight.scan.fetch_neurons", side_effect=fetch), \
                    mock.patch("preflight.scan.time.sleep"):
                code = cli.main(["scan", "--netuids", "1-3", "--out-dir", out, "--pause", "0"])
            self.assertEqual(code, 0)
            with open(os.path.join(out, "scan.json")) as handle:
                report = json.load(handle)
            self.assertEqual(report["scored"], 2)
            self.assertEqual(len(report["ranking"]), 2)
            files = [os.path.join(out, f"scenario-{n}.json") for n in (1, 2)]
            html_path = os.path.join(tmp, "site", "index.html")
            code = cli.main(["pages", *files, "--html", html_path,
                             "--skipped", os.path.join(out, "scan.json")])
            self.assertEqual(code, 0)
            with open(html_path) as handle:
                self.assertIn("ranked by risk", handle.read())
            self.assertTrue(os.path.exists(os.path.join(tmp, "site", "netuid-2.html")))

    def test_cli_rejects_bad_range(self):
        self.assertEqual(cli.main(["scan", "--netuids", "9-1", "--out-dir", os.path.join(tempfile.gettempdir(), "x")]), 2)


if __name__ == "__main__":
    unittest.main()
