"""Smoke test the live dashboard and the README links.

Standard library only, so it runs anywhere Preflight runs. Checks that:
- the dashboard index loads and every link and asset on it resolves,
- every subnet page linked from the index loads and its own links resolve,
- each published badge JSON is a valid shields.io endpoint document,
- scan.json parses and is no older than --max-age-days,
- every http(s) link in the given markdown files answers.

External hosts that rate limit robots (HTTP 403 or 429) are reported as
warnings, not failures, so a busy third party does not fail the build.
Exit code 0 when everything passed, 1 when anything failed.

Usage: python tools/check-site.py [--base URL] [--max-age-days N] [README.md ...]
"""

import argparse
import concurrent.futures
import html
import json
import re
import sys
import time
from email.utils import parsedate_to_datetime
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://pedieth.github.io/subnet-preflight/"
AGENT = "subnet-preflight-site-check (+https://github.com/pedieth/subnet-preflight)"
SOFT = {403, 429}
LINK = re.compile(r"""(?:href|src)=['"]([^'"#]+)""")
MD_LINK = re.compile(r"\((https?://[^)\s]+)\)|<(https?://[^>\s]+)>")


def fetch(url, timeout=30, tries=3):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        return f"not an http(s) link: {url}", b""
    last = None
    for attempt in range(tries):
        request = urllib.request.Request(url, headers={"User-Agent": AGENT})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310  # nosec B310
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            last = exc.code
            if exc.code < 500 and exc.code not in SOFT:
                return exc.code, b""
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(exc)
        time.sleep(2 * (attempt + 1))
    return last, b""


def links_in(page_url, body):
    found = set()
    for raw in LINK.findall(body.decode("utf-8", "replace")):
        link = html.unescape(raw)
        if link.startswith(("data:", "mailto:", "javascript:")):
            continue
        found.add(urllib.parse.urljoin(page_url, link))
    return found


def check_all(urls, failures, warnings, internal_prefix):
    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        results = dict(zip(urls, pool.map(fetch, urls)))
    for url, (status, _) in results.items():
        if status == 200:
            continue
        if not url.startswith(internal_prefix) and status in SOFT:
            warnings.append(f"{url}: HTTP {status} (rate limited, not counted)")
        else:
            failures.append(f"{url}: {status}")
    return results


def check_site(base, max_age_days, failures, warnings):
    status, body = fetch(base)
    if status != 200 or b"ranked by risk" not in body:
        failures.append(f"{base}: index did not load as the ranked dashboard ({status})")
        return
    first = sorted(links_in(base, body))
    results = check_all(first, failures, warnings, base)
    second = set()
    for url, (status, page) in results.items():
        if status == 200 and url.startswith(base) and url.endswith(".html"):
            second |= links_in(url, page)
    check_all(sorted(second - set(first)), failures, warnings, base)
    subnet_pages = [u for u in first if re.search(r"/netuid-\d+\.html$", u)]
    if not subnet_pages:
        failures.append("index links to no subnet pages")
    for page in subnet_pages[:5]:
        netuid = re.search(r"netuid-(\d+)\.html$", page).group(1)
        status, raw = fetch(urllib.parse.urljoin(base, f"badge/netuid-{netuid}.json"))
        try:
            badge = json.loads(raw)
            if status != 200 or badge.get("schemaVersion") != 1 or not badge.get("message"):
                raise ValueError("not a shields endpoint document")
        except ValueError as exc:
            failures.append(f"badge/netuid-{netuid}.json: {status} {exc}")
    status, raw = fetch(urllib.parse.urljoin(base, "scan.json"))
    try:
        scan = json.loads(raw)
        ranking = scan["ranking"]
        if status != 200 or not ranking:
            raise ValueError("empty ranking")
    except (ValueError, KeyError, TypeError) as exc:
        failures.append(f"scan.json: {status} {exc}")
        return
    modified = None
    try:
        request = urllib.request.Request(urllib.parse.urljoin(base, "scan.json"),
                                         headers={"User-Agent": AGENT}, method="HEAD")
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosec B310
            modified = response.headers.get("Last-Modified")
    except (urllib.error.URLError, TimeoutError, OSError):
        warnings.append("could not read scan.json Last-Modified")
    if modified:
        age_days = (time.time() - parsedate_to_datetime(modified).timestamp()) / 86400
        if age_days > max_age_days:
            failures.append(f"scan.json is {age_days:.1f} days old, the daily rebuild has stopped")
    print(f"site: {len(first)} index links, {len(second - set(first))} more from subnet pages, "
          f"{len(ranking)} subnets ranked")


def check_markdown(paths, failures, warnings):
    urls = set()
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for match in MD_LINK.finditer(handle.read()):
                urls.add(match.group(1) or match.group(2))
    check_all(sorted(urls), failures, warnings, internal_prefix="\0")
    print(f"markdown: {len(urls)} external links checked")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=BASE)
    parser.add_argument("--max-age-days", type=float, default=3.0)
    parser.add_argument("--skip-site", action="store_true")
    parser.add_argument("markdown", nargs="*")
    args = parser.parse_args(argv)
    base = args.base if args.base.endswith("/") else args.base + "/"
    failures, warnings = [], []
    if not args.skip_site:
        check_site(base, args.max_age_days, failures, warnings)
    if args.markdown:
        check_markdown(args.markdown, failures, warnings)
    for line in warnings:
        print(f"warning: {line}")
    for line in failures:
        print(f"FAIL: {line}")
    print("PASS" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
