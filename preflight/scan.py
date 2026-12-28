"""Scan every live subnet once, politely, and rank them by risk.

Public Subtensor endpoints rate limit bursts (HTTP 429), so the scan
fetches one subnet at a time with a short pause and backs off on a
rate limit instead of failing the run. A netuid that does not exist is
skipped quietly; a subnet that cannot be simulated (no validator with
stake, no weights set) is recorded with its reason, never dropped
silently, so the dashboard says what it could not score and why.
"""

import time

from .chain import ChainDecodeError, fetch_neurons, scenario_from_neurons
from .checks import evaluate
from .rpc import RpcError
from .simulate import ScenarioError, run_scenario

MAX_NETUID = 1024
RATE_LIMIT_RETRIES = 4


class ScanError(ValueError):
    """Raised for an unusable netuid range."""


def parse_netuids(text):
    """Parse '1-128' or '1,3,8' or '1-5,64' into a sorted unique list."""
    if not isinstance(text, str) or not text.strip():
        raise ScanError("netuids must be a range like 1-128 or a list like 1,3,8")
    found = set()
    for raw_part in text.split(","):
        part = raw_part.strip()
        if not part:
            raise ScanError(f"empty item in netuids {text!r}")
        if "-" in part:
            low, _, high = part.partition("-")
            try:
                low, high = int(low), int(high)
            except ValueError:
                raise ScanError(f"bad netuid range {part!r}") from None
            if low > high:
                raise ScanError(f"netuid range {part!r} runs backwards")
            values = range(low, high + 1)
        else:
            try:
                values = [int(part)]
            except ValueError:
                raise ScanError(f"bad netuid {part!r}") from None
        for value in values:
            if not 0 <= value <= MAX_NETUID:
                raise ScanError(f"netuid {value} is outside 0..{MAX_NETUID}")
            found.add(value)
    return sorted(found)


def _is_rate_limit(exc):
    text = str(exc)
    return "429" in text or "Too Many Requests" in text


def _is_missing(exc):
    return "does not exist" in str(exc)


def scan(url, netuids, block, captured_at, fetch=None,
         sleep=None, pause=0.5, kappa=0.5):
    """Fetch and build one scenario per live netuid.

    Returns (scenarios, skipped) where skipped is a list of
    {"netuid", "reason"} for subnets that exist but could not be scored
    or could not be fetched after retries. Missing netuids are omitted.
    """
    fetch = fetch or fetch_neurons
    sleep = sleep or time.sleep
    scenarios, skipped = [], []
    for index, netuid in enumerate(netuids):
        if index and pause:
            sleep(pause)
        neurons = None
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                neurons = fetch(url, netuid)
                break
            except RpcError as exc:
                if _is_missing(exc):
                    break
                if _is_rate_limit(exc) and attempt < RATE_LIMIT_RETRIES:
                    sleep(2 ** (attempt + 1))
                    continue
                skipped.append({"netuid": netuid, "reason": str(exc)})
                break
            except ChainDecodeError as exc:
                skipped.append({"netuid": netuid, "reason": str(exc)})
                break
        if neurons is None:
            continue
        try:
            scenario = scenario_from_neurons(
                neurons, netuid=netuid, block=block, endpoint=url,
                captured_at=captured_at, kappa=kappa,
            )
            run_scenario(scenario)
        except (ChainDecodeError, ScenarioError) as exc:
            skipped.append({"netuid": netuid, "reason": str(exc)})
            continue
        scenarios.append(scenario)
    return scenarios, skipped


_VERDICT_RANK = {"fail": 2, "warn": 1, "pass": 0}


def summarize(scenario):
    """One ranking row for a scenario: the numbers the index table shows."""
    result = run_scenario(scenario)
    verdict = evaluate(simulation=result)["verdict"]
    source = scenario.get("source") if isinstance(scenario.get("source"), dict) else {}
    stakes = [v["stake"] for v in scenario["validators"]]
    total_stake = sum(stakes)
    whale = max(stakes) / total_stake if total_stake > 0 else 0.0
    miners = result["miners"]
    top = max((m["incentive"] for m in miners), default=0.0)
    zero = sum(1 for m in miners if m["incentive"] <= 0)
    comparison = result.get("chain_comparison") or {}
    row = {
        "netuid": source.get("netuid"),
        "verdict": verdict,
        "validators": len(result["validators"]),
        "miners": len(miners),
        "top_miner_share": top,
        "whale_share": whale,
        "hhi": result["hhi"],
        "copy_pairs": len(result["copy_flags"]),
        "zero_share": zero / len(miners) if miners else 0.0,
        "chain_match": comparison.get("dead_agreement"),
        "chain_miners": comparison.get("miners"),
        "raw_chain_incentive_total": comparison.get(
            "raw_chain_incentive_total"
        ),
        "chain_incentive_normalized": comparison.get(
            "chain_incentive_normalized", False
        ),
    }
    row["risk_score"] = round(risk_score(row), 4)
    row["risk"] = risk_level(row["risk_score"])
    return row


def risk_score(row):
    """0 to 1, higher is riskier: mean of validator stake share, incentive
    concentration (HHI) and the share of validator pairs that look copied."""
    n = row.get("validators") or 0
    pairs = n * (n - 1) / 2
    copy_frac = min(1.0, row["copy_pairs"] / pairs) if pairs else 0.0
    return (row["whale_share"] + row["hhi"] + copy_frac) / 3


# Live-dashboard risk bands. The CI gate verdict is a pre-launch check and
# warns on almost every live subnet (winner-take-all incentive and
# converging validators are normal there), so the dashboard ranks and
# labels live subnets by the combined score instead.
HIGH_RISK = 0.75
MEDIUM_RISK = 0.45


def risk_level(score):
    if score >= HIGH_RISK:
        return "high"
    if score >= MEDIUM_RISK:
        return "medium"
    return "low"


def risk_key(row):
    """Sort key, riskiest first: the combined risk score, then gate verdict,
    whale share and concentration as tie breaks."""
    return (
        -round(risk_score(row), 6),
        -_VERDICT_RANK.get(row["verdict"], 0),
        -row["whale_share"],
        -row["hhi"],
        -row["copy_pairs"],
        row["netuid"] if isinstance(row["netuid"], int) else 0,
    )


def rank(scenarios):
    rows = [summarize(s) for s in scenarios]
    return sorted(rows, key=risk_key)
