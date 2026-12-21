"""Replay one subnet over past blocks and score each point.

Reads historic neuron state from an archive endpoint at evenly spaced
blocks, runs the same simulation and checks as a live run at each
point, and reports how the verdict moved over time and how closely the
simulated zero-incentive set matched the chain at that block. A block
that cannot be read or scored is recorded with its reason, never
dropped silently.
"""

from .chain import ChainDecodeError, fetch_neurons, scenario_from_neurons
from .rpc import RpcError, call
from .scan import summarize
from .simulate import ScenarioError

MAX_POINTS = 60
BLOCKS_PER_DAY = 7200


class BacktestError(ValueError):
    """Raised for unusable backtest settings."""


def plan_blocks(head, points, step):
    """Oldest-first block numbers ending at head."""
    for name, value in (("head", head), ("points", points), ("step", step)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise BacktestError(f"{name} must be an integer")
    if not 1 <= points <= MAX_POINTS:
        raise BacktestError(f"points must be between 1 and {MAX_POINTS}")
    if step < 1:
        raise BacktestError("step must be at least 1 block")
    oldest = head - (points - 1) * step
    if oldest < 1:
        raise BacktestError("the replay window reaches before block 1")
    return [oldest + i * step for i in range(points)]


def _hash_at(url, block):
    result, _ = call(url, "chain_getBlockHash", [block])
    if not isinstance(result, str) or not result.startswith("0x"):
        raise RpcError(f"no block hash for block {block}")
    return result


def backtest(url, netuid, blocks, fetch=None, block_hash=None, kappa=0.5):
    """Score netuid at each block. Returns (rows, skipped)."""
    fetch = fetch or fetch_neurons
    block_hash = block_hash or _hash_at
    rows, skipped = [], []
    for block in blocks:
        try:
            neurons = fetch(url, netuid, at=block_hash(url, block))
            scenario = scenario_from_neurons(
                neurons, netuid=netuid, block=block, endpoint=url,
                captured_at=f"block {block}", kappa=kappa,
            )
            row = summarize(scenario)
        except (RpcError, ChainDecodeError, ScenarioError) as exc:
            skipped.append({"block": block, "reason": str(exc)})
            continue
        row["block"] = block
        rows.append(row)
    return rows, skipped


def verdict_changes(rows):
    changes = []
    for before, after in zip(rows, rows[1:]):
        if before["verdict"] != after["verdict"]:
            changes.append({"block": after["block"], "from": before["verdict"],
                            "to": after["verdict"]})
    return changes


def _pct(value):
    return f"{value * 100:.1f}%"


def _agreement(row):
    match, total = row.get("chain_match"), row.get("chain_miners")
    if isinstance(match, int) and isinstance(total, int) and total > 0:
        marker = " *" if row.get("chain_incentive_normalized") else ""
        return _pct(match / total) + marker
    return "n/a"


def render_backtest_markdown(netuid, rows, skipped):
    lines = [f"# Backtest, subnet {netuid}", ""]
    if not rows:
        lines.append("No block in the window could be scored.")
    else:
        counts = {}
        for row in rows:
            counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        summary = ", ".join(f"{counts[v]} {v}" for v in ("fail", "warn", "pass") if v in counts)
        lines.append(f"{len(rows)} blocks scored from {rows[0]['block']} to "
                     f"{rows[-1]['block']}: {summary}.")
        changes = verdict_changes(rows)
        if changes:
            moved = "; ".join(f"block {c['block']} {c['from']} to {c['to']}" for c in changes)
            lines.append(f"Verdict changed {len(changes)} time(s): {moved}.")
        else:
            lines.append("Verdict held steady across the window.")
        lines += ["", "| Block | Verdict | Validators | Whale stake | Top miner | "
                  "Copy pairs | Chain agreement |",
                  "|---|---|---|---|---|---|---|"]
        for row in rows:
            lines.append(
                f"| {row['block']} | {row['verdict']} | {row['validators']} | "
                f"{_pct(row['whale_share'])} | {_pct(row['top_miner_share'])} | "
                f"{row['copy_pairs']} | {_agreement(row)} |"
            )
        normalized = [
            row for row in rows if row.get("chain_incentive_normalized")
        ]
        if normalized:
            details = "; ".join(
                f"block {row['block']} recorded "
                f"{row['raw_chain_incentive_total'] * 100:.2f}%"
                for row in normalized
            )
            lines += [
                "",
                "* Chain incentive did not total 100% and was normalized "
                f"before comparison: {details}.",
            ]
    if skipped:
        lines += ["", "Not scored:"]
        for item in skipped:
            reason = str(item["reason"]).replace("|", "/").replace("\n", " ")
            lines.append(f"- block {item['block']}: {reason}")
    return "\n".join(lines) + "\n"
