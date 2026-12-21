"""Decode live subnet neurons from SCALE bytes, standard library only.

The neuronInfo_getNeurons RPC returns Vec<NeuronInfo> as raw SCALE
bytes. The layout decoded here is the frozen NeuronInfo struct from
the subtensor pallet: account ids, compact integers, fixed width
axon and prometheus blocks, then stake, score, weight, and bond
vectors. Only this one type is decoded, so no runtime metadata and no
third party codec are needed.

Every malformed payload raises ChainDecodeError naming the problem.
Counts are checked against remaining bytes before any list is built,
so a hostile or corrupt payload cannot force a huge allocation.
"""

import math

from .rpc import RpcError, call

MAX_NEURONS = 10000
MAX_VECTOR = 100000
U16_MAX = 65535
RAO_PER_ALPHA = 1_000_000_000


class ChainDecodeError(ValueError):
    """Raised when a neuron payload is malformed or unusable."""


def encode_compact(value):
    """SCALE compact encoding, used for fixtures and round trip tests."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ChainDecodeError("compact value must be a non-negative integer")
    if value < 64:
        return bytes([value << 2])
    if value < 16384:
        return ((value << 2) | 1).to_bytes(2, "little")
    if value < 2**30:
        return ((value << 2) | 2).to_bytes(4, "little")
    raw = value.to_bytes((value.bit_length() + 7) // 8, "little")
    if len(raw) < 4:
        raw = raw.ljust(4, b"\x00")
    return bytes([((len(raw) - 4) << 2) | 3]) + raw


class ScaleReader:
    def __init__(self, data):
        if isinstance(data, (list, tuple)):
            if not all(isinstance(b, int) and not isinstance(b, bool) and 0 <= b <= 255 for b in data):
                raise ChainDecodeError("payload bytes must be integers in 0..255")
            data = bytes(data)
        if not isinstance(data, (bytes, bytearray)):
            raise ChainDecodeError("payload must be bytes")
        self.data = bytes(data)
        self.pos = 0

    @property
    def remaining(self):
        return len(self.data) - self.pos

    def take(self, count, what="bytes"):
        if count < 0 or self.remaining < count:
            raise ChainDecodeError(
                f"payload truncated reading {what}: need {count}, have {self.remaining}"
            )
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def fixed(self, width, what="integer"):
        return int.from_bytes(self.take(width, what), "little")

    def boolean(self, what="bool"):
        value = self.take(1, what)[0]
        if value not in (0, 1):
            raise ChainDecodeError(f"{what} must be 0 or 1, got {value}")
        return bool(value)

    def compact(self, what="compact integer"):
        first = self.take(1, what)[0]
        mode = first & 0b11
        if mode == 0:
            return first >> 2
        if mode == 1:
            value = ((self.take(1, what)[0] << 8) | first) >> 2
            if value < 64:
                raise ChainDecodeError(f"{what} uses a non-canonical compact encoding")
            return value
        if mode == 2:
            value = int.from_bytes(bytes([first]) + self.take(3, what), "little") >> 2
            if value < 16384:
                raise ChainDecodeError(f"{what} uses a non-canonical compact encoding")
            return value
        width = (first >> 2) + 4
        if width > 32:
            raise ChainDecodeError(f"{what} compact width {width} is implausible")
        raw = self.take(width, what)
        if raw[-1] == 0:
            raise ChainDecodeError(f"{what} uses a non-canonical compact encoding")
        value = int.from_bytes(raw, "little")
        if value < 2**30:
            raise ChainDecodeError(f"{what} uses a non-canonical compact encoding")
        return value

    def vec_len(self, what, max_items=MAX_VECTOR, min_item_bytes=1):
        count = self.compact(f"{what} length")
        if count > max_items:
            raise ChainDecodeError(f"{what} length {count} exceeds limit {max_items}")
        if count * min_item_bytes > self.remaining:
            raise ChainDecodeError(
                f"{what} length {count} cannot fit in {self.remaining} remaining bytes"
            )
        return count

    def finish(self):
        if self.remaining:
            raise ChainDecodeError(f"payload has {self.remaining} trailing byte(s)")


def _pairs(reader, what):
    pairs = []
    seen = set()
    for _ in range(reader.vec_len(what, min_item_bytes=2)):
        uid = reader.compact(f"{what} uid")
        value = reader.compact(f"{what} value")
        if uid > U16_MAX:
            raise ChainDecodeError(f"{what} uid {uid} exceeds u16")
        if value > U16_MAX:
            raise ChainDecodeError(f"{what} value {value} exceeds u16")
        if uid in seen:
            raise ChainDecodeError(f"{what} uid {uid} is duplicated")
        seen.add(uid)
        pairs.append((uid, value))
    return pairs


def _neuron(reader):
    hotkey = reader.take(32, "hotkey").hex()
    coldkey = reader.take(32, "coldkey").hex()
    uid = reader.compact("uid")
    netuid = reader.compact("netuid")
    if uid > U16_MAX or netuid > U16_MAX:
        raise ChainDecodeError(f"uid {uid} or netuid {netuid} exceeds u16")
    active = reader.boolean("active")
    axon_block = reader.fixed(8, "axon block")
    axon_version = reader.fixed(4, "axon version")
    reader.fixed(16, "axon ip")
    axon_port = reader.fixed(2, "axon port")
    reader.take(4, "axon ip type, protocol, placeholders")
    reader.fixed(8, "prometheus block")
    reader.fixed(4, "prometheus version")
    reader.fixed(16, "prometheus ip")
    reader.fixed(2, "prometheus port")
    reader.take(1, "prometheus ip type")

    stake_entries = []
    for _ in range(reader.vec_len("stake", min_item_bytes=33)):
        owner = reader.take(32, "stake coldkey").hex()
        amount = reader.compact("stake amount")
        if amount > 2**64 - 1:
            raise ChainDecodeError(f"stake amount {amount} exceeds u64")
        stake_entries.append((owner, amount))

    scores = {}
    for field in (
        "rank", "emission", "incentive", "consensus", "trust",
        "validator_trust", "dividends", "last_update",
    ):
        scores[field] = reader.compact(field)
    for field in ("rank", "incentive", "consensus", "trust", "validator_trust", "dividends"):
        if scores[field] > U16_MAX:
            raise ChainDecodeError(f"{field} {scores[field]} exceeds u16")
    for field in ("emission", "last_update"):
        if scores[field] > 2**64 - 1:
            raise ChainDecodeError(f"{field} {scores[field]} exceeds u64")
    validator_permit = reader.boolean("validator_permit")
    weights = _pairs(reader, "weights")
    bonds = _pairs(reader, "bonds")
    pruning_score = reader.compact("pruning_score")
    if pruning_score > U16_MAX:
        raise ChainDecodeError(f"pruning_score {pruning_score} exceeds u16")

    return {
        "hotkey": hotkey,
        "coldkey": coldkey,
        "uid": uid,
        "netuid": netuid,
        "active": active,
        "axon_block": axon_block,
        "axon_version": axon_version,
        "axon_port": axon_port,
        "stake_entries": stake_entries,
        "stake_rao": sum(amount for _, amount in stake_entries),
        **scores,
        "validator_permit": validator_permit,
        "weights": weights,
        "bonds": bonds,
        "pruning_score": pruning_score,
    }


def decode_neurons(payload):
    """Decode Vec<NeuronInfo> SCALE bytes into neuron dicts."""
    reader = ScaleReader(payload)
    count = reader.vec_len("neurons", max_items=MAX_NEURONS, min_item_bytes=100)
    neurons = [_neuron(reader) for _ in range(count)]
    reader.finish()
    uids = [n["uid"] for n in neurons]
    if len(set(uids)) != len(uids):
        raise ChainDecodeError("neuron uids are duplicated")
    return neurons


def fetch_neurons(url, netuid, transport=None, timeout=60, at=None):
    """Fetch and decode all neurons of one subnet, read only.

    at is an optional block hash (0x + 64 hex) to read historic state,
    which needs an archive endpoint.
    """
    if not isinstance(netuid, int) or isinstance(netuid, bool) or not 0 <= netuid <= U16_MAX:
        raise ChainDecodeError("netuid must be an integer between 0 and 65535")
    params = [netuid]
    if at is not None:
        if not (isinstance(at, str) and len(at) == 66 and at.startswith("0x")
                and all(c in "0123456789abcdefABCDEF" for c in at[2:])):
            raise ChainDecodeError("block hash must be 0x followed by 64 hex digits")
        params.append(at)
    result, _ = call(
        url, "neuronInfo_getNeurons", params, transport=transport, timeout=timeout
    )
    if result is None:
        raise RpcError(f"netuid {netuid} does not exist on {url}")
    neurons = decode_neurons(result)
    if not neurons:
        raise ChainDecodeError(f"netuid {netuid} returned no neurons")
    return neurons


def scenario_from_neurons(neurons, netuid, block, endpoint, captured_at, kappa=0.5):
    """Build a runnable scenario from decoded chain neurons.

    Miners are every neuron uid, because weights can target any uid.
    Validators are permit holders with stake; their weight vectors are
    aligned with the miner list and scaled from u16 chain weights.
    Initial EMA bonds come from chain bonds, rescaled per miner to
    column shares: stored u16 bonds are not column normalized, and the
    simulator invariant is that bonds on one miner sum to at most one.
    Relative bond strength between validators is preserved, and a
    negligible bond stays negligible: columns are only scaled down
    when they exceed one, never inflated up to one.
    """
    try:
        kappa_ok = (
            isinstance(kappa, (int, float))
            and not isinstance(kappa, bool)
            and math.isfinite(kappa)
            and 0.0 <= kappa <= 1.0
        )
    except OverflowError:
        kappa_ok = False
    if not kappa_ok:
        raise ChainDecodeError("kappa must be a number between 0 and 1")
    if not neurons:
        raise ChainDecodeError("no neurons to build a scenario from")
    for neuron in neurons:
        if neuron["netuid"] != netuid:
            raise ChainDecodeError(
                f"neuron {neuron['uid']} is on netuid {neuron['netuid']}, not {netuid}"
            )
    required = {
        "uid", "netuid", "hotkey", "active", "validator_permit",
        "stake_rao", "weights", "bonds", "dividends", "incentive", "emission",
    }
    for neuron in neurons:
        if not isinstance(neuron, dict) or not required <= set(neuron):
            raise ChainDecodeError("neuron entries must come from decode_neurons")
    if len({n["uid"] for n in neurons}) != len(neurons):
        raise ChainDecodeError("neuron uids are duplicated")
    ordered = sorted(neurons, key=lambda n: n["uid"])
    miner_uids = [n["uid"] for n in ordered]
    miner_index = {uid: j for j, uid in enumerate(miner_uids)}

    validators = []
    silent = 0
    for neuron in ordered:
        if not neuron["validator_permit"] or neuron["stake_rao"] <= 0:
            continue
        if not any(weight > 0 for _, weight in neuron["weights"]):
            # A permit holder that sets no weights goes stale on chain,
            # and Yuma masks inactive stake out of consensus. Keeping its
            # stake here would let a silent whale zero every miner.
            silent += 1
            continue
        weights = [0.0] * len(miner_uids)
        for target, weight in neuron["weights"]:
            if target in miner_index:
                weights[miner_index[target]] = weight / U16_MAX
        bonds = [
            [target, bond / U16_MAX]
            for target, bond in neuron["bonds"]
            if target in miner_index and bond > 0
        ]
        validators.append({
            "uid": neuron["uid"],
            "stake": neuron["stake_rao"] / RAO_PER_ALPHA,
            "weights": weights,
            "bonds": bonds,
            "hotkey": neuron["hotkey"],
            "chain_dividends": neuron["dividends"] / U16_MAX,
        })
    if not validators:
        if silent:
            raise ChainDecodeError(f"netuid {netuid} validators set no weights")
        raise ChainDecodeError(
            f"netuid {netuid} has no validator permit holder with stake"
        )
    column_totals = {}
    for validator in validators:
        for target, bond in validator["bonds"]:
            column_totals[target] = column_totals.get(target, 0.0) + bond
    for validator in validators:
        validator["bonds"] = [
            [target, bond / max(1.0, column_totals[target])]
            for target, bond in validator["bonds"]
            if column_totals.get(target, 0) > 0
        ]
    if not any(any(v["weights"]) for v in validators):
        raise ChainDecodeError(f"netuid {netuid} validators set no weights")

    return {
        "name": f"netuid {netuid} live at block {block}",
        "kappa": kappa,
        "source": {
            "kind": "chain",
            "netuid": netuid,
            "block": block,
            "endpoint": endpoint,
            "captured_at": captured_at,
            "neurons": len(ordered),
            "validators": len(validators),
            "silent_validators": silent,
            "chain_incentive_total": sum(
                neuron["incentive"] / U16_MAX for neuron in ordered
            ),
        },
        "miners": [
            {
                "uid": n["uid"],
                "hotkey": n["hotkey"],
                "active": n["active"],
                "validator_permit": n["validator_permit"],
                "chain_incentive": n["incentive"] / U16_MAX,
                "chain_emission_rao": n["emission"],
            }
            for n in ordered
        ],
        "validators": validators,
    }
