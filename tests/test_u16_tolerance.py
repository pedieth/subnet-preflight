"""Chain incentive stored as u16 fractions must not be flagged as partial.

Before this fix a full distribution that read 0.99998 because of u16
rounding was flagged as "did not total 100%", and the live dashboard and
backtest printed contradictory notes such as "recorded 100.00%".
"""

import os
import subprocess
import sys
import unittest

from preflight.checks import evaluate
from preflight.simulate import chain_total_is_partial, run_scenario

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scenario_with_chain(chain_values, weights):
    return {
        "name": "u16",
        "kappa": 0.5,
        "validators": [{"uid": 0, "stake": 100.0, "weights": weights}],
        "miners": [
            {"uid": 10 + i, "chain_incentive": value}
            for i, value in enumerate(chain_values)
        ],
    }


class U16ToleranceTest(unittest.TestCase):
    def test_helper_bounds(self):
        self.assertFalse(chain_total_is_partial(0.0, 0))
        self.assertFalse(chain_total_is_partial(1.0, 4))
        self.assertFalse(chain_total_is_partial(1 - 1 / 65535, 1))
        self.assertFalse(chain_total_is_partial(1 - 4 / 65535, 4))
        self.assertTrue(chain_total_is_partial(1 - 5 / 65535, 4))
        self.assertTrue(chain_total_is_partial(0.5, 256))
        self.assertTrue(chain_total_is_partial(0.99, 2))

    def test_u16_rounded_full_distribution_is_not_flagged(self):
        # Two earners whose u16 values sum to 65534 of 65535, as seen
        # live on subnet 1 at block 9822631.
        chain = [32767 / 65535, 32767 / 65535, 0.0]
        comparison = run_scenario(
            scenario_with_chain(chain, [0.5, 0.5, 0.0])
        )["chain_comparison"]
        self.assertLess(comparison["raw_chain_incentive_total"], 1.0)
        self.assertFalse(comparison["chain_incentive_normalized"])
        self.assertAlmostEqual(comparison["max_incentive_delta"], 0.0, places=4)
        sim = run_scenario(scenario_with_chain(chain, [0.5, 0.5, 0.0]))
        check = [c for c in evaluate(simulation=sim)["checks"]
                 if c["code"] == "chain_agreement"][0]
        self.assertNotIn("normalized", check["detail"])

    def test_real_partial_distribution_still_flagged(self):
        comparison = run_scenario(
            scenario_with_chain([0.30, 0.20, 0.0], [0.6, 0.4, 0.0])
        )["chain_comparison"]
        self.assertTrue(comparison["chain_incentive_normalized"])

    def test_gate_accepts_rounded_metadata_and_rejects_inconsistent(self):
        base = {"warnings": [], "copy_flags": [], "hhi": 0.3}
        ok = {"miners": 3, "chain_earners": 2, "dead_agreement": 3,
              "dead_mismatch_uids": [],
              "raw_chain_incentive_total": 65534 / 65535,
              "chain_incentive_normalized": False}
        evaluate(simulation={**base, "chain_comparison": ok})
        with self.assertRaises(ValueError):
            evaluate(simulation={**base, "chain_comparison": {
                **ok, "chain_incentive_normalized": True}})


class BrokenPipeTest(unittest.TestCase):
    def test_piping_into_closed_reader_prints_no_traceback(self):
        script = (
            "import subprocess,sys;"
            "p=subprocess.Popen([sys.executable,'-m','preflight','simulate',"
            "'examples/scenario-healthy.json'],stdout=subprocess.PIPE,"
            "stderr=subprocess.PIPE,cwd=sys.argv[1]);"
            "p.stdout.close();err=p.stderr.read().decode();p.wait();"
            "sys.stdout.write(err)"
        )
        out = subprocess.run(
            [sys.executable, "-c", script, ROOT],
            capture_output=True, text=True, timeout=60, check=False,
        ).stdout
        self.assertNotIn("Traceback", out)
        self.assertNotIn("Exception ignored", out)


if __name__ == "__main__":
    unittest.main()
