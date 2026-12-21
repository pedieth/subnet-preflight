# Subnet Preflight pitch

Track: Developer Tools and Infrastructure, 2026 Bittensor Global Hackathon.

## Problem

A subnet developer finds out whether their incentive design works after registration, after an epoch, and after real stake has moved. The failure modes are known in advance: a validator copying another validator's weights, miners earning zero because consensus clipped them out, one staker quietly controlling the outcome, and production code pointed at a public endpoint that is slow, syncing, or rate limited. Existing tools mostly report these after the fact. None of the health dashboards gives a developer a deterministic test they can run in CI before launch.

## What we built

One zero dependency Python tool with one contract: exit 0 pass, 1 warn, 2 fail.

- Simulate: stake weighted consensus, kappa clipping, incentive normalization, copy flags, dead miner and whale warnings, HHI and Gini concentration.
- Stress: the strongest check. One command builds whale, dead miner, and copycat variants of a scenario automatically and reports each miner incentive delta against the baseline, so a developer sees whether the setup survives the three classic failure modes before launch, not after.
- Probe: live block, peers, sync state, runtime version, and latency for the four public Subtensor endpoints.
- Snapshot and diff: payload fingerprints per netuid so epoch to epoch change is a diff, not a guess.
- Gate: probe plus simulation against configurable thresholds, failing closed when given nothing.
- Watch: stalled block height detection for scheduled monitoring.
- From chain: one command builds a scenario from live stake, weights, and bonds, decoded from SCALE with the standard library only. On netuid 1 that surfaced 36 near identical validator pairs the same day.
- Dividends and copy profit: multi epoch EMA bonds answer whether copying a validator actually pays.
- Compare: old against new scoring, miner winners and losers, posted as a pull request comment by the Action.
- Pages dashboard: a daily scan of every live subnet, ranked by risk, with one page of stress charts per subnet. On 16 December 2026 it scored 135 subnets and matched on-chain incentive exactly on 103.
- Backtest: replays a subnet over past blocks from the archive endpoint, so a developer sees how the verdict moved over the last week, not only today.

Verified live on 16 December 2026 against the finney endpoint at block 9734603 and rising, 134 peers, runtime spec 507. 166 tests pass, including invariant fuzzing over 300 seeded scenarios, 200 kappa sweeps, and 120 bond scenarios, and CI tests the GitHub Action itself.

## Who it serves and how it spreads

Subnet owners and validator operators are the first users; every subnet template that ships a scenario file and a gate step in CI makes the tool part of the default workflow. Distribution is the open source repo, a one minute judge quick start with nothing to install, and example scenarios that double as documentation. A composite GitHub Action already wraps the gate for CI, one line: uses pedieth/subnet-preflight at v0.2.0 with a scenario path. The natural next step after the hackathon is alert webhooks for watch mode. The tool stays free and read only; the value is adoption inside subnet development workflows, and support or hosted monitoring can follow if teams ask for it.

## Why it fits the judging criteria

Practical utility and developer experience carry the most weight in this track. Preflight runs in under a minute with no account, no wallet, and no install, works offline for simulation and tests, and speaks the language developers already gate on: exit codes and JSON. It interoperates by reading only public RPC, so it composes with the official SDK instead of competing with it.
