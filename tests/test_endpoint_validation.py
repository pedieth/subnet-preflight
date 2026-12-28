"""Endpoint names and URLs are validated before any request.

Before this fix a typo such as --endpoint finey crashed with a Python
traceback (ValueError: unknown url type), and a file: URL was opened as a
local file. Both are now a named error with exit code 2.
"""

import contextlib
import io
import unittest

from preflight import cli
from preflight.rpc import ENDPOINTS, RpcError, UrllibTransport, resolve_endpoint


class EndpointValidation(unittest.TestCase):
    def test_known_names_and_http_urls_resolve(self):
        for name, url in ENDPOINTS.items():
            self.assertEqual(resolve_endpoint(name), url)
        self.assertEqual(resolve_endpoint("http://127.0.0.1:9944"), "http://127.0.0.1:9944")
        self.assertEqual(resolve_endpoint("https://example.org"), "https://example.org")

    def test_bad_endpoints_are_named_errors(self):
        for bad in ("finey", "bogus", "", "file:///etc/hostname",
                    "wss://entrypoint-finney.opentensor.ai:443", "http://", None):
            with self.assertRaises(RpcError):
                resolve_endpoint(bad)

    def test_transport_refuses_non_http(self):
        with self.assertRaises(RpcError):
            UrllibTransport().post("file:///etc/hostname", {}, 1)

    def test_cli_typo_exits_2_without_traceback(self):
        for argv in (["snapshot", "--endpoint", "finey", "--netuids", "1"],
                     ["watch", "--endpoint", "finey", "--polls", "2", "--interval", "0"],
                     ["backtest", "--endpoint", "finey", "--netuid", "1", "--points", "2"],
                     ["scenario", "--from-chain", "--endpoint", "finey", "--netuid", "1"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("unknown endpoint", err.getvalue())

    def test_probe_typo_is_reported_as_failure(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["probe", "--endpoint", "file:///etc/hostname"])
        self.assertEqual(code, 2)
        self.assertIn("unknown endpoint", out.getvalue())


if __name__ == "__main__":
    unittest.main()
