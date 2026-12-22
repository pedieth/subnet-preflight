"""GitHub Pages style dashboard: one static HTML file.

The only script is a tiny theme toggle: light and dark, defaulting to
the system preference, with the reader choice kept in localStorage.

Layout answers the judge question in the first screen: verdict badge
and four number tiles, then copy clusters (pairs collapsed by union
find, full pair table in a closed details block), stress variants as
HTML bars readable on a phone, and validator dividends. Colors and
fonts match the gate report, dark mode included. Every dynamic value
is escaped. A scheduled workflow regenerates it daily from live data.
"""

import html
from datetime import datetime, timezone

from .checks import evaluate
from .simulate import ScenarioError, run_scenario

_CSS = """
:root{--ink:#1a1a1a;--muted:#5c5c5c;--line:#d9d9d9;--accent:#0f6e5c;
--warn:#9a6700;--fail:#b3261e;--bg:#ffffff;--panel:#f6f6f6;--highlight:#fdf3d7}
*{box-sizing:border-box}body{margin:0;font:15px/1.55 -apple-system,Segoe UI,Roboto,sans-serif;
color:var(--ink);background:var(--bg);overflow-wrap:anywhere}
main{max-width:920px;margin:0 auto;padding:32px 20px 64px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:32px 0 10px}
.sub{color:var(--muted);margin:0 0 16px}
.verdict{display:inline-block;padding:4px 12px;border-radius:999px;font-weight:600;
border:1px solid var(--line)}
.verdict.pass{color:var(--accent)}.verdict.warn{color:var(--warn)}.verdict.fail{color:var(--fail)}
.pill{display:inline-block;padding:1px 10px;border-radius:999px;font-size:12px;
font-weight:700;border:1px solid var(--line);white-space:nowrap}
.pill.pass{color:var(--accent)}.pill.warn{color:var(--warn)}.pill.fail{color:var(--fail)}
.checks{list-style:none;padding:0;margin:8px 0}
.checks li{padding:4px 0;border-bottom:1px solid var(--line);font-size:14px}
.bar i.whale{background:#b3261e}.bar i.dead_miner{background:#9a6700}
.bar i.copycat{background:#6a4fc4}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0 8px}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:12px}
.tile-num{display:block;font-size:24px;font-weight:700;font-variant-numeric:tabular-nums}
.tile-label{color:var(--muted);font-size:13px}.tile-note{display:block;color:var(--muted);font-size:12px;margin-top:4px}
header.top{display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;border-bottom:1px solid var(--line);padding-bottom:14px;margin-bottom:20px}
.brand{font-weight:700;font-size:18px}.tagline{color:var(--muted);font-size:14px}
.btn{display:inline-block;padding:6px 14px;border:1px solid var(--line);border-radius:999px;color:var(--ink);text-decoration:none;font-size:14px;margin-left:8px}
header.top nav{display:flex;align-items:center;flex-wrap:wrap}
.theme-toggle{width:36px;height:36px;margin-left:8px;padding:0;display:inline-flex;
align-items:center;justify-content:center;border:1px solid var(--line);
border-radius:999px;background:var(--panel);color:var(--ink);cursor:pointer;
transition:border-color .2s ease,color .2s ease,transform .2s ease}
.theme-toggle:hover{border-color:var(--accent);color:var(--accent);transform:translateY(-1px)}
.theme-toggle:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.theme-toggle svg{width:17px;height:17px;fill:none;stroke:currentColor;
stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.theme-toggle .sun{display:none}
:root[data-theme='dark'] .theme-toggle .sun{display:block}
:root[data-theme='dark'] .theme-toggle .moon{display:none}
@media (prefers-reduced-motion:reduce){.theme-toggle{transition:none}}
body{transition:background-color .2s ease,color .2s ease}
@media (prefers-reduced-motion:reduce){body{transition:none}}
.headline{font-size:20px;font-weight:700;line-height:1.35;margin:18px 0 6px}
footer{border-top:1px solid var(--line);margin-top:40px;padding-top:14px;color:var(--muted);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;color:var(--ink);text-decoration:none}
.num,.tile-num,.stress-nums,td,th{font-variant-numeric:tabular-nums}
@media (max-width:600px){.tiles{grid-template-columns:repeat(2,1fr)}}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600}
.num{text-align:right;font-variant-numeric:tabular-nums}
tr.highlight td{background:var(--highlight)}
code{font-family:ui-monospace,Menlo,monospace;font-size:13px}
.chip{display:inline-block;padding:1px 9px;margin:0 4px 4px 0;border:1px solid var(--line);
border-radius:999px;background:var(--panel);font-variant-numeric:tabular-nums}
.cluster{margin:0 0 12px}
details{margin:8px 0 0}summary{cursor:pointer;color:var(--muted);font-size:14px}
.stress-row{display:grid;grid-template-columns:96px 1fr auto;gap:10px;align-items:center;
font-size:14px;padding:6px 0;border-bottom:1px solid var(--line)}
.stress-bars{min-width:0}
.bar{display:block;height:8px;background:var(--panel);border-radius:4px;margin:2px 0}
@media (max-width:600px){
.stress-row{grid-template-columns:1fr auto}
.stress-bars{grid-column:1/-1;order:3}
.stress-nums{order:2}
}
.bar i{display:block;height:8px;border-radius:4px}
.bar .base{background:#8a8a8a}
.stress-nums{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.risk-card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:4px 16px 12px;margin:20px 0}
.risk-card h2{margin-top:16px}
.factor{padding:10px 0;border-top:1px solid var(--line)}
.factor p{margin:6px 0 0;font-size:14px}.factor .fix{color:var(--muted)}
.factor-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.factor-num{margin-left:auto;font-weight:700;font-variant-numeric:tabular-nums}
.risk-card p .factor-num{margin-left:0}
.bar i.risk-high{background:var(--fail)}.bar i.risk-medium{background:var(--warn)}.bar i.risk-low{background:var(--accent)}
.snippet{white-space:pre-wrap;word-break:break-all;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px;margin:8px 0;user-select:all}
.delta{font-weight:700;font-variant-numeric:tabular-nums}
.delta.pos{color:var(--accent)}.delta.neg{color:var(--fail)}.delta.flat{color:var(--muted)}
:root[data-theme='light']{color-scheme:light}
:root[data-theme='dark']{color-scheme:dark;--ink:#ececec;--muted:#a8a8a8;--line:#3a3a3a;
--bg:#141414;--panel:#222222;--accent:#3ec9a7;--highlight:#3a3216;--warn:#e3b341;--fail:#ff7b72}
:root[data-theme='dark'] .bar i.whale{background:#ff7b72}
:root[data-theme='dark'] .bar i.dead_miner{background:#d29922}
:root[data-theme='dark'] .bar i.copycat{background:#a371f7}
@media (prefers-color-scheme:dark){:root:not([data-theme]){color-scheme:dark;--ink:#ececec;--muted:#a8a8a8;--line:#3a3a3a;
--bg:#141414;--panel:#222222;--accent:#3ec9a7;--highlight:#3a3216;--warn:#e3b341;--fail:#ff7b72}
:root:not([data-theme]) .bar i.whale{background:#ff7b72}
:root:not([data-theme]) .bar i.dead_miner{background:#d29922}
:root:not([data-theme]) .bar i.copycat{background:#a371f7}
:root:not([data-theme]) .theme-toggle .sun{display:block}
:root:not([data-theme]) .theme-toggle .moon{display:none}}
"""

_VARIANT_COLORS = {"whale": "#b3261e", "dead_miner": "#9a6700", "copycat": "#6a4fc4"}
_VARIANT_TITLES = {"whale": "Whale", "dead_miner": "Dead miner", "copycat": "Copycat"}
_STRESS_LIMIT = 20
_CARD_LIMIT = 6


_THEME_HEAD_JS = (
    "<script>(function(){var t=null;"
    "try{t=localStorage.getItem('subnet-preflight-theme')}catch(e){}"
    "if(t!=='light'&&t!=='dark'){"
    "t=window.matchMedia&&matchMedia('(prefers-color-scheme: dark)').matches"
    "?'dark':'light'}"
    "document.documentElement.setAttribute('data-theme',t)})();</script>"
)

_THEME_JS = (
    "<script>(function(){"
    "var b=document.querySelector('.theme-toggle');if(!b)return;"
    "function label(){var dark=document.documentElement"
    ".getAttribute('data-theme')==='dark';"
    "b.setAttribute('aria-label',dark?'Switch to light theme'"
    ":'Switch to dark theme');"
    "b.title=dark?'Light theme':'Dark theme'}"
    "label();"
    "b.addEventListener('click',function(){"
    "var next=document.documentElement.getAttribute('data-theme')==='dark'"
    "?'light':'dark';"
    "document.documentElement.setAttribute('data-theme',next);"
    "try{localStorage.setItem('subnet-preflight-theme',next)}catch(e){}"
    "label()})})();</script>"
)

_MOON_SVG = (
    "<svg class='moon' viewBox='0 0 24 24' aria-hidden='true'>"
    "<path d='M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z'/></svg>"
)
_SUN_SVG = (
    "<svg class='sun' viewBox='0 0 24 24' aria-hidden='true'>"
    "<circle cx='12' cy='12' r='4'/>"
    "<path d='M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4"
    "M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4'/></svg>"
)


def _header():
    """Brand left; GitHub, Use in CI and the small theme toggle right."""
    return (
        "<header class='top'><div><div class='brand'>Subnet Preflight</div>"
        "<div class='tagline'>Pre-launch testing for Bittensor subnets</div></div>"
        "<nav><a class='btn' href='https://github.com/pedieth/subnet-preflight'>GitHub</a>"
        "<a class='btn' href='https://github.com/pedieth/subnet-preflight#use-the-gate-in-your-ci'>Use in CI</a>"
        "<button type='button' class='theme-toggle' "
        "aria-label='Switch to dark theme' title='Dark theme'>"
        + _MOON_SVG + _SUN_SVG + "</button></nav></header>"
    )



def _esc(value):
    return html.escape(str(value), quote=True)


def _copy_clusters(copy_flags):
    """Collapse near-identical pairs into clusters by union find.

    Thirty six pairs on a live subnet are usually one group of
    validators running the same weights, not thirty six findings.
    Cluster similarity is the weakest flagged pair inside it. In a
    transitive chain the two ends can be less alike than that, so the
    page labels it as the weakest flagged pair, not a group minimum.
    """
    parent = {}

    def find(uid):
        parent.setdefault(uid, uid)
        while parent[uid] != uid:
            parent[uid] = parent[parent[uid]]
            uid = parent[uid]
        return uid

    for flag in copy_flags:
        root_a, root_b = find(flag["a"]), find(flag["b"])
        if root_a != root_b:
            parent[root_b] = root_a
    groups = {}
    for uid in list(parent):
        groups.setdefault(find(uid), []).append(uid)
    clusters = []
    for uids in groups.values():
        members = set(uids)
        similarity = min(
            flag["similarity"]
            for flag in copy_flags
            if flag["a"] in members and flag["b"] in members
        )
        clusters.append({"uids": sorted(uids), "similarity": similarity})
    clusters.sort(key=lambda c: (-len(c["uids"]), c["uids"][0]))
    return clusters


def _human_time(value):
    """ISO timestamp to '16 Dec 2026, 11:37 UTC'; raw text if unparsable."""
    text = str(value)
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return _esc(value)
    if "T" not in text and " " not in text:
        return moment.strftime("%d %b %Y")
    if moment.tzinfo is None:
        return moment.strftime("%d %b %Y, %H:%M")
    try:
        moment = moment.astimezone(timezone.utc)
    except OverflowError:
        return _esc(value)
    return moment.strftime("%d %b %Y, %H:%M UTC")


def _pct(share):
    """Percent with two decimals; tiny nonzero shares never read as zero."""
    if 0 < share * 100 < 0.01:
        return "&lt;0.01%"
    return f"{share * 100:.2f}%"


def _stress_rows(baseline, variant):
    """HTML bars for miners nonzero before or after; the rest is a count."""
    base = {m["uid"]: m["incentive"] for m in baseline["miners"]}
    active = [
        m for m in variant["miners"] if base[m["uid"]] > 0 or m["incentive"] > 0
    ]
    active.sort(key=lambda m: max(base[m["uid"]], m["incentive"]), reverse=True)
    zero_count = len(variant["miners"]) - len(active)
    shown = active[:_STRESS_LIMIT]
    scale = max(
        [base[m["uid"]] for m in active] + [m["incentive"] for m in active] + [0.01]
    )
    bar_class = variant["code"] if variant["code"] in _VARIANT_COLORS else "copycat"
    rows = []
    for miner in shown:
        uid = miner["uid"]
        delta_pp = round((miner["incentive"] - base[uid]) * 100, 2)
        if delta_pp > 0:
            delta_class = "pos"
        elif delta_pp < 0:
            delta_class = "neg"
        else:
            delta_class = "flat"
        delta_text = f"{delta_pp:+.2f}" if delta_pp else "0.00"
        rows.append(
            "<div class='stress-row'>"
            f"<span>Miner {_esc(uid)}</span>"
            "<span class='stress-bars'>"
            f"<span class='bar'><i class='base' style='width:{base[uid] / scale * 100:.1f}%'></i></span>"
            f"<span class='bar'><i class='{bar_class}' "
            f"style='width:{miner['incentive'] / scale * 100:.1f}%'></i></span>"
            "</span>"
            f"<span class='stress-nums'>{_pct(base[uid])} to {_pct(miner['incentive'])} "
            f"<span class='delta {delta_class}'>{delta_text} pp</span></span>"
            "</div>"
        )
    if len(active) > len(shown):
        extra = len(active) - len(shown)
        rows.append(
            f"<p class='sub'>{extra} more miner{'s' if extra != 1 else ''} with "
            "nonzero incentive not shown.</p>"
        )
    if zero_count:
        rows.append(
            f"<p class='sub'>{zero_count} other "
            f"miner{'s' if zero_count != 1 else ''} at 0%.</p>"
        )
    return "".join(rows)


def _risk_card(row):
    """Read-only explain card for the dashboard risk score, plus badge."""
    import re
    from .explain import PAGES_URL, badge_markdown, explain, score_text

    def code(text):
        return re.sub(r"`([^`]+)`", r"<code>\1</code>", _esc(text))
    info = explain(row)
    band = row["risk"]
    rows = []
    for factor in info["factors"]:
        main = factor["code"] == info["driver"]
        tag = " <span class='pill warn'>Main driver</span>" if main else ""
        rows.append(
            f"<div class='factor{' main' if main else ''}'>"
            f"<div class='factor-head'><strong>{_esc(factor['title'])}</strong>{tag}"
            f"<span class='factor-num'>{factor['value']:.2f}</span></div>"
            f"<span class='bar'><i class='risk-{_esc(band)}' style='width:{min(100.0, factor['value'] * 100):.1f}%'></i></span>"
            f"<p>{_esc(factor['finding'])}</p>"
            f"<p class='fix'><strong>Fix:</strong> {code(factor['fix'])}</p></div>"
        )
    netuid = row.get("netuid")
    badge = f"{PAGES_URL}/badge/netuid-{netuid}.svg"
    return (
        "<section id='risk' class='risk-card'>"
        "<h2>Why this risk score</h2>"
        f"<p><span class='pill {_RISK_PILL[band]}'>{_esc(_RISK_LABEL[band])} RISK</span> "
        f"<span class='factor-num'>{score_text(row['risk_score'])}</span> "
        "<span class='sub'>average of the three factors below, each 0 to 1; "
        "high from 0.75, medium from 0.45.</span></p>"
        + "".join(rows)
        + "<p class='sub'>Reproduce this subnet locally, then run the "
        "commands above on the file:</p>"
        f"<pre class='snippet'><code>{_esc(info['reproduce'])}</code></pre>"
        + "<h2>Badge for your README</h2>"
        "<p class='sub'>Updates with the daily scan and links back to this "
        "section. A shields.io endpoint is at "
        f"<code>badge/netuid-{_esc(netuid)}.json</code>.</p>"
        f"<p><img src='badge/netuid-{_esc(netuid)}.svg' alt='Subnet {_esc(netuid)} risk badge' height='20'></p>"
        f"<pre class='snippet'><code>{_esc(badge_markdown(netuid))}</code></pre>"
        f"<p class='sub'>Permalink: <a href='{_esc(PAGES_URL)}/netuid-{_esc(netuid)}.html#risk'>"
        f"netuid-{_esc(netuid)}.html#risk</a> · <a href='{_esc(badge)}'>SVG</a></p>"
        "</section>"
    )


def render_pages_html(scenario, stress, row=None):
    """One subnet page. With a ranking row (multi-subnet dashboard) it
    also explains the risk score and offers a README badge."""
    result = run_scenario(scenario)
    source = scenario.get("source")
    if source is None:
        source = {}
    if not isinstance(source, dict):
        raise ScenarioError("scenario source must be an object")
    clusters = _copy_clusters(result["copy_flags"])
    gate = evaluate(simulation=result)
    verdict = gate["verdict"]
    tiles = "".join(
        f"<div class='tile'><span class='tile-num'>{_esc(value)}</span>"
        f"<span class='tile-label'>{label}</span>"
        f"<span class='tile-note'>{note}</span></div>"
        for value, label, note in (
            (len(result["validators"]), "Validators", "stake holders scoring miners"),
            (len(result["miners"]), "Miners", "uids that can earn incentive"),
            (len(clusters), "Copy clusters", "groups with near identical weights"),
            (f"{result['hhi']:.3f}", "HHI", "incentive concentration, 1 means one miner takes all"),
        )
    )
    top = max(result["miners"], key=lambda m: m["incentive"], default=None)
    headline = ""
    if top and top["incentive"] > 0:
        dead = next((v for v in stress.get("variants", []) if v.get("code") == "dead_miner"), None)
        shift = ""
        if dead:
            base = {m["uid"]: m["incentive"] for m in stress["baseline"]["miners"]}
            moved = sum(max(0.0, m["incentive"] - base[m["uid"]]) for m in dead["miners"]) * 100
            shift = f" Removing the top earner shifts {moved:.0f} points of incentive."
        headline = (f"<p class='headline'>Miner {_esc(top['uid'])} takes "
                    f"{top['incentive'] * 100:.1f}% of incentive.{shift}</p>")

    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>{'Subnet ' + _esc(row['netuid']) + ' risk - ' if row else ''}Subnet Preflight dashboard</title>",
        "<meta name='description' content='Pre-launch testing for Bittensor subnets: live incentive simulation, copy clusters and stress tests.'>",
        "<meta property='og:title' content='Subnet Preflight'>",
        "<meta property='og:description' content='Pre-launch testing for Bittensor subnets.'>",
        "<meta property='og:image' content='https://pedieth.github.io/subnet-preflight/social-preview.png'>",
        "<link rel='icon' href='https://github.com/pedieth/subnet-preflight/raw/main/logo.png'>",
        _THEME_HEAD_JS + f"<style>{_CSS}</style></head><body><main>",
        _header(),
        "<h1>Subnet Preflight dashboard</h1>",
        f"<p class='sub'>{_esc(result['name'])}. Gini {_esc(round(result['gini'], 3))}, "
        f"{len(result['copy_flags'])} near-identical validator pair(s).</p>",
        f"<p><span class='verdict {_esc(verdict)}'>{_esc(verdict.upper())}</span></p>",
        headline,
        f"<div class='tiles'>{tiles}</div>",
        _risk_card(row) if row else "",
        f"<p class='sub'>Gini {result['gini']:.3f} measures incentive inequality: "
        "0 means every miner earns the same, 1 means one miner earns everything. "
        "HHI measures concentration the same way for the top earners.</p>",
    ]
    check_items = "".join(
        f"<li><span class='pill {_esc(c['status'])}'>"
        f"{_esc(str(c['status']).upper())}</span> "
        f"<strong>{_esc(str(c['code']).replace('_', ' ').capitalize())}</strong>: "
        f"{_esc(c['detail'])}</li>"
        for c in gate["checks"]
    )
    parts.append(
        "<h2>Why this verdict</h2>"
        "<p class='sub'>Gate checks on the baseline scenario with "
        "default thresholds. Stress outcomes below do not change it.</p>"
        f"<ul class='checks'>{check_items}</ul>"
    )
    if source:
        bits = []
        if source.get("netuid") is not None:
            bits.append(f"netuid {_esc(source['netuid'])}")
        if source.get("block") is not None:
            bits.append(f"at block {_esc(source['block'])}")
        if source.get("endpoint") is not None:
            bits.append(f"via <code>{_esc(source['endpoint'])}</code>")
        if source.get("captured_at") is not None:
            bits.append(f"captured {_human_time(source['captured_at'])}")
        if bits:
            parts.append(f"<p class='sub'>Source: {' '.join(bits)}.</p>")
    if clusters:
        blocks = []
        for cluster in clusters:
            chips = "".join(
                f"<span class='chip'>{_esc(uid)}</span>" for uid in cluster["uids"]
            )
            blocks.append(
                "<div class='cluster'>"
                f"<p>{len(cluster['uids'])} validators in one cluster, "
                f"weakest flagged pair {cluster['similarity'] * 100:.2f}%</p>"
                f"<p>{chips}</p></div>"
            )
        rows = "".join(
            f"<tr><td>{_esc(f['a'])}</td><td>{_esc(f['b'])}</td>"
            f"<td class='num'>{f['similarity'] * 100:.2f}%</td></tr>"
            for f in result["copy_flags"]
        )
        parts.append(
            "<h2>Near identical weight vectors</h2>"
            "<p class='sub'>A flag is a prompt to look, not proof of copying. "
            "Honest validators running similar scoring code converge.</p>"
            + "".join(blocks)
            + f"<details><summary>All {len(result['copy_flags'])} "
            f"pair{'s' if len(result['copy_flags']) != 1 else ''}</summary>"
            "<table><tr><th>Validator A</th><th>Validator B</th>"
            f"<th class='num'>Similarity</th></tr>{rows}</table></details>"
        )
    for variant in stress["variants"]:
        title = _VARIANT_TITLES.get(variant["code"], variant["code"])
        parts.append(f"<h2>Stress: {_esc(title)}</h2>")
        parts.append(
            f"<p class='sub'>{_esc(variant['detail'])}. Grey is baseline, "
            "color is after stress. Delta is in percentage points.</p>"
        )
        parts.append(_stress_rows(stress["baseline"], variant))
    rows = ""
    for v in sorted(result["validators"], key=lambda v: v["dividends"], reverse=True)[:25]:
        # Dividend share far above stake share is the interesting row:
        # bonds built earlier still pay after stake leaves.
        highlight = (
            v["dividends"] >= 0.005 and v["dividends"] + 1e-12 >= 3 * v["stake_share"]
        )
        row_class = " class='highlight'" if highlight else ""
        rows += (
            f"<tr{row_class}>"
            f"<td>Validator {_esc(v['uid'])}</td>"
            f"<td class='num'>{_pct(v['stake_share'])}</td>"
            f"<td class='num'>{_pct(v['dividends'])}</td></tr>"
        )
    parts.append(
        "<h2>Validator dividends, one epoch</h2>"
        "<p class='sub'>Highlighted rows earn a dividend share far above "
        "their stake share. Dividends follow bonds, so bonds built "
        "earlier still pay after stake leaves.</p>"
        "<table><tr><th>Validator</th><th class='num'>Stake share</th>"
        f"<th class='num'>Dividend share</th></tr>{rows}</table>"
    )
    if len(result["validators"]) > 25:
        parts.append(
            f"<p class='sub'>Top 25 of {len(result['validators'])} "
            "validators by dividend share.</p>"
        )
    parts.append(
        "<footer>Updated daily from live chain data. "
        "<a href='https://github.com/pedieth/subnet-preflight'>Repository</a> - "
        "MIT license - read-only, no wallet. Incentives and dividends are "
        "normalized shares, not token amounts.</footer>"
    )
    parts.append("</main>" + _THEME_JS + "</body></html>")
    return "".join(parts)


def render_index_html(scenarios, skipped=None):
    """Multi-subnet index: cards for a few subnets, a risk ranking for many."""
    if len(scenarios) > _CARD_LIMIT or skipped is not None:
        return _render_ranking_html(scenarios, skipped or [])
    cards = []
    for scenario in scenarios:
        result = run_scenario(scenario)
        source = scenario.get("source")
        if source is None:
            source = {}
        if not isinstance(source, dict):
            raise ScenarioError("scenario source must be an object")
        netuid = source.get("netuid")
        if not isinstance(netuid, int) or isinstance(netuid, bool):
            raise ScenarioError("multi-subnet pages need an integer source.netuid per scenario")
        verdict = evaluate(simulation=result)["verdict"]
        top = max((m["incentive"] for m in result["miners"]), default=0)
        cards.append(
            f"<a class='card' href='netuid-{_esc(netuid)}.html'>"
            f"<div class='brand'>Subnet {_esc(netuid)}</div>"
            f"<p><span class='verdict {_esc(verdict)}'>{_esc(verdict.upper())}</span></p>"
            f"<p class='sub'>{len(result['validators'])} validators, "
            f"{len(result['miners'])} miners, top miner {top * 100:.1f}% "
            f"of incentive, HHI {result['hhi']:.3f}.</p></a>"
        )
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Subnet Preflight</title>"
        "<meta name='description' content='Pre-launch testing for Bittensor subnets.'>"
        "<meta property='og:image' content='https://pedieth.github.io/subnet-preflight/social-preview.png'>"
        "<link rel='icon' href='https://github.com/pedieth/subnet-preflight/raw/main/logo.png'>"
        + _THEME_HEAD_JS + f"<style>{_CSS}</style></head><body><main>"
        + _header()
        + "<h1>Live subnets</h1>"
        "<p class='sub'>Daily verdict per subnet from live chain data. "
        "Pick one for copy clusters, stress tests and dividends.</p>"
        f"<div class='cards'>{''.join(cards)}</div>"
        "<footer>Updated daily from live chain data. "
        "<a href='https://github.com/pedieth/subnet-preflight'>Repository</a> - "
        "MIT license - read-only, no wallet.</footer>"
        "</main>" + _THEME_JS + "</body></html>"
    )


def _index_page(body):
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Subnet Preflight</title>"
        "<meta name='description' content='Pre-launch testing for Bittensor subnets.'>"
        "<meta property='og:image' content='https://pedieth.github.io/subnet-preflight/social-preview.png'>"
        "<link rel='icon' href='https://github.com/pedieth/subnet-preflight/raw/main/logo.png'>"
        + _THEME_HEAD_JS + f"<style>{_CSS}{_RANK_CSS}</style></head><body><main>"
        + _header() + body
        + "<footer>Updated daily from live chain data. "
        "<a href='https://github.com/pedieth/subnet-preflight'>Repository</a> - "
        "MIT license - read-only, no wallet.</footer>"
        "</main>" + _THEME_JS + "</body></html>"
    )


_RANK_CSS = """
.summary{display:grid;grid-template-columns:minmax(180px,.8fr) 1.2fr;background:var(--panel);border:1px solid var(--line);border-radius:12px;margin:16px 0 8px;overflow:hidden}
.summary-main{padding:16px 18px;border-right:1px solid var(--line)}
.summary-num{display:block;font-size:30px;line-height:1;font-weight:750;font-variant-numeric:tabular-nums}
.summary-label{display:block;color:var(--muted);font-size:13px;margin-top:5px}
.summary-verdicts{margin:10px 0 0;color:var(--muted);font-size:13px;font-variant-numeric:tabular-nums}
.summary-verdicts .fail{color:var(--fail)}.summary-verdicts .warn{color:var(--warn)}.summary-verdicts .pass{color:var(--accent)}
.summary-signals{margin:0;padding:8px 18px;display:grid;align-content:center}
.summary-signals div{display:flex;justify-content:space-between;gap:16px;align-items:baseline;padding:8px 0}
.summary-signals div+div{border-top:1px solid var(--line)}
.summary-signals dt{color:var(--muted);font-size:14px;min-width:0}
.summary-signals dd{margin:0;font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;flex:none;white-space:nowrap;text-align:right;min-width:3ch}
@media (max-width:600px){.summary{grid-template-columns:1fr}.summary-main{padding:14px 16px;border-right:0;border-bottom:1px solid var(--line)}.summary-signals{padding:4px 16px}}
.table-wrap{overflow-x:hidden}
.rank{table-layout:fixed;width:100%}
.rank th:nth-child(1){width:7%}.rank th:nth-child(2){width:17%}
.rank th:nth-child(3){width:14%}.rank th:nth-child(4){width:18%}
.rank th:nth-child(5){width:14%}.rank th:nth-child(6){width:9%}
.rank th:nth-child(7){width:10%}.rank th:nth-child(8){width:11%}
.rank td a{color:var(--ink);font-weight:600;white-space:nowrap;overflow-wrap:normal}
.rank th,.rank td{overflow-wrap:normal}
.rank th.num,.rank td.num{text-align:right}.rank td.num{white-space:nowrap}
.rank .short{display:none}
@media (max-width:600px){.rank{font-size:12.5px}.rank .opt{display:none}
.rank th:nth-child(1){width:10%}.rank th:nth-child(2){width:27%}
.rank th:nth-child(3){width:21%}.rank th:nth-child(4){width:21%}
.rank th:nth-child(5){width:21%}
.rank th,.rank td{padding:8px 3px}.pill{padding:1px 6px;font-size:11px}
.rank .full{display:none}.rank .short{display:inline}}
"""


_RISK_PILL = {"high": "fail", "medium": "warn", "low": "pass"}
_RISK_LABEL = {"high": "HIGH", "medium": "MED", "low": "LOW"}


def _render_ranking_html(scenarios, skipped):
    from .scan import rank
    netuids = []
    for scenario in scenarios:
        source = scenario.get("source")
        if not isinstance(source, dict):
            raise ScenarioError("multi-subnet pages need an integer source.netuid per scenario")
        netuid = source.get("netuid")
        if not isinstance(netuid, int) or isinstance(netuid, bool):
            raise ScenarioError("multi-subnet pages need an integer source.netuid per scenario")
        netuids.append(netuid)
    rows = rank(scenarios)
    counts = {"high": 0, "medium": 0, "low": 0}
    for row in rows:
        counts[row["risk"]] = counts.get(row["risk"], 0) + 1
    matched = [r for r in rows if isinstance(r["chain_match"], int) and r["chain_miners"]]
    full = sum(1 for r in matched if r["chain_match"] == r["chain_miners"])
    agree = sum(r["chain_match"] for r in matched)
    total = sum(r["chain_miners"] for r in matched)
    whales = sum(1 for r in rows if r["whale_share"] > 0.5)
    copy = sum(1 for r in rows if r["copy_pairs"])
    blocks = sorted({(s.get("source") or {}).get("block") for s in scenarios
                     if isinstance((s.get("source") or {}).get("block"), int)})
    block_note = f" at block {blocks[-1]}" if blocks else ""

    summary = (
        "<section class='summary' aria-label='Scan summary'>"
        "<div class='summary-main'>"
        f"<span class='summary-num'>{len(rows)}</span>"
        "<span class='summary-label'>subnets scored</span>"
        "<p class='summary-verdicts'>"
        f"<span class='fail'>{counts['high']} high</span> · "
        f"<span class='warn'>{counts['medium']} medium</span> · "
        f"<span class='pass'>{counts['low']} low risk</span></p></div>"
        "<dl class='summary-signals'>"
        f"<div><dt>Subnets with one validator over 50% stake</dt><dd>{whales}</dd></div>"
        f"<div><dt>Subnets with near-identical validators</dt><dd>{copy}</dd></div>"
        "</dl></section>"
    )
    normalized_rows = [
        row for row in rows if row.get("chain_incentive_normalized")
    ]
    if total:
        headline = (
            f"<p class='headline'>Simulator matched the on-chain "
            f"zero-incentive set exactly on {full} of {len(matched)} subnets "
            f"({agree:,} of {total:,} miners).</p>"
        )
    else:
        headline = ""
    body_rows = []
    for position, row in enumerate(rows, 1):
        netuid = row["netuid"]
        match = (f"{row['chain_match']}/{row['chain_miners']}"
                 if isinstance(row["chain_match"], int) and row["chain_miners"] else "-")
        if row.get("chain_incentive_normalized"):
            match += " *"
        body_rows.append(
            "<tr>"
            f"<td class='num'>{position}</td>"
            f"<td><a href='netuid-{_esc(netuid)}.html'>Subnet {_esc(netuid)}</a></td>"
            f"<td><span class='pill {_RISK_PILL[row['risk']]}' title='risk score {row['risk_score']:.2f}'>{_esc(_RISK_LABEL[row['risk']])}</span></td>"
            f"<td class='num'>{_pct(row['whale_share'])}</td>"
            f"<td class='num'>{_pct(row['top_miner_share'])}</td>"
            f"<td class='num opt'>{row['hhi']:.3f}</td>"
            f"<td class='num opt'>{row['copy_pairs']}</td>"
            f"<td class='num opt'>{_esc(match)}</td>"
            "</tr>"
        )
    table = (
        "<div class='table-wrap'><table class='rank'><thead><tr>"
        "<th class='num'>#</th><th>Subnet</th><th>Risk</th>"
        "<th class='num'><span class='full'>Top validator stake</span>"
        "<span class='short'>Validator</span></th>"
        "<th class='num'><span class='full'>Top miner</span>"
        "<span class='short'>Miner</span></th>"
        "<th class='num opt'>HHI</th><th class='num opt'>Copy pairs</th>"
        "<th class='num opt'>Chain match</th>"
        f"</tr></thead><tbody>{''.join(body_rows)}</tbody></table></div>"
    )
    skipped_html = ""
    if skipped:
        items = "".join(
            f"<li>Subnet {_esc(item.get('netuid'))}: {_esc(item.get('reason'))}</li>"
            for item in skipped if isinstance(item, dict)
        )
        skipped_html = (
            f"<details><summary>{len(skipped)} subnet(s) not scored, and why</summary>"
            f"<ul class='checks'>{items}</ul></details>"
        )
    body = (
        "<h1>Every live subnet, ranked by risk</h1>"
        f"<p class='sub'>Daily scan{_esc(block_note)}, riskiest first. Risk is the average of top validator stake, incentive concentration (HHI) and the share of validator pairs that look copied: high from 0.75, medium from 0.45. Each subnet page explains which factor drives its score, what to fix, and offers a README badge. "
        "Pick a subnet for details.</p>"
        + headline + summary + "<h2>Ranking</h2>" + table
        + (
            "<p class='sub'>* Chain incentive did not total 100% on "
            f"{len(normalized_rows)} subnet(s), so it was normalized "
            "before comparison. Each subnet page records its raw total.</p>"
            if normalized_rows else ""
        )
        + skipped_html
    )
    return _index_page(body)
