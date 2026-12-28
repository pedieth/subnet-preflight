"""CI gate: turn probe and simulation results into a verdict.

Exit codes are the contract: 0 pass, 1 warn, 2 fail. The gate fails
closed - no inputs at all is a failure, not a pass - because a preflight
that silently checks nothing is worse than no preflight.
"""

import math
import re

from .simulate import chain_total_is_partial

DEFAULTS = {
    "min_peers": 5,
    "max_latency_ms": 5000,
    "max_hhi": 0.6,
    "copy_flag": "warn",
    "dead_miner": "warn",
}


class ConfigError(ValueError):
    """Raised when a gate config file is malformed. Message names the field."""


def _is_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_config(config):
    if config is None:
        return dict(DEFAULTS)
    if not isinstance(config, dict):
        raise ConfigError("config must be a JSON object")
    unknown = sorted(set(config) - set(DEFAULTS))
    if unknown:
        raise ConfigError(f"unknown config key(s): {', '.join(unknown)}")
    cfg = {**DEFAULTS, **config}
    for key in ("min_peers", "max_latency_ms"):
        if not _is_number(cfg[key]) or cfg[key] < 0:
            raise ConfigError(f"{key} must be a non-negative number")
    if not _is_number(cfg["max_hhi"]) or not 0.0 <= cfg["max_hhi"] <= 1.0:
        raise ConfigError("max_hhi must be a number between 0 and 1")
    if cfg["copy_flag"] not in ("pass", "warn", "fail"):
        raise ConfigError("copy_flag must be one of pass, warn, fail")
    if cfg["dead_miner"] not in ("pass", "warn", "fail"):
        raise ConfigError("dead_miner must be one of pass, warn, fail")
    return cfg


def evaluate(probe=None, simulation=None, config=None, require_scenario=False):
    cfg = _validate_config(config)
    checks = []

    if probe is None and simulation is None:
        checks.append(
            {
                "code": "no_inputs",
                "status": "fail",
                "detail": "neither probe nor simulation supplied",
            }
        )
        return {"verdict": "fail", "checks": checks}

    if probe is not None:
        checks.append(
            {
                "code": "node_syncing",
                "status": "fail" if probe.get("syncing") else "pass",
                "detail": f"block {probe.get('block')}",
            }
        )
        peers = probe.get("peers") or 0
        checks.append(
            {
                "code": "peer_count",
                "status": "pass" if peers >= cfg["min_peers"] else "warn",
                "detail": f"{peers} peers, minimum {cfg['min_peers']}",
            }
        )
        latency = probe.get("latency_ms") or 0
        checks.append(
            {
                "code": "rpc_latency",
                "status": "pass" if latency <= cfg["max_latency_ms"] else "warn",
                "detail": f"{latency} ms slowest method, budget {cfg['max_latency_ms']} ms",
            }
        )

    if simulation is None:
        # A probe alone never simulated anything. Warn by default so a
        # bare `gate` cannot pass silently; fail when the caller asked
        # for a scenario explicitly.
        checks.append(
            {
                "code": "no_scenario",
                "status": "fail" if require_scenario else "warn",
                "detail": "no scenario supplied, simulation checks did not run",
            }
        )

    if simulation is not None:
        copy_flags = simulation.get("copy_flags", [])
        checks.append(
            {
                "code": "weight_copying",
                "status": cfg["copy_flag"] if copy_flags else "pass",
                "detail": f"{len(copy_flags)} near-identical validator pair(s)",
            }
        )
        hhi_value = simulation.get("hhi", 0)
        checks.append(
            {
                "code": "incentive_concentration",
                "status": "warn" if hhi_value > cfg["max_hhi"] else "pass",
                "detail": f"HHI {hhi_value:.3f}, budget {cfg['max_hhi']}",
            }
        )
        checks.extend(
            _warning_checks(simulation.get("warnings", []), cfg["dead_miner"])
        )
        comparison = simulation.get("chain_comparison")
        if comparison is not None:
            checks.append(_chain_agreement_check(comparison))

    statuses = {c["status"] for c in checks}
    verdict = "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"
    return {"verdict": verdict, "checks": checks}


def _warning_checks(warnings, dead_status="warn"):
    """Turn simulation warnings into gate checks; dead miners aggregate.

    Dead miners collapse into a single check however they arrive: the
    simulator already summarizes them, and legacy per-miner warnings
    aggregate here, so a live subnet with 252 zero-incentive miners
    prints one line instead of burying the verdict. Malformed warnings
    raise a named error instead of crashing or passing silently.
    """
    if not isinstance(warnings, list):
        raise ConfigError("simulation warnings must be a list")
    checks = []
    dead_check = None
    dead_total = 0
    seen_dead_uids = set()
    for index, warning in enumerate(warnings):
        if not isinstance(warning, dict):
            raise ConfigError(f"simulation warnings[{index}] must be an object")
        code = warning.get("code")
        detail = warning.get("detail")
        if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", code):
            raise ConfigError(f"simulation warnings[{index}] code must be a string")
        if not isinstance(detail, str) or any(
            char in detail for char in "\n\r|"
        ):
            raise ConfigError(f"simulation warnings[{index}] detail must be a string")
        if code != "dead_miner":
            checks.append(
                {
                    "code": code,
                    "status": "fail" if code == "no_incentive" else "warn",
                    "detail": detail,
                }
            )
            continue
        count = warning.get("count", 1)
        if (
            not isinstance(count, int)
            or isinstance(count, bool)
            or not 1 <= count <= 1_000_000
        ):
            raise ConfigError("dead_miner warning count must be a positive integer")
        uids = warning.get("uids")
        if uids is not None:
            if (
                not isinstance(uids, list)
                or len(uids) != count
                or any(
                    not isinstance(uid, int) or isinstance(uid, bool) for uid in uids
                )
                or len(set(uids)) != len(uids)
            ):
                raise ConfigError(
                    "dead_miner warning uids must list count unique integer uids"
                )
            overlap = seen_dead_uids & set(uids)
            if overlap:
                raise ConfigError(
                    f"dead_miner warnings repeat uid(s): {sorted(overlap)[:5]}"
                )
            seen_dead_uids.update(uids)
        total = warning.get("total")
        if total is not None and (
            not isinstance(total, int)
            or isinstance(total, bool)
            or total < count
        ):
            raise ConfigError("dead_miner warning total must be at least count")
        dead_total += count
        if dead_check is None:
            dead_check = {"code": "dead_miner", "status": dead_status, "detail": detail}
            checks.append(dead_check)
        else:
            # Several dead warnings: no single detail tells the whole
            # story, so the check reports the combined count.
            dead_check["detail"] = f"{dead_total} miners earn zero incentive"
    if dead_check is not None:
        dead_check["count"] = dead_total
    return checks


def _earners(comparison):
    """Earning uid count for the u16 tolerance, bounded by the miner count."""
    miners = comparison.get("miners")
    earners = comparison.get("chain_earners", miners)
    if not isinstance(earners, int) or isinstance(earners, bool) or earners < 0:
        earners = miners if isinstance(miners, int) and not isinstance(miners, bool) else 0
    if isinstance(miners, int) and not isinstance(miners, bool):
        earners = min(earners, miners)
    return earners


def _chain_agreement_check(comparison):
    """Surface simulator versus chain zero-set agreement in the gate.

    Without this the comparison lived only in raw JSON: no report a
    human reads showed it, and a regression could not move the verdict.
    """
    if not isinstance(comparison, dict):
        raise ConfigError("chain_comparison must be an object")
    miners = comparison.get("miners")
    agreement = comparison.get("dead_agreement")
    mismatches = comparison.get("dead_mismatch_uids")
    if (
        not isinstance(miners, int) or isinstance(miners, bool) or miners < 1
        or not isinstance(agreement, int) or isinstance(agreement, bool)
        or not 0 <= agreement <= miners
        or not isinstance(mismatches, list)
        or any(not isinstance(uid, int) or isinstance(uid, bool) for uid in mismatches)
        or len(mismatches) != miners - agreement
    ):
        raise ConfigError("chain_comparison fields are inconsistent")
    raw_total = comparison.get("raw_chain_incentive_total")
    normalized = comparison.get("chain_incentive_normalized", False)
    if raw_total is not None and (
        not _is_number(raw_total) or not 0 <= raw_total <= 1.01
    ):
        raise ConfigError("chain_comparison raw total is inconsistent")
    if not isinstance(normalized, bool) or (
        raw_total is not None
        and normalized != chain_total_is_partial(raw_total, _earners(comparison))
    ) or (normalized and raw_total is None):
        raise ConfigError("chain_comparison normalization is inconsistent")
    raw_pct = (
        "<0.01%" if normalized and raw_total * 100 < 0.01
        else f"{raw_total * 100:.2f}%" if normalized else ""
    )
    note = (
        f"; chain incentive recorded {raw_pct} in total "
        "and was normalized for comparison"
        if normalized
        else ""
    )
    if mismatches:
        shown = ", ".join(str(uid) for uid in mismatches[:10])
        return {
            "code": "chain_agreement",
            "status": "warn",
            "detail": (
                f"simulated zero set disagrees with chain on "
                f"{len(mismatches)} of {miners} miners (uids {shown}){note}"
            ),
        }
    return {
        "code": "chain_agreement",
        "status": "pass",
        "detail": (
            f"simulated zero set matches chain incentive on all "
            f"{miners} miners{note}"
        ),
    }


def exit_code_for(report):
    return {"pass": 0, "warn": 1, "fail": 2}[report["verdict"]]
