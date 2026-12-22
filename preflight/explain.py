"""Explain a subnet's dashboard risk score and make a README badge for it.

Read only: this module never changes the score, the risk bands or any
gate check. It takes the ranking row that scan.summarize already
computes and breaks the combined risk score into its three parts (top
validator stake share, incentive HHI, share of validator pairs that
look copied), names the part that drives it, and gives the subnet
owner one concrete next step for each part. It also renders a small
static SVG badge and a shields.io endpoint JSON per subnet, so an
owner can show the daily status in their own README.
"""

import html
import math

PAGES_URL = "https://pedieth.github.io/subnet-preflight"

_BAND_COLORS = {"high": "#b3261e", "medium": "#9a6700", "low": "#0f6e5c"}
_SHIELDS_COLORS = {"high": "critical", "medium": "orange", "low": "success"}
_BAND_TEXT = {"high": "high", "medium": "medium", "low": "low"}


def score_text(score):
    """Two decimals rounded down, so the shown number never crosses a band
    edge the score itself has not reached (0.7496 reads 0.74, medium)."""
    return f"{math.floor(score * 100 + 1e-9) / 100:.2f}"


def copy_fraction(row):
    """Share of validator pairs flagged near identical, 0 to 1."""
    n = row.get("validators") or 0
    pairs = n * (n - 1) / 2
    return min(1.0, row["copy_pairs"] / pairs) if pairs else 0.0


def explain(row):
    """Break a ranking row into its three risk factors, largest first.

    Each factor carries its 0 to 1 value, its share of the combined
    score, a plain finding and a fix a subnet owner can act on. The
    factor values average to row["risk_score"] by construction.
    """
    n = row.get("validators") or 0
    pairs = int(n * (n - 1) / 2)
    file = f"sn{row.get('netuid')}.json"
    copy_frac = copy_fraction(row)
    factors = [
        {
            "code": "stake",
            "title": "Validator stake concentration",
            "value": row["whale_share"],
            "finding": (
                f"The largest validator holds {row['whale_share'] * 100:.1f}% "
                f"of validator stake across {n} validator(s)."
            ),
            "fix": (
                "Consensus follows stake, so one large validator can set "
                "miner rewards alone. Bring more independent validators "
                "in (child hotkeys, delegation campaigns, validator "
                "grants) and check how rewards move with "
                f"`python -m preflight stress {file}` (whale variant)."
            ),
        },
        {
            "code": "hhi",
            "title": "Incentive concentration (HHI)",
            "value": row["hhi"],
            "finding": (
                f"Incentive HHI is {row['hhi']:.3f}; the top miner takes "
                f"{row['top_miner_share'] * 100:.1f}% and "
                f"{round(row.get('zero_share', 0.0) * (row.get('miners') or 0))} "
                f"of {row.get('miners') or 0} miners earn zero."
            ),
            "fix": (
                "A few miners take almost all rewards. If that is not "
                "the design, score on a smoother curve (rank or capped "
                "rewards instead of winner take all) and test the change "
                f"with `python -m preflight compare {file} new.json` "
                "before you ship it."
            ),
        },
        {
            "code": "copy",
            "title": "Copied validator weights",
            "value": copy_frac,
            "finding": (
                f"{row['copy_pairs']} of {pairs} validator pair(s) set near "
                "identical weights."
            ),
            "fix": (
                "Copying pays when weights are public before they count. "
                "Turn on commit reveal weights, give each validator its "
                "own challenges, and check whether copying still pays "
                f"with `python -m preflight copy-profit {file} --validator A --source B`."
            ),
        },
    ]
    total = sum(f["value"] for f in factors)
    for factor in factors:
        factor["share"] = factor["value"] / total if total > 0 else 0.0
    factors.sort(key=lambda f: -f["value"])
    return {
        "netuid": row.get("netuid"),
        "risk": row["risk"],
        "risk_score": row["risk_score"],
        "driver": factors[0]["code"] if total > 0 else None,
        "reproduce": (
            f"python -m preflight scenario --from-chain --netuid "
            f"{row.get('netuid')} --out {file}"
        ),
        "factors": factors,
    }


def _text_width(text):
    # Rough Verdana 11px advance; good enough for a static badge.
    return int(sum(7 if c.isupper() or c.isdigit() else 6 for c in text) + 10)


def badge_svg(row):
    """Flat two part SVG badge: 'subnet N risk | HIGH 0.81'."""
    label = f"subnet {row.get('netuid')} risk"
    message = f"{_BAND_TEXT[row['risk']]} {score_text(row['risk_score'])}"
    color = _BAND_COLORS[row["risk"]]
    lw, mw = _text_width(label), _text_width(message)
    width = lw + mw
    esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
    title = esc(f"{label}: {message}")
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='20' "
        f"role='img' aria-label='{title}'><title>{title}</title>"
        f"<rect width='{lw}' height='20' fill='#555'/>"
        f"<rect x='{lw}' width='{mw}' height='20' fill='{color}'/>"
        "<g fill='#fff' font-family='Verdana,DejaVu Sans,sans-serif' "
        "font-size='11' text-anchor='middle'>"
        f"<text x='{lw / 2:.1f}' y='14'>{esc(label)}</text>"
        f"<text x='{lw + mw / 2:.1f}' y='14'>{esc(message)}</text>"
        "</g></svg>"
    )


def badge_endpoint(row):
    """shields.io endpoint JSON for the same badge."""
    return {
        "schemaVersion": 1,
        "label": f"subnet {row.get('netuid')} risk",
        "message": f"{_BAND_TEXT[row['risk']]} {score_text(row['risk_score'])}",
        "color": _SHIELDS_COLORS[row["risk"]],
    }


def badge_markdown(netuid):
    page = f"{PAGES_URL}/netuid-{netuid}.html#risk"
    return f"[![Subnet Preflight risk]({PAGES_URL}/badge/netuid-{netuid}.svg)]({page})"
