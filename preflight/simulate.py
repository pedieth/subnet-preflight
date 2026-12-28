"""Deterministic Yuma-style incentive simulation for subnet testing.

This is a test harness, not a claim of byte-for-byte chain equivalence.
It models the parts a subnet developer can actually break before launch:
stake-weighted consensus (weighted median per miner), kappa clipping of
weights above consensus, and incentive normalization. Faults that show up
in production - copycat validators, dead miners, whale concentration -
become named warnings a CI gate can act on.
"""

import math
import re


class ScenarioError(ValueError):
    """Raised when a scenario file is malformed. Message names the field."""


def weighted_median(values, weights):
    if not values or len(values) != len(weights):
        raise ScenarioError("weighted_median needs equal non-empty values and weights")
    if any(w < 0 for w in weights):
        raise ScenarioError("weights must be non-negative")
    total = sum(weights)
    if total <= 0:
        raise ScenarioError("total weight must be positive")
    pairs = sorted(zip(values, weights))
    cumulative = 0.0
    for value, weight in pairs:
        cumulative += weight
        if cumulative >= total / 2:
            return value
    return pairs[-1][0]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def hhi(shares):
    """Herfindahl-Hirschman index: 1.0 means one miner takes everything."""
    return sum(s * s for s in shares)


def gini(values):
    if not values or sum(values) == 0:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    cumulative = sum((i + 1) * v for i, v in enumerate(ordered))
    return (2 * cumulative) / (n * sum(ordered)) - (n + 1) / n


def _is_number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _is_uid(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _validate(scenario):
    if not isinstance(scenario, dict):
        raise ScenarioError("scenario must be a JSON object")
    kappa = scenario.get("kappa", 0.5)
    if not _is_number(kappa) or not 0.0 <= kappa <= 1.0:
        raise ScenarioError("kappa must be a number between 0 and 1")
    bond_alpha = scenario.get("bond_alpha", 0.1)
    if not _is_number(bond_alpha) or not 0.0 <= bond_alpha <= 1.0:
        raise ScenarioError("bond_alpha must be a number between 0 and 1")
    bonds_penalty = scenario.get("bonds_penalty", 0.0)
    if not _is_number(bonds_penalty) or not 0.0 <= bonds_penalty <= 1.0:
        raise ScenarioError("bonds_penalty must be a number between 0 and 1")
    miners = scenario.get("miners")
    validators = scenario.get("validators")
    if not miners or not isinstance(miners, list):
        raise ScenarioError("miners must be a non-empty list")
    if not validators or not isinstance(validators, list):
        raise ScenarioError("validators must be a non-empty list")
    for index, miner in enumerate(miners):
        if not isinstance(miner, dict):
            raise ScenarioError(f"miners[{index}] must be an object with a uid")
        if not _is_uid(miner.get("uid")):
            raise ScenarioError(f"miners[{index}] uid must be an integer")
        if "chain_incentive" in miner:
            chain = miner["chain_incentive"]
            if not _is_number(chain) or not 0.0 <= chain <= 1.0:
                raise ScenarioError(
                    f"miner {miner['uid']} chain_incentive must be between 0 and 1"
                )
    chain_flags = ["chain_incentive" in miner for miner in miners]
    if any(chain_flags) and not all(chain_flags):
        raise ScenarioError(
            "chain_incentive must be present on every miner or on none"
        )
    if all(chain_flags):
        chain_total = sum(float(miner["chain_incentive"]) for miner in miners)
        # Chain incentive normally sums to one, or to zero when nobody
        # earned. A live subnet can also record a partial distribution
        # below one; that is real chain state, not malformed input, so
        # the comparison normalizes it and records the raw total. A
        # total above one is still mis-scaled input. Tolerance covers
        # u16 quantization across a full subnet.
        if chain_total > 1.01:
            raise ScenarioError(
                "chain_incentive values must not sum above one"
            )
    if len({m["uid"] for m in miners}) != len(miners):
        raise ScenarioError("miner uids must be unique")
    for index, v in enumerate(validators):
        if not isinstance(v, dict):
            raise ScenarioError(f"validators[{index}] must be an object with a uid")
        if not _is_uid(v.get("uid")):
            raise ScenarioError(f"validators[{index}] uid must be an integer")
        stake = v.get("stake")
        if not _is_number(stake) or stake < 0:
            raise ScenarioError(f"validator {v.get('uid')} stake must be non-negative")
        weights = v.get("weights")
        if not isinstance(weights, list) or len(weights) != len(miners):
            raise ScenarioError(
                f"validator {v.get('uid')} weights must list one value per miner"
            )
        for w in weights:
            if not _is_number(w) or not 0.0 <= w <= 1.0:
                raise ScenarioError(
                    f"validator {v.get('uid')} weights must be between 0 and 1"
                )
    if len({v["uid"] for v in validators}) != len(validators):
        raise ScenarioError("validator uids must be unique")
    if sum(v["stake"] for v in validators) <= 0:
        raise ScenarioError("at least one validator must hold stake")
    initial_bonds = _initial_bonds(validators, miners)
    return kappa, float(bond_alpha), float(bonds_penalty), initial_bonds


def _initial_bonds(validators, miners):
    """Initial EMA bonds as a dense matrix, from sparse or aligned input.

    Accepted shapes per validator: a list aligned with miners, a list of
    [miner_uid, bond] pairs, or an object mapping miner uid to bond.
    Bond values are shares in [0, 1]; per miner, bonds across validators
    may not sum above one, matching the chain invariant.
    """
    miner_index = {m["uid"]: j for j, m in enumerate(miners)}
    matrix = []
    for v in validators:
        row = [0.0] * len(miners)
        raw = v.get("bonds")
        if raw is not None:
            pairs = []
            if isinstance(raw, dict):
                for key, value in raw.items():
                    if not isinstance(key, str) or not re.fullmatch(
                        r"-?(0|[1-9][0-9]*)", key
                    ):
                        raise ScenarioError(
                            f"validator {v['uid']} bond uid {key!r} is not an integer"
                        )
                    pairs.append((int(key), value))
            elif isinstance(raw, list) and raw and all(_is_number(x) for x in raw):
                if len(raw) != len(miners):
                    raise ScenarioError(
                        f"validator {v['uid']} bonds must list one value per miner"
                    )
                pairs = [(m["uid"], value) for m, value in zip(miners, raw)]
            elif isinstance(raw, list):
                for entry in raw:
                    if (
                        not isinstance(entry, (list, tuple))
                        or len(entry) != 2
                        or not _is_uid(entry[0])
                    ):
                        raise ScenarioError(
                            f"validator {v['uid']} bonds must be [miner_uid, bond] pairs"
                        )
                    pairs.append((entry[0], entry[1]))
            else:
                raise ScenarioError(f"validator {v['uid']} bonds must be a list or object")
            seen = set()
            for uid, value in pairs:
                if uid not in miner_index:
                    raise ScenarioError(f"validator {v['uid']} bond uid {uid} is not a miner")
                if uid in seen:
                    raise ScenarioError(f"validator {v['uid']} bond uid {uid} is duplicated")
                seen.add(uid)
                if not _is_number(value) or not 0.0 <= value <= 1.0:
                    raise ScenarioError(
                        f"validator {v['uid']} bonds must be between 0 and 1"
                    )
                row[miner_index[uid]] = float(value)
        matrix.append(row)
    for j, miner in enumerate(miners):
        if sum(row[j] for row in matrix) > 1.0 + 1e-6:
            raise ScenarioError(
                f"bonds for miner {miner['uid']} sum above one across validators"
            )
    return matrix


def _normalized(weights):
    """Scale a validator weight vector to sum to 1, as on chain.

    An all-zero vector stays all zero. Without this a validator that
    sets every weight to 1 would count far more than chain rules allow.
    """
    total = sum(weights)
    if total <= 0:
        return [0.0] * len(weights)
    return [w / total for w in weights]


def _sparse(row, miners):
    return [[m["uid"], value] for m, value in zip(miners, row) if value > 0]


def run_scenario(scenario, _bonds_state=None):
    kappa, bond_alpha, bonds_penalty, initial_bonds = _validate(scenario)
    if _bonds_state is not None:
        initial_bonds = _bonds_state
    validators = scenario["validators"]
    miners = scenario["miners"]
    raw_stakes = [float(v["stake"]) for v in validators]
    # Stake is only used relatively. Scaling by the maximum first keeps
    # huge finite stakes from overflowing the total to infinity.
    max_stake = max(raw_stakes)
    stakes = [stake / max_stake for stake in raw_stakes]
    total_stake = sum(stakes)
    weight_rows = [_normalized([float(w) for w in v["weights"]]) for v in validators]

    consensus = []
    for j in range(len(miners)):
        column = [row[j] for row in weight_rows]
        # kappa shifts the consensus point: kappa 0.5 is the stake median,
        # higher kappa demands more stake agreement before a weight counts.
        consensus.append(_kappa_consensus(column, stakes, kappa))

    validator_results = []
    raw_incentive = [0.0] * len(miners)
    for v, stake, raw_stake, row in zip(validators, stakes, raw_stakes, weight_rows):
        clipped = [min(w, c) for w, c in zip(row, consensus)]
        share = stake / total_stake
        for j, c in enumerate(clipped):
            raw_incentive[j] += share * c
        validator_results.append(
            {"uid": v["uid"], "stake": raw_stake, "stake_share": share, "clipped": clipped}
        )

    total_raw = sum(raw_incentive)
    incentives = [r / total_raw if total_raw > 0 else 0.0 for r in raw_incentive]

    # Validator bonds and dividends, Yuma style. Bond weight blends the
    # raw weight toward the clipped weight by bonds_penalty beta. The
    # instant bond of a validator in a miner is its stake weighted share
    # of all bond weight on that miner, so instant bonds per miner sum
    # to one. EMA bonds move bond_alpha of the way to instant bonds.
    # Dividends are bond times incentive, normalized to an emission share.
    bond_weights = [
        [
            (1 - bonds_penalty) * w + bonds_penalty * min(w, c)
            for w, c in zip(row, consensus)
        ]
        for row in weight_rows
    ]
    instant_bonds = [[0.0] * len(miners) for _ in validators]
    for j in range(len(miners)):
        column_total = sum(
            stakes[i] * bond_weights[i][j] for i in range(len(validators))
        )
        if column_total > 0:
            for i in range(len(validators)):
                instant_bonds[i][j] = stakes[i] * bond_weights[i][j] / column_total
    ema_bonds = [
        [
            bond_alpha * instant + (1 - bond_alpha) * previous
            for instant, previous in zip(instant_row, initial_row)
        ]
        for instant_row, initial_row in zip(instant_bonds, initial_bonds)
    ]
    raw_dividends = [
        sum(bond * incentive for bond, incentive in zip(row, incentives))
        for row in ema_bonds
    ]
    total_dividends = sum(raw_dividends)
    dividends = [
        d / total_dividends if total_dividends > 0 else 0.0 for d in raw_dividends
    ]
    for entry, dividend, raw_dividend, bond_row, instant_row in zip(
        validator_results, dividends, raw_dividends, ema_bonds, instant_bonds
    ):
        entry["dividends"] = dividend
        entry["raw_dividends"] = raw_dividend
        entry["bonds"] = _sparse(bond_row, miners)
        entry["instant_bonds"] = _sparse(instant_row, miners)

    warnings = []
    if total_raw == 0:
        warnings.append(
            {"code": "no_incentive", "detail": "every clipped weight is zero"}
        )
    # One summarized warning, however many miners earn zero. On a live
    # subnet most uids earn zero incentive (subnet 1 on 16 December
    # 2026: 252 of 256, matching chain incentive exactly), so a warning
    # per miner would bury every other check. Full uids stay available
    # as structured data; the human detail names only the first few.
    dead_uids = [
        miner["uid"]
        for miner, incentive in zip(miners, incentives)
        if incentive == 0.0 and total_raw > 0
    ]
    if dead_uids:
        if len(dead_uids) == 1:
            detail = (
                f"miner {dead_uids[0]} earns zero incentive "
                f"(1 of {len(miners)} miners)"
            )
        else:
            shown = ", ".join(str(uid) for uid in dead_uids[:10])
            extra = len(dead_uids) - 10
            suffix = f", and {extra} more" if extra > 0 else ""
            detail = (
                f"{len(dead_uids)} of {len(miners)} miners earn zero "
                f"incentive (uids {shown}{suffix})"
            )
        warnings.append(
            {
                "code": "dead_miner",
                "detail": detail,
                "count": len(dead_uids),
                "total": len(miners),
                "uids": dead_uids,
            }
        )
    whale_share = max(stakes) / total_stake
    if whale_share > 0.5:
        warnings.append(
            {
                "code": "stake_whale",
                "detail": f"one validator holds {whale_share:.1%} of stake",
            }
        )

    copy_flags = []
    for i in range(len(validators)):
        for k in range(i + 1, len(validators)):
            sim = cosine(weight_rows[i], weight_rows[k])
            if sim >= 0.999:
                copy_flags.append(
                    {
                        "a": min(validators[i]["uid"], validators[k]["uid"]),
                        "b": max(validators[i]["uid"], validators[k]["uid"]),
                        "similarity": round(sim, 6),
                    }
                )

    result = {
        "name": scenario.get("name", "unnamed"),
        "kappa": kappa,
        "bond_alpha": bond_alpha,
        "bonds_penalty": bonds_penalty,
        "consensus": consensus,
        "validators": validator_results,
        "miners": [
            {"uid": m["uid"], "incentive": inc}
            for m, inc in zip(miners, incentives)
        ],
        "hhi": hhi(incentives),
        "gini": gini(incentives),
        "copy_flags": copy_flags,
        "warnings": warnings,
    }
    if all("chain_incentive" in miner for miner in miners):
        # Chain scenarios carry the incentive the chain itself recorded.
        # Comparing earners and the zero set is the honest check on the
        # simulator: shares can differ a little because chain incentive
        # comes from the last epoch run while weights are current, but
        # who earns zero at all should agree.
        raw_chain = [float(miner["chain_incentive"]) for miner in miners]
        raw_chain_total = sum(raw_chain)
        normalized = chain_total_is_partial(
            raw_chain_total, sum(1 for value in raw_chain if value > 0)
        )
        # Always compare distributions on the same scale, and say so
        # whenever the recorded total was not already one.
        chain = (
            [value / raw_chain_total for value in raw_chain]
            if raw_chain_total > 0
            else raw_chain
        )
        mismatches = [
            miner["uid"]
            for miner, simulated, recorded in zip(miners, incentives, chain)
            if (simulated == 0.0) != (recorded == 0.0)
        ]
        result["chain_comparison"] = {
            "miners": len(miners),
            "simulated_earners": sum(1 for value in incentives if value > 0),
            "chain_earners": sum(1 for value in chain if value > 0),
            "dead_agreement": len(miners) - len(mismatches),
            "dead_mismatch_uids": mismatches,
            "max_incentive_delta": max(
                abs(simulated - recorded)
                for simulated, recorded in zip(incentives, chain)
            ),
            "raw_chain_incentive_total": raw_chain_total,
            "chain_incentive_normalized": normalized,
        }
    return result


U16_MAX = 65535


def chain_total_is_partial(total, earners):
    """True when recorded chain incentive really falls short of one.

    The chain stores each incentive as a u16 fraction of 65535, so a full
    distribution can read a little under (or over) one: up to one u16
    step per earning uid. Only a gap larger than that is a partial
    distribution worth flagging; the values are rescaled either way.
    """
    if total <= 0:
        return False
    tolerance = max(int(earners), 0) / U16_MAX + 1e-12
    return abs(total - 1.0) > tolerance


def _kappa_consensus(values, stakes, kappa):
    """Highest weight backed by at least kappa of total stake.

    kappa 0.5 equals the stake median. Higher kappa demands more stake
    agreement, so consensus can only fall as kappa rises: sorting values
    ascending, the crossing point sits at (1 - kappa) of total stake.
    """
    pairs = sorted((value, stake) for value, stake in zip(values, stakes) if stake > 0)
    total = sum(stake for _, stake in pairs)
    threshold = (1 - kappa) * total
    cumulative = 0.0
    for value, stake in pairs:
        cumulative += stake
        # Strictly greater: stake exactly at the threshold still counts
        # as backing the next value up, so an exact kappa tie agrees.
        if cumulative > threshold:
            return value
    return pairs[-1][0]
