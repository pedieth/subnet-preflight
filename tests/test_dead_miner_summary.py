import random
import unittest

from preflight.checks import evaluate
from preflight.simulate import ScenarioError, run_scenario


def many_dead(count=50):
    return {
        "name": "many-dead",
        "validators": [
            {"uid": 0, "stake": 100, "weights": [1.0] + [0.0] * (count - 1)}
        ],
        "miners": [{"uid": uid} for uid in range(count)],
    }


class TestDeadMinerSummary(unittest.TestCase):
    def test_simulate_summarizes_dead_miners_into_one_warning(self):
        result = run_scenario(many_dead())
        dead = [w for w in result["warnings"] if w["code"] == "dead_miner"]
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]["count"], 49)
        self.assertEqual(dead[0]["total"], 50)
        self.assertEqual(dead[0]["uids"], list(range(1, 50)))
        self.assertIn("49 of 50", dead[0]["detail"])
        # The human detail stays one short line; full uids are structured.
        self.assertLess(len(dead[0]["detail"]), 200)

    def test_single_dead_miner_detail_still_names_uid(self):
        scenario = many_dead(3)
        scenario["validators"][0]["weights"] = [0.5, 0.5, 0.0]
        result = run_scenario(scenario)
        dead = [w for w in result["warnings"] if w["code"] == "dead_miner"]
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]["uids"], [2])
        self.assertIn("miner 2", dead[0]["detail"])

    def test_no_dead_warning_when_everyone_earns_or_nobody_does(self):
        scenario = many_dead(3)
        scenario["validators"][0]["weights"] = [0.4, 0.3, 0.3]
        codes = [w["code"] for w in run_scenario(scenario)["warnings"]]
        self.assertNotIn("dead_miner", codes)
        scenario["validators"][0]["weights"] = [0.0, 0.0, 0.0]
        codes = [w["code"] for w in run_scenario(scenario)["warnings"]]
        self.assertNotIn("dead_miner", codes)
        self.assertIn("no_incentive", codes)

    def test_gate_aggregates_legacy_dead_miner_warnings_into_one_check(self):
        warnings = [
            {"code": "dead_miner", "detail": f"miner {uid} earns zero incentive"}
            for uid in range(252)
        ]
        warnings.append({"code": "stake_whale", "detail": "one validator holds 80%"})
        report = evaluate(
            simulation={"warnings": warnings, "copy_flags": [], "hhi": 0.3}
        )
        dead = [c for c in report["checks"] if c["code"] == "dead_miner"]
        self.assertEqual(len(dead), 1)
        self.assertEqual(dead[0]["status"], "warn")
        self.assertIn("252", dead[0]["detail"])
        self.assertLess(len(dead[0]["detail"]), 200)
        # Other warnings survive, verdict unchanged.
        self.assertIn("stake_whale", [c["code"] for c in report["checks"]])
        self.assertEqual(report["verdict"], "warn")
        self.assertLessEqual(len(report["checks"]), 5)

    def test_gate_rejects_malformed_warnings_with_named_error(self):
        for warnings in (
            "dead_miner",
            [5],
            [{"code": "dead_miner"}],
            [{"detail": "x"}],
            [{"code": 5, "detail": "x"}],
            [{"code": "dead_miner", "detail": 5}],
        ):
            with self.assertRaises(ValueError):
                evaluate(
                    simulation={"warnings": warnings, "copy_flags": [], "hhi": 0.3}
                )

    def test_dead_warning_invariant_over_random_scenarios(self):
        rng = random.Random(20261216)
        for _ in range(100):
            miners = rng.randint(1, 30)
            validators = []
            for uid in range(rng.randint(1, 5)):
                validators.append(
                    {
                        "uid": uid,
                        "stake": rng.uniform(0, 1000),
                        "weights": [rng.random() if rng.random() < 0.3 else 0.0
                                    for _ in range(miners)],
                    }
                )
            if all(v["stake"] == 0 for v in validators):
                validators[0]["stake"] = 1
            result = run_scenario(
                {
                    "validators": validators,
                    "miners": [{"uid": uid} for uid in range(miners)],
                }
            )
            zero_uids = [m["uid"] for m in result["miners"] if m["incentive"] == 0.0]
            dead = [w for w in result["warnings"] if w["code"] == "dead_miner"]
            if zero_uids and len(zero_uids) < miners:
                self.assertEqual(len(dead), 1)
                self.assertEqual(dead[0]["uids"], zero_uids)
                self.assertEqual(dead[0]["count"], len(zero_uids))
            else:
                self.assertEqual(dead, [])


class TestChainComparison(unittest.TestCase):
    def test_chain_incentive_comparison_reports_dead_agreement(self):
        scenario = many_dead(4)
        scenario["validators"][0]["weights"] = [0.6, 0.4, 0.0, 0.0]
        for miner, chain in zip(scenario["miners"], [0.55, 0.45, 0.0, 0.0]):
            miner["chain_incentive"] = chain
        result = run_scenario(scenario)
        comparison = result["chain_comparison"]
        self.assertEqual(comparison["miners"], 4)
        self.assertEqual(comparison["simulated_earners"], 2)
        self.assertEqual(comparison["chain_earners"], 2)
        self.assertEqual(comparison["dead_agreement"], 4)
        self.assertEqual(comparison["dead_mismatch_uids"], [])
        self.assertAlmostEqual(comparison["max_incentive_delta"], 0.05)

    def test_chain_comparison_names_mismatches(self):
        scenario = many_dead(3)
        scenario["validators"][0]["weights"] = [1.0, 0.0, 0.0]
        for miner, chain in zip(scenario["miners"], [0.5, 0.5, 0.0]):
            miner["chain_incentive"] = chain
        comparison = run_scenario(scenario)["chain_comparison"]
        self.assertEqual(comparison["dead_mismatch_uids"], [1])
        self.assertEqual(comparison["dead_agreement"], 2)

    def test_no_chain_incentive_no_comparison(self):
        self.assertNotIn("chain_comparison", run_scenario(many_dead(3)))

    def test_partial_chain_incentive_is_normalized_and_raw_total_recorded(self):
        # Live subnet 101 records only part of its incentive share. The
        # comparison must normalize that partial distribution instead of
        # dropping the whole subnet, while keeping the raw total visible.
        scenario = many_dead(4)
        scenario["validators"][0]["weights"] = [0.6, 0.4, 0.0, 0.0]
        for miner, chain in zip(scenario["miners"], [0.30, 0.20, 0.0, 0.0]):
            miner["chain_incentive"] = chain
        comparison = run_scenario(scenario)["chain_comparison"]
        self.assertAlmostEqual(comparison["raw_chain_incentive_total"], 0.5)
        self.assertTrue(comparison["chain_incentive_normalized"])
        self.assertEqual(comparison["dead_agreement"], 4)
        self.assertAlmostEqual(comparison["max_incentive_delta"], 0.0)

    def test_chain_comparison_is_scale_invariant_below_one(self):
        for scale in (0.01, 0.25, 0.5, 0.99, 1.0):
            scenario = many_dead(3)
            scenario["validators"][0]["weights"] = [0.75, 0.25, 0.0]
            for miner, chain in zip(
                scenario["miners"], [0.75 * scale, 0.25 * scale, 0.0]
            ):
                miner["chain_incentive"] = chain
            comparison = run_scenario(scenario)["chain_comparison"]
            self.assertAlmostEqual(comparison["raw_chain_incentive_total"], scale)
            self.assertAlmostEqual(comparison["max_incentive_delta"], 0.0)
            self.assertEqual(
                comparison["chain_incentive_normalized"], scale != 1.0
            )

    def test_malformed_chain_incentive_is_named_error(self):
        for bad in ("0.5", -0.1, 1.5, float("nan"), True):
            scenario = many_dead(3)
            scenario["miners"][0]["chain_incentive"] = bad
            with self.assertRaises(ScenarioError):
                run_scenario(scenario)
        # Partial chain data cannot support an honest comparison.
        scenario = many_dead(3)
        scenario["miners"][0]["chain_incentive"] = 0.5
        with self.assertRaises(ScenarioError):
            run_scenario(scenario)


if __name__ == "__main__":
    unittest.main()


class TestColdReaderFixes(unittest.TestCase):
    def test_gate_rejects_inconsistent_dead_warning(self):
        bad_warnings = [
            [{"code": "dead_miner", "detail": "x", "count": 999, "total": 3, "uids": [2]}],
            [{"code": "dead_miner", "detail": "x", "count": 2, "total": -5, "uids": "no"}],
            [{"code": "dead_miner", "detail": "x", "count": 2, "total": 3, "uids": [1, 1]}],
            [
                {"code": "dead_miner", "detail": "x", "count": 2, "total": 3, "uids": [1, 2]},
                {"code": "dead_miner", "detail": "x", "count": 2, "total": 3, "uids": [1, 2]},
            ],
            [{"code": "dead_miner", "detail": "x", "count": 0}],
            [{"code": "dead_miner ", "detail": "x"}],
            [{"code": "dead_miner", "detail": "x\n| fake | pass |"}],
        ]
        for warnings in bad_warnings:
            with self.assertRaises(ValueError):
                evaluate(simulation={"warnings": warnings, "copy_flags": [], "hhi": 0.3})

    def test_gate_surfaces_chain_agreement(self):
        base = {"warnings": [], "copy_flags": [], "hhi": 0.3}
        agree = evaluate(simulation={**base, "chain_comparison": {
            "miners": 256, "dead_agreement": 256, "dead_mismatch_uids": []}})
        check = [c for c in agree["checks"] if c["code"] == "chain_agreement"]
        self.assertEqual(len(check), 1)
        self.assertEqual(check[0]["status"], "pass")
        self.assertIn("256", check[0]["detail"])
        disagree = evaluate(simulation={**base, "chain_comparison": {
            "miners": 3, "dead_agreement": 2, "dead_mismatch_uids": [1]}})
        check = [c for c in disagree["checks"] if c["code"] == "chain_agreement"]
        self.assertEqual(check[0]["status"], "warn")
        self.assertEqual(disagree["verdict"], "warn")

    def test_dead_miner_gate_severity_is_configurable(self):
        sim = {"warnings": [{"code": "dead_miner", "detail": "252 of 256",
                             "count": 252, "total": 256, "uids": list(range(252))}],
               "copy_flags": [], "hhi": 0.3}
        self.assertEqual(evaluate(simulation=sim)["verdict"], "warn")
        self.assertEqual(
            evaluate(simulation=sim, config={"dead_miner": "pass"})["verdict"], "pass")
        with self.assertRaises(ValueError):
            evaluate(simulation=sim, config={"dead_miner": "ignore"})

    def test_chain_incentive_must_sum_like_chain(self):
        scenario = many_dead(3)
        for miner in scenario["miners"]:
            miner["chain_incentive"] = 1.0
        with self.assertRaisesRegex(ScenarioError, "must not sum above one"):
            run_scenario(scenario)

    def test_malformed_normalization_metadata_is_rejected(self):
        base = {"warnings": [], "copy_flags": [], "hhi": 0.3}
        for comparison in (
            {"miners": 3, "dead_agreement": 3, "dead_mismatch_uids": [],
             "raw_chain_incentive_total": "half",
             "chain_incentive_normalized": True},
            {"miners": 3, "dead_agreement": 3, "dead_mismatch_uids": [],
             "raw_chain_incentive_total": 1.0,
             "chain_incentive_normalized": True},
            {"miners": 3, "dead_agreement": 3, "dead_mismatch_uids": [],
             "raw_chain_incentive_total": 0.5,
             "chain_incentive_normalized": "yes"},
            {"miners": 3, "dead_agreement": 3, "dead_mismatch_uids": [],
             "raw_chain_incentive_total": 0.5,
             "chain_incentive_normalized": False},
        ):
            with self.assertRaises(ValueError):
                evaluate(simulation={**base, "chain_comparison": comparison})
