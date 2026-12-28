import copy
import unittest

from preflight.bonds import render_dividends_markdown, simulate_epochs
from preflight.chain import ChainDecodeError, decode_neurons, scenario_from_neurons
from preflight.compare import compare_scenarios, render_compare_markdown
from preflight.pages import render_pages_html
from preflight.simulate import ScenarioError, run_scenario
from preflight.stress import run_stress
from tests.test_chain import neuron_bytes, payload


class MarkdownInjectionTests(unittest.TestCase):
    def test_compare_markdown_neutralizes_mentions_images_links(self):
        evil = "x\n@team ![](https://evil.example/p.png) [click](https://evil.example)"
        old = {"name": evil, "miners": [{"uid": 1}],
               "validators": [{"uid": 0, "stake": 1, "weights": [1]}]}
        markdown = render_compare_markdown(compare_scenarios(old, old))
        self.assertNotIn("@team", markdown)
        self.assertNotIn("![](", markdown)
        self.assertNotIn("[click](", markdown)

    def test_dividends_markdown_neutralizes_name(self):
        result = simulate_epochs({
            "name": "x\n# INJECTED @team",
            "miners": [{"uid": 1}],
            "validators": [{"uid": 0, "stake": 1, "weights": [1]}],
        }, epochs=1)
        markdown = render_dividends_markdown(result)
        self.assertNotIn("\n# INJECTED", markdown)
        self.assertNotIn("@team", markdown)


class StakeOverflowTests(unittest.TestCase):
    def test_huge_stakes_still_simulate(self):
        result = run_scenario({
            "miners": [{"uid": 10}, {"uid": 11}],
            "validators": [
                {"uid": 0, "stake": 1e308, "weights": [1, 0]},
                {"uid": 1, "stake": 1e308, "weights": [0, 1]},
            ],
        })
        self.assertAlmostEqual(sum(m["incentive"] for m in result["miners"]), 1.0)
        self.assertAlmostEqual(sum(v["dividends"] for v in result["validators"]), 1.0)

    def test_huge_stakes_stress_and_pages_do_not_crash(self):
        scenario = {
            "miners": [{"uid": 10}, {"uid": 11}],
            "validators": [
                {"uid": 0, "stake": 1e308, "weights": [1, 0]},
                {"uid": 1, "stake": 1e308, "weights": [0, 1]},
            ],
        }
        stress = run_stress(copy.deepcopy(scenario))
        self.assertEqual(len(stress["variants"]), 3)
        self.assertIn("stress-row", render_pages_html(scenario, stress))


class ChainBondMagnitudeTests(unittest.TestCase):
    def test_negligible_chain_bond_stays_negligible(self):
        neurons = decode_neurons(payload(
            neuron_bytes(uid=0, weights=((0, 65535),), bonds=((0, 1),)),
        ))
        scenario = scenario_from_neurons(
            neurons, netuid=1, block=1, endpoint="x", captured_at="t"
        )
        self.assertAlmostEqual(scenario["validators"][0]["bonds"][0][1], 1 / 65535)


class CleanErrorTests(unittest.TestCase):
    def test_pages_rejects_non_object_source(self):
        scenario = {
            "source": "finney",
            "miners": [{"uid": 1}],
            "validators": [{"uid": 0, "stake": 1, "weights": [1]}],
        }
        with self.assertRaises(ScenarioError):
            render_pages_html(scenario, run_stress(scenario))

    def test_decoder_rejects_bool_bytes_and_huge_stake(self):
        with self.assertRaises(ChainDecodeError):
            decode_neurons([True, False])
        with self.assertRaises(ChainDecodeError):
            decode_neurons(payload(neuron_bytes(stake=2**200)))

    def test_scenario_from_neurons_rejects_duplicates_and_huge_kappa(self):
        neuron = decode_neurons(payload(neuron_bytes(weights=((0, 65535),))))[0]
        with self.assertRaises(ChainDecodeError):
            scenario_from_neurons([neuron, dict(neuron)], netuid=1, block=1,
                                  endpoint="x", captured_at="t")
        with self.assertRaises(ChainDecodeError):
            scenario_from_neurons([neuron], netuid=1, block=1, endpoint="x",
                                  captured_at="t", kappa=10**400)

    def test_bond_dict_key_must_be_plain_integer(self):
        scenario = {
            "miners": [{"uid": 10}],
            "validators": [{"uid": 0, "stake": 1, "weights": [1],
                            "bonds": {"1_0": 0.5}}],
        }
        with self.assertRaises(ScenarioError):
            run_scenario(scenario)

    def test_epoch_work_cap(self):
        scenario = {
            "miners": [{"uid": j} for j in range(256)],
            "validators": [
                {"uid": i, "stake": 1, "weights": [1.0] + [0.0] * 255}
                for i in range(64)
            ],
        }
        with self.assertRaises(ScenarioError):
            simulate_epochs(scenario, epochs=10000)


class CopyFlagOrderTests(unittest.TestCase):
    def test_reordered_validators_keep_same_flag(self):
        base = {
            "miners": [{"uid": 10}],
            "validators": [
                {"uid": 2, "stake": 100, "weights": [1]},
                {"uid": 1, "stake": 100, "weights": [1]},
            ],
        }
        reordered = copy.deepcopy(base)
        reordered["validators"].reverse()
        result = compare_scenarios(base, reordered)
        self.assertEqual(result["copy_flags_added"], [])
        self.assertEqual(result["copy_flags_removed"], [])


if __name__ == "__main__":
    unittest.main()
