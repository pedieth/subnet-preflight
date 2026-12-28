"""Read-only JSON-RPC client for public Subtensor endpoints.

Zero dependencies, no wallet, no keys, no transactions. Only the three
read methods a preflight probe needs, plus the subnetInfo payload fetch
used for snapshots. Every failure raises RpcError with the method named,
so a CI log says what broke instead of printing a stack trace.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

ENDPOINTS = {
    "finney": "https://entrypoint-finney.opentensor.ai:443",
    "lite": "https://lite.chain.opentensor.ai:443",
    "archive": "https://archive.chain.opentensor.ai:443",
    "test": "https://test.finney.opentensor.ai:443",
}


class RpcError(RuntimeError):
    pass


def resolve_endpoint(name):
    """Map an endpoint name to its URL, or accept an http(s) URL.

    Anything else (a typo such as "finey", a file: path, a ws: URL that
    urllib cannot post to) is a named RpcError, never a traceback and
    never a read of a local file.
    """
    url = ENDPOINTS.get(name, name)
    if not isinstance(url, str):
        raise RpcError(f"endpoint must be a name or URL, got {name!r}")
    _require_http(url, name)
    return url


def _require_http(url, name=None):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        known = ", ".join(ENDPOINTS)
        raise RpcError(
            f"unknown endpoint {name if name is not None else url!r}: "
            f"use one of {known}, or an http(s) URL"
        )


class UrllibTransport:
    def post(self, url, payload, timeout):
        _require_http(url)
        request = urllib.request.Request(  # noqa: S310
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            # Scheme is checked above: only http(s) reaches urlopen.
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
                return response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RpcError(f"cannot reach {url}: {exc}") from exc


def call(url, method, params=None, transport=None, timeout=20):
    transport = transport or UrllibTransport()
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
    started = time.monotonic()
    try:
        raw = transport.post(url, payload, timeout)
    except (RpcError, TimeoutError, OSError):
        # One retry for a transient timeout or dropped connection, so a
        # single network blip does not fail a CI gate. A second failure
        # propagates. JSON-RPC error replies are deterministic and are
        # never retried; they are handled below, not here.
        raw = transport.post(url, payload, timeout)
    latency_ms = (time.monotonic() - started) * 1000
    try:
        reply = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise RpcError(f"{method} returned non-JSON from {url}") from exc
    if not isinstance(reply, dict):
        raise RpcError(f"{method} returned a non-object reply from {url}")
    if "error" in reply:
        error = reply["error"]
        message = error.get("message", error) if isinstance(error, dict) else error
        raise RpcError(f"{method} failed: {message}")
    if "result" not in reply:
        raise RpcError(f"{method} returned no result from {url}")
    return reply["result"], latency_ms


def parse_header(header):
    if not isinstance(header, dict) or "number" not in header:
        raise RpcError("chain_getHeader result has no block number")
    try:
        return int(header["number"], 16)
    except (ValueError, TypeError) as exc:
        raise RpcError(f"block number is not hex: {header['number']!r}") from exc


def probe_endpoint(url, transport=None, timeout=20):
    header, header_ms = call(url, "chain_getHeader", transport=transport, timeout=timeout)
    health, health_ms = call(url, "system_health", transport=transport, timeout=timeout)
    runtime, runtime_ms = call(
        url, "state_getRuntimeVersion", transport=transport, timeout=timeout
    )
    if not isinstance(health, dict):
        raise RpcError("system_health result is not an object")
    if not isinstance(runtime, dict):
        raise RpcError("state_getRuntimeVersion result is not an object")
    return {
        "endpoint": url,
        "block": parse_header(header),
        "peers": health.get("peers"),
        "syncing": bool(health.get("isSyncing")),
        "spec_name": runtime.get("specName"),
        "spec_version": runtime.get("specVersion"),
        "latency_ms": round(max(header_ms, health_ms, runtime_ms), 1),
        "method_latency_ms": {
            "chain_getHeader": round(header_ms, 1),
            "system_health": round(health_ms, 1),
            "state_getRuntimeVersion": round(runtime_ms, 1),
        },
    }


def fetch_subnet_payload(url, netuid, transport=None, timeout=30):
    """Raw SCALE bytes of subnetInfo_getSubnetInfo as a list of ints.

    The payload is fingerprinted, not decoded: decoding needs the full
    runtime metadata, and a change detector does not. Identity strings
    inside the payload are extracted separately for human labels.
    """
    result, _ = call(
        url, "subnetInfo_getSubnetInfo", [netuid], transport=transport, timeout=timeout
    )
    if result is None:
        raise RpcError(f"netuid {netuid} does not exist on {url}")
    if not isinstance(result, list) or not all(
        isinstance(b, int) and 0 <= b <= 255 for b in result
    ):
        raise RpcError(f"subnetInfo_getSubnetInfo for netuid {netuid} is not bytes")
    return result
