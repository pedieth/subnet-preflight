<p align="center"><img src="logo.png" width="120" alt="Subnet Preflight logo"></p>

# Subnet Preflight

[![CI](https://github.com/pedieth/subnet-preflight/actions/workflows/ci.yml/badge.svg)](https://github.com/pedieth/subnet-preflight/actions/workflows/ci.yml)
[![Pages](https://github.com/pedieth/subnet-preflight/actions/workflows/pages.yml/badge.svg)](https://pedieth.github.io/subnet-preflight/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue.svg)
![zero dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)


Testing and monitoring for Bittensor subnet developers, built for the 2026 Bittensor Global Hackathon, Developer Tools and Infrastructure track.

Most subnet tooling shows you what already happened on chain. Preflight answers the earlier question: will this validator and miner setup behave before you spend registration cost and an epoch finding out. It simulates incentive outcomes from a scenario file, probes the public Subtensor endpoints your code depends on, fingerprints subnet state so changes between epochs are visible, and folds all of it into one CI gate with exit codes.

Read only by design. No wallet, no keys, no transactions, no API key, no third party service. Python 3.10 or newer and the standard library are the whole dependency list.

[![Subnet Preflight dashboard](dashboard.png)](https://pedieth.github.io/subnet-preflight/)

**[Live dashboard](https://pedieth.github.io/subnet-preflight/)** · **[Demo video](https://youtu.be/tiJSDIcN_F4)** · **[GitHub Marketplace](https://github.com/marketplace/actions/subnet-preflight-gate)**

## Judge quick start

Under one minute, no account, nothing to install:

```bash
git clone https://github.com/pedieth/subnet-preflight
cd subnet-preflight
python3 -m unittest discover -s tests
python3 -m preflight scenario --from-chain --netuid 1 --out live.json
python3 -m preflight simulate live.json
python3 -m preflight stress live.json
python3 -m preflight dividends live.json --epochs 20
python3 -m preflight compare examples/scenario-healthy.json examples/scenario-copycat.json
python3 -m preflight pages live.json --html site/index.html
python3 -m preflight scan --netuids 1-8 --out-dir scan
python3 -m preflight backtest --netuid 1 --points 7
python3 -m preflight probe --endpoint finney
python3 -m preflight gate --endpoint finney --scenario examples/scenario-healthy.json --html report.html
```

The gate prints JSON and exits 0 for pass, 1 for warn, 2 for fail. Open `report.html` for the human version. Reset is deleting `report.html`; there is no other state. If the public endpoint is unreachable during judging, the simulate command and the full test suite still run offline, and `examples/gate-live.json` holds a captured live gate run from 16 December 2026 at block 9734605.

## What each command does

- `probe` checks one or all public endpoints (finney, lite, archive, test): block height, peer count, sync state, runtime spec version, and per method latency. Endpoint choice is a real failure mode for subnet code, and the public endpoints publish no latency or rate limit promise.
- `simulate` runs a scenario of validators, stake, and weight vectors through stake weighted consensus, kappa clipping, and incentive normalization. Validator weights are normalized to sum to one first, as on chain, and higher kappa demands more stake agreement, so consensus only falls as kappa rises. It flags near identical validator weight vectors, dead miners earning zero, and single validator stake dominance, and reports incentive concentration as HHI and Gini.
- `snapshot` fingerprints the raw subnetInfo payload for chosen netuids at the current block. `diff` compares two snapshots and reports which subnets changed, appeared, or vanished, with byte size deltas.
- `gate` combines a live probe and a simulation into pass, warn, or fail checks with thresholds from a config file. It fails closed: no inputs is a failure, a probe without a scenario warns instead of passing silently, and `--require-scenario` turns that warning into a failure. Dead miners are one summarized check, and its severity is configurable (`"dead_miner": "pass"`, `"warn"`, or `"fail"`) for live subnets where most uids earn zero by design.
- `stress` runs whale, dead miner, and copycat variants of a scenario automatically and reports each miner incentive delta against the baseline, as JSON or markdown.
- `scenario --from-chain --netuid 1` builds a scenario from live chain data: real stake, weights, and bonds decoded from the SCALE neuron payload with the standard library only. Stress and copy flags then run on a live subnet. On 16 December 2026 netuid 1 had 256 neurons, 11 stake holding validators, and 36 near identical validator pairs. At block 9734742 the simulator matched real chain incentive on subnet 1 with 256/256 agreement: the same 4 earners and the same 252 zero incentive uids.
- `dividends` runs several epochs of EMA bond updates and reports validator dividend shares. `copy-profit` answers whether copying another validator weight vector pays over those epochs, with stake and initial bonds kept.
- `compare` runs an old and a new scenario and reports miner winners and losers, for scoring code changes. The GitHub Action can post that markdown as a pull request comment.
- `pages` renders a static HTML dashboard with verdict tiles, copy clusters, and HTML stress bars before and after each stress variant, one page per subnet. With more than six subnets, or with a scan report, the front page becomes a risk ranking of every subnet. A scheduled workflow rebuilds it daily from a full live scan and deploys it to GitHub Pages.
- `scan` scores every live subnet in one pass, one subnet at a time with a short pause and backoff on rate limits, and writes one scenario per subnet plus a ranking. Subnets it cannot score are listed with the reason, never dropped. The live dashboard is rebuilt from this scan every day, ranked riskiest first. On 16 December 2026 at block 9736242 it scored 135 subnets and the simulator matched on-chain incentive exactly on 103 of them, 32,759 of 33,300 miners overall.
- `backtest` replays one subnet over past blocks from the archive endpoint, scoring each point with the same checks, and reports how the verdict, stake concentration, copy pairs, and chain agreement moved. Over the 7 days to block 9736250 subnet 1 stayed at warn, with the top validator holding 74 to 76 percent of stake and chain agreement at 99.2 to 100 percent.
- `watch` polls an endpoint and flags a block height that stops advancing.

## Risk explained, and a badge for your subnet

Every subnet page on the live dashboard now has a "Why this risk score" card at `netuid-N.html#risk`. It splits the combined risk score into its three parts (top validator stake share, incentive HHI, share of validator pairs that look copied), marks the one that drives the score, and gives the subnet owner a concrete fix with the exact Preflight command to check it, starting from `python -m preflight scenario --from-chain --netuid N`.

The daily scan also publishes a status badge per subnet. Paste this into your subnet README, with your netuid in place of 1:

```markdown
[![Subnet Preflight risk](https://pedieth.github.io/subnet-preflight/badge/netuid-1.svg)](https://pedieth.github.io/subnet-preflight/netuid-1.html#risk)
```

A shields.io endpoint is published beside it at `badge/netuid-N.json` for teams that want shields styling. The card and the badge only read the score; they do not change the ranking, the risk bands, or any gate check.

## Use the gate in your CI

One step in any workflow. The markdown report lands in the Job Summary
and the verdict is the step exit code, so a failing scenario fails the
build:

```yaml
- uses: actions/checkout@v4
- uses: pedieth/subnet-preflight@v0.2.0
  with:
    scenario: examples/scenario-healthy.json
    endpoint: finney
```

`endpoint: ""` skips the live probe and gates on the scenario alone,
which keeps CI green through a transient endpoint outage. The action
exposes `exit-code` and `summary-written` outputs for later steps.
Set `fail-on-warn: "false"` to let a warn verdict pass the step while
the `exit-code` output still reports 1; a fail verdict still fails
the step.

Listed on the [GitHub Marketplace](https://github.com/marketplace/actions/subnet-preflight-gate).

## Why this gap

Dashboards for subnet health already exist, including several entries in this hackathon. What a subnet developer cannot get from a dashboard is a pre-launch test: given these validators and these weights, who earns what, who is copying whom, and does the setup survive a whale or a dead miner. That is the testing framework slot in the track description, and it is where Preflight sits. The probe and snapshot commands cover the monitoring side with the same exit code contract, so one tool runs in CI before deploy and on a schedule after it.

## Honest limits

- The simulator models consensus, clipping, and normalization. It is a test harness for developer decisions, not a byte for byte replica of the chain runtime, and it says so in its own module docs.
- Snapshots fingerprint raw payload bytes. The scenario command decodes the one frozen neuron struct layout it needs, with exact byte consumption checked; a runtime change to that struct would fail loudly as a decode error, not silently misread.
- Chain bonds are rescaled per miner to column shares before simulation, because stored bond values are not column normalized. Relative bond strength is preserved; absolute bond scale is not claimed.
- Dividend epochs hold weights and stake fixed. Real epochs also move stake, weights, and hyperparameters, so cumulative shares are a comparison tool, not a payout forecast. A validator with zero current stake can still show a non-zero dividend share when it holds initial bonds from chain, as validators 30 and 203 did on subnet 1; that is bond ownership in the model, not display rounding, and the share fades as EMA bonds move.
- Copy flags mean near identical weight vectors. Honest validators running similar scoring code converge, so a flag is a prompt to look, not proof of copying.
- A validator permit holder that sets no weights is left out of consensus, as the chain masks stale validators out of active stake. Before this, one silent whale could zero every miner in simulation on subnets such as 51 and 61.
- Zero incentive is not proof a neuron is dead. On subnet 1 on 16 December 2026, 252 of 256 uids earned zero incentive in simulation and exactly the same 252 recorded zero incentive on chain, with only 4 earners; the rest are unused slots and validators, who earn dividends instead. Chain scenarios report this as `chain_comparison`: earner counts, zero-set agreement, and the largest share difference, which stays small because chain incentive comes from the last epoch run while weights are current. Dead miners are reported as one summarized warning and one gate check, with the full uid list as structured data.

## Tests

192 tests, standard library only, including seeded invariant fuzzing over 300 random weight matrices, 200 kappa sweeps, and 120 bond scenarios: incentives stay non-negative and sum to one or zero, clipped weights never exceed consensus, consensus never rises as kappa rises, bond columns never exceed one, and dividend shares stay within one per epoch. Malformed chain payloads, scenarios, and configs fail with named errors, never tracebacks.

```bash
python3 -m unittest discover -s tests
python3 tools/check-text.py README.md PITCH.md DEMO.md
```

Every pull request must pass these checks before it can merge: the tests on Python 3.10, 3.12 and 3.13, an install and console script smoke test, ruff, mypy, actionlint, a coverage floor, bandit, and pip-audit. Every bug fix lands with a regression test. A weekly workflow installs the package fresh, decodes live neurons on mainnet and testnet (testnet gets runtime upgrades first), audits for new vulnerabilities, and checks every dashboard link, badge, and README link. The daily dashboard deploy is smoke tested right after it goes live.

## Layout

- `preflight/` the package: rpc, chain, simulate, bonds, compare, pages, scan, backtest, snapshot, checks, report, stress, cli
- `action.yml` a composite GitHub Action that runs the gate, writes markdown into the Job Summary, and can compare two scenarios and comment on a pull request. CI tests the action itself, gate and compare, with an empty endpoint
- `tests/` unit, CLI, report escaping, and invariant fuzz tests
- `examples/` healthy and copycat scenarios, gate config, captured live snapshot and gate run
- `PITCH.md` the written pitch and go to market summary
- `DEMO.md` the recorded demo script, screen by screen

## License

MIT. See `LICENSE`.
