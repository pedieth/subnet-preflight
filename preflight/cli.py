"""Command line interface.

Commands:
  probe     live read-only check of one or all public endpoints
  snapshot  fingerprint subnetInfo payloads for chosen netuids
  diff      compare two snapshot files
  simulate  run a validator/miner scenario through the incentive model
  gate      probe plus simulate, verdict as exit code 0/1/2 for CI
  watch     poll an endpoint and flag a stalled block height
  stress    whale, dead miner, and copycat variants with incentive deltas
  scenario  build a scenario file from live chain neurons
  dividends multi-epoch EMA bonds and validator dividend shares
  copy-profit does copying a validator pay, over several epochs
  compare   before and after incentive winners and losers
  pages     static HTML dashboard with stress charts
"""

import argparse
import datetime
import json
import os
import sys
import time

from .bonds import copy_profit, render_dividends_markdown, simulate_epochs
from .chain import ChainDecodeError, fetch_neurons, scenario_from_neurons
from .checks import ConfigError, evaluate, exit_code_for
from .compare import compare_scenarios, render_compare_markdown
from .pages import render_index_html, render_pages_html
from .report import render_html, render_markdown
from .rpc import (
    ENDPOINTS,
    RpcError,
    call,
    fetch_subnet_payload,
    parse_header,
    probe_endpoint,
    resolve_endpoint,
)
from .simulate import ScenarioError, run_scenario
from .snapshot import SnapshotError, diff_snapshots, make_snapshot
from .stress import render_stress_markdown, run_stress


def _load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _emit(data, out):
    text = json.dumps(data, indent=2)
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    else:
        print(text)


def _endpoint_url(name):
    return resolve_endpoint(name)


def cmd_probe(args):
    names = list(ENDPOINTS) if args.endpoint == "all" else [args.endpoint]
    results, failures = [], []
    for name in names:
        try:
            results.append(probe_endpoint(_endpoint_url(name)))
        except RpcError as exc:
            failures.append({"endpoint": name, "error": str(exc)})
    _emit({"probes": results, "failures": failures}, args.out)
    return 2 if failures and not results else 1 if failures else 0


def cmd_snapshot(args):
    url = _endpoint_url(args.endpoint)
    probe = probe_endpoint(url)
    payloads = {}
    for netuid in args.netuids:
        payloads[netuid] = fetch_subnet_payload(url, netuid)
    snapshot = make_snapshot(
        block=probe["block"],
        endpoint=url,
        payloads=payloads,
        captured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )
    _emit(snapshot, args.out)
    return 0


def cmd_diff(args):
    result = diff_snapshots(_load_json(args.before), _load_json(args.after))
    _emit(result, args.out)
    return 1 if result["changed"] or result["added"] or result["removed"] else 0


def cmd_simulate(args):
    result = run_scenario(_load_json(args.scenario))
    _emit(result, args.out)
    return 0


def cmd_gate(args):
    probe = probe_endpoint(_endpoint_url(args.endpoint)) if args.endpoint else None
    simulation = run_scenario(_load_json(args.scenario)) if args.scenario else None
    config = _load_json(args.config) if args.config else {}
    gate = evaluate(
        probe=probe,
        simulation=simulation,
        config=config,
        require_scenario=args.require_scenario,
    )
    if args.html:
        with open(args.html, "w", encoding="utf-8") as handle:
            handle.write(render_html(probe, simulation, gate))
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_markdown(probe, simulation, gate))
    _emit({"probe": probe, "simulation": simulation, "gate": gate}, args.out)
    return exit_code_for(gate)


def cmd_scenario(args):
    if not args.from_chain:
        print("error: scenario needs --from-chain", file=sys.stderr)
        return 2
    url = _endpoint_url(args.endpoint)
    if not url.startswith(("https://", "http://")):
        print(f"error: endpoint must be a name or http(s) URL, got {args.endpoint!r}",
              file=sys.stderr)
        return 2
    if not isinstance(args.netuid, int) or not 0 <= args.netuid <= 65535:
        print("error: netuid must be an integer between 0 and 65535", file=sys.stderr)
        return 2
    header, _ = call(url, "chain_getHeader")
    neurons = fetch_neurons(url, args.netuid)
    scenario = scenario_from_neurons(
        neurons,
        netuid=args.netuid,
        block=parse_header(header),
        endpoint=url,
        captured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        kappa=args.kappa,
    )
    _emit(scenario, args.out)
    return 0


def cmd_dividends(args):
    result = simulate_epochs(_load_json(args.scenario), epochs=args.epochs)
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_dividends_markdown(result))
    _emit(result, args.out)
    return 0


def cmd_copy_profit(args):
    result = copy_profit(
        _load_json(args.scenario),
        validator_uid=args.validator,
        source_uid=args.source,
        epochs=args.epochs,
    )
    _emit(result, args.out)
    return 0


def cmd_compare(args):
    result = compare_scenarios(_load_json(args.old), _load_json(args.new))
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_compare_markdown(result))
    _emit(result, args.out)
    return 0


def cmd_pages(args):
    scenarios = [_load_json(path) for path in args.scenario]
    if len(scenarios) == 1:
        page = render_pages_html(scenarios[0], run_stress(scenarios[0]))
        pages = [(args.html, page)]
    else:
        import os
        if not args.html:
            raise ScenarioError("multi-subnet pages need --html for the index path")
        netuids = [(sc.get("source") or {}).get("netuid") if isinstance(sc.get("source"), dict) else None for sc in scenarios]
        if len(set(netuids)) != len(netuids):
            raise ScenarioError("duplicate netuid in multi-subnet pages")
        base = os.path.dirname(args.html)
        skipped = None
        if getattr(args, "skipped", None):
            report = _load_json(args.skipped)
            skipped = report.get("skipped", []) if isinstance(report, dict) else []
            if not isinstance(skipped, list):
                raise ScenarioError("skipped report must hold a skipped list")
        pages = [(args.html, render_index_html(scenarios, skipped))]
        ranked = skipped is not None or len(scenarios) > 6
        rows = {}
        if ranked:
            from .scan import rank
            rows = {row["netuid"]: row for row in rank(scenarios)}
        for scenario in scenarios:
            netuid = (scenario.get("source") or {}).get("netuid", "x")
            row = rows.get(netuid)
            pages.append((os.path.join(base, f"netuid-{netuid}.html"),
                          render_pages_html(scenario, run_stress(scenario), row)))
            if row:
                from .explain import badge_endpoint, badge_svg
                stem = os.path.join(base, "badge", f"netuid-{netuid}")
                pages.append((stem + ".svg", badge_svg(row)))
                pages.append((stem + ".json", json.dumps(badge_endpoint(row))))
    for path, page in pages:
        if path:
            import os
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(page)
        else:
            print(page)
    return 0


def cmd_scan(args):
    import os
    from .scan import ScanError, parse_netuids, rank, scan
    try:
        netuids = parse_netuids(args.netuids)
    except ScanError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    url = _endpoint_url(args.endpoint)
    if not url.startswith(("https://", "http://")):
        print(f"error: endpoint must be a name or http(s) URL, got {args.endpoint!r}",
              file=sys.stderr)
        return 2
    if args.pause < 0:
        print("error: pause must be non-negative", file=sys.stderr)
        return 2
    header, _ = call(url, "chain_getHeader")
    scenarios, skipped = scan(
        url, netuids, block=parse_header(header),
        captured_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        pause=args.pause,
    )
    if not scenarios:
        print("error: no subnet could be scored", file=sys.stderr)
        return 2
    os.makedirs(args.out_dir, exist_ok=True)
    for scenario in scenarios:
        netuid = scenario["source"]["netuid"]
        with open(os.path.join(args.out_dir, f"scenario-{netuid}.json"), "w",
                  encoding="utf-8") as handle:
            json.dump(scenario, handle)
    report = {"scored": len(scenarios), "skipped": skipped, "ranking": rank(scenarios)}
    with open(os.path.join(args.out_dir, "scan.json"), "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(f"scored {len(scenarios)} subnets, skipped {len(skipped)}")
    return 0


def cmd_backtest(args):
    from .backtest import BacktestError, backtest, plan_blocks, render_backtest_markdown
    url = _endpoint_url(args.endpoint)
    if not url.startswith(("https://", "http://")):
        print(f"error: endpoint must be a name or http(s) URL, got {args.endpoint!r}",
              file=sys.stderr)
        return 2
    if not 0 <= args.netuid <= 65535:
        print("error: netuid must be between 0 and 65535", file=sys.stderr)
        return 2
    try:
        if args.head is None:
            header, _ = call(url, "chain_getHeader")
            head = parse_header(header)
        else:
            head = args.head
        blocks = plan_blocks(head, args.points, args.step)
    except BacktestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    rows, skipped = backtest(url, args.netuid, blocks)
    report = {"netuid": args.netuid, "blocks": blocks, "rows": rows, "skipped": skipped}
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    page = render_backtest_markdown(args.netuid, rows, skipped)
    if args.md:
        with open(args.md, "w", encoding="utf-8") as handle:
            handle.write(page)
    if not args.md or args.out is None:
        print(page, end="")
    return 0 if rows else 2


def cmd_stress(args):
    result = run_stress(_load_json(args.scenario))
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_stress_markdown(result))
    _emit(result, args.out)
    return 0


def _polls(value):
    polls = int(value)
    if polls < 2:
        raise argparse.ArgumentTypeError(
            "polls must be at least 2, one poll cannot detect a stall"
        )
    return polls


def _interval(value):
    interval = float(value)
    if interval < 0 or interval != interval or interval in (float("inf"),):
        raise argparse.ArgumentTypeError("interval must be a non-negative number")
    return interval


def cmd_watch(args):
    url = _endpoint_url(args.endpoint)
    last_block = None
    stalls = 0
    for poll in range(args.polls):
        probe = probe_endpoint(url)
        stalled = last_block is not None and probe["block"] <= last_block
        if stalled:
            stalls += 1
        print(
            json.dumps(
                {
                    "poll": poll,
                    "block": probe["block"],
                    "peers": probe["peers"],
                    "latency_ms": probe["latency_ms"],
                    "stalled": stalled,
                }
            )
        )
        last_block = probe["block"]
        if poll + 1 < args.polls:
            time.sleep(args.interval)
    return 2 if stalls else 0


def build_parser():
    parser = argparse.ArgumentParser(prog="subnet-preflight")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("probe", help="probe public endpoints (read-only)")
    p.add_argument("--endpoint", default="finney", help="finney, lite, archive, test, all, or a URL")
    p.add_argument("--out")
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("snapshot", help="fingerprint subnet payloads")
    p.add_argument("--endpoint", default="finney")
    p.add_argument("--netuids", type=lambda s: [int(x) for x in s.split(",")], default=[1])
    p.add_argument("--out")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("diff", help="diff two snapshot files")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--out")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("simulate", help="run an incentive scenario")
    p.add_argument("scenario")
    p.add_argument("--out")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("gate", help="CI gate: probe and simulate, exit 0/1/2")
    p.add_argument("--endpoint", default="finney")
    p.add_argument("--scenario")
    p.add_argument("--config")
    p.add_argument("--out")
    p.add_argument("--html")
    p.add_argument("--markdown")
    p.add_argument(
        "--require-scenario",
        action="store_true",
        help="fail instead of warn when no scenario is supplied",
    )
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("stress", help="whale, dead miner, copycat variants")
    p.add_argument("scenario")
    p.add_argument("--out")
    p.add_argument("--markdown")
    p.set_defaults(func=cmd_stress)

    p = sub.add_parser("scenario", help="build a scenario from live chain neurons")
    p.add_argument("--from-chain", action="store_true",
                   help="fetch stake, weights, and bonds from the chain")
    p.add_argument("--netuid", type=int, default=1)
    p.add_argument("--endpoint", default="finney")
    p.add_argument("--kappa", type=float, default=0.5)
    p.add_argument("--out")
    p.set_defaults(func=cmd_scenario)

    p = sub.add_parser("dividends", help="multi-epoch bonds and dividends")
    p.add_argument("scenario")
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--out")
    p.add_argument("--markdown")
    p.set_defaults(func=cmd_dividends)

    p = sub.add_parser("copy-profit", help="does copying a validator pay")
    p.add_argument("scenario")
    p.add_argument("--validator", type=int, required=True)
    p.add_argument("--source", type=int, required=True)
    p.add_argument("--epochs", type=int, default=20)
    p.add_argument("--out")
    p.set_defaults(func=cmd_copy_profit)

    p = sub.add_parser("compare", help="before and after winners and losers")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--out")
    p.add_argument("--markdown")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("pages", help="static HTML dashboard with stress charts")
    p.add_argument("scenario", nargs="+", help="one scenario, or several for a multi-subnet index")
    p.add_argument("--html")
    p.add_argument("--skipped", help="scan.json from the scan command, to list unscored subnets")
    p.set_defaults(func=cmd_pages)

    p = sub.add_parser("scan", help="score every live subnet and rank by risk")
    p.add_argument("--endpoint", default="finney")
    p.add_argument("--netuids", default="1-128", help="range like 1-128 or list like 1,3,8")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--pause", type=float, default=0.5, help="seconds between subnets")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("backtest", help="replay one subnet over past blocks")
    p.add_argument("--endpoint", default="archive")
    p.add_argument("--netuid", type=int, required=True)
    p.add_argument("--points", type=int, default=14, help="how many blocks to score")
    p.add_argument("--step", type=int, default=7200, help="blocks between points (7200 = one day)")
    p.add_argument("--head", type=int, default=None, help="last block (default: chain head)")
    p.add_argument("--out", help="write the JSON report here")
    p.add_argument("--md", help="write the markdown report here")
    p.set_defaults(func=cmd_backtest)

    p = sub.add_parser("watch", help="poll for a stalled block height")
    p.add_argument("--endpoint", default="finney")
    p.add_argument("--polls", type=_polls, default=3)
    p.add_argument("--interval", type=_interval, default=13.0)
    p.set_defaults(func=cmd_watch)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        code = args.func(args)
        # Flush here so a closed pipe surfaces as BrokenPipeError below,
        # not as a traceback during interpreter shutdown.
        sys.stdout.flush()
        return code
    except BrokenPipeError:
        # Output piped into a reader that closed early, such as head.
        # Point stdout at devnull so interpreter shutdown does not print
        # a second traceback, and keep the failing exit code.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 2
    except (
        RpcError,
        ChainDecodeError,
        ScenarioError,
        ConfigError,
        SnapshotError,
        OSError,
        UnicodeDecodeError,
        UnicodeEncodeError,
        json.JSONDecodeError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
