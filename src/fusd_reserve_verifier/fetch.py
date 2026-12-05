"""Fetch and parse the live fUSD dashboard from freedomdollar.com.

The dashboard is server-rendered HTML, so the numbers are present in the
raw page. This module fetches the page, strips it to text, and extracts
the dashboard fields with tolerant regular expressions. If the layout
changes, parsing fails loudly with the missing field names instead of
returning stale numbers.

Adapted from fUSD Watch v0.1.0 (same stack, same parser behaviour) so the
two tools read the dashboard identically; the verifier adds the on-chain
legs on top. The dashboard side is only one half of the comparison here:
every dashboard figure is checked against a chain figure in compare.py.
"""

import datetime
import html
import json
import re
import urllib.error
import urllib.request

__all__ = [
    "FUSD_ASSET_ID",
    "FUSD_DECIMALS",
    "SOURCES",
    "USER_AGENT",
    "VERIFY_RESERVES_URL",
    "ZANO_DECIMALS",
    "coingecko_zano_price",
    "fetch_html",
    "fetch_snapshot",
    "freedomswap_rates",
    "html_to_text",
    "parse_amount",
    "parse_dashboard",
    "snapshot_from_source",
]

FUSD_ASSET_ID = "86143388bd056a8f0bab669f78f14873fac8e2dd8d57898cdb725a2d5e2e4f8f"
FUSD_DECIMALS = 4
ZANO_DECIMALS = 12

SOURCES = [
    "https://www.freedomdollar.com/en/how-it-works",
    "https://www.freedomdollar.com/",
]

VERIFY_RESERVES_URL = "https://www.freedomdollar.com/en/verify-reserves"

USER_AGENT = "fUSD-Reserve-Verifier/0.1.0 (community verification tool; +https://www.freedomdollar.com)"


def utcnow_iso():
    """Current UTC time as an ISO-8601 string with a Z suffix."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_amount(text):
    """Parse '5,601,070.82' or '5.9M' into a float.

    Returns:
        A (value, precise) tuple. Values with an M/K suffix are rounded
        on the dashboard, so precise is False for them.
    """
    text = text.strip().replace(",", "")
    if text.endswith(("M", "m")):
        return float(text[:-1]) * 1_000_000, False
    if text.endswith(("K", "k")):
        return float(text[:-1]) * 1_000, False
    return float(text), True


def fetch_html(url, timeout=30):
    """Fetch a page and return (body, http_status)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace"), resp.status


def html_to_text(page):
    """Strip HTML to plain text, keeping labelled numbers next to labels."""
    page = re.sub(r"(?i)<(br|/p|/div|/li|/tr|/h\d)[^>]*>", "\n", page)
    page = re.sub(r"(?i)<script[^>]*>.*?</script>", " ", page, flags=re.S)
    page = re.sub(r"(?i)<style[^>]*>.*?</style>", " ", page, flags=re.S)
    page = re.sub(r"<[^>]+>", " ", page)
    page = html.unescape(page)
    page = re.sub(r"[ \t]+", " ", page)
    page = re.sub(r"\n\s*\n+", "\n", page)
    return page


def parse_dashboard(text):
    """Extract dashboard fields from page text.

    Args:
        text: Plain text of the dashboard page (see html_to_text).

    Returns:
        A dict with coverage_displayed, reserves_usd, reserves_zano,
        zano_price_usd, and whichever of circulating, minted, fusd_held,
        and dashboard_updated could be found.

    Raises:
        ValueError: If any required field is missing from the page.
    """
    flat = re.sub(r"\s+", " ", text)
    out = {}

    m = re.search(r"COVERAGE RATIO\s*([0-9]+(?:\.[0-9]+)?)\s*x", flat, re.I)
    if m:
        out["coverage_displayed"] = float(m.group(1))

    updated = re.compile(
        r"Last updated:\s*([0-9]{1,2}/[0-9]{1,2}/[0-9]{4},"
        r"\s*[0-9]{1,2}:[0-9]{2}:[0-9]{2}\s*[AP]M)",
        re.I,
    )
    m = updated.search(flat)
    if m:
        out["dashboard_updated"] = m.group(1)

    # Public reserves: "$5,601,070.82 $3.649 x 1,534,960.49 ZANO"
    m = re.search(
        r"\$\s*([0-9][0-9,]*\.[0-9]{2})\s*\$\s*([0-9]+(?:\.[0-9]+)?)"
        r"\s*[xX\u00d7]\s*([0-9][0-9,]*\.[0-9]{2})\s*ZANO",
        flat,
    )
    if m:
        out["reserves_usd"] = float(m.group(1).replace(",", ""))
        out["zano_price_usd"] = float(m.group(2))
        out["reserves_zano"] = float(m.group(3).replace(",", ""))

    m = re.search(r"([0-9][0-9,]*)\s*fUSD held", flat, re.I)
    if m:
        out["fusd_held"] = float(m.group(1).replace(",", ""))

    m = re.search(r"CIRCULATING TOKENS[.,]?\s*([0-9][0-9,]*\.?[0-9]*\s*[MK]?)", flat, re.I)
    if not m:
        m = re.search(r"ISSUED fUSD Tokens\s*([0-9][0-9,]*\.?[0-9]*\s*[MK]?)\s*fUSD", flat, re.I)
    if m:
        value, precise = parse_amount(m.group(1))
        out["circulating"] = value
        out["circulating_precise"] = precise

    m = re.search(r"MINTED TOKENS[.,]?\s*([0-9][0-9,]*\.?[0-9]*\s*[MK]?)", flat, re.I)
    if m:
        value, precise = parse_amount(m.group(1))
        out["minted"] = value
        out["minted_precise"] = precise

    missing = [
        k
        for k in ("coverage_displayed", "reserves_usd", "reserves_zano", "zano_price_usd")
        if k not in out
    ]
    if missing:
        raise ValueError("dashboard fields missing from page: " + ", ".join(missing))
    return out


def snapshot_from_source(url, debug_html=None):
    """Fetch one dashboard URL and return a derived snapshot dict."""
    from fusd_reserve_verifier.snapshot import derive

    page, status = fetch_html(url)
    if debug_html:
        with open(debug_html, "w", encoding="utf-8") as fh:
            fh.write(page)
    data = parse_dashboard(html_to_text(page))
    snap = {
        "tool": "fUSD Reserve Verifier",
        "tool_version": "0.1.0",
        "fetched_utc": utcnow_iso(),
        "source_url": url,
        "http_status": status,
    }
    snap.update(data)
    return derive(snap)


def fetch_snapshot(source_url=None, debug_html=None):
    """Try each dashboard source in order; return the first good snapshot.

    Raises:
        RuntimeError: If every source fails, with each error listed.
    """
    urls = [source_url] if source_url else SOURCES
    errors = []
    for url in urls:
        try:
            return snapshot_from_source(url, debug_html=debug_html)
        except (urllib.error.URLError, ValueError, TimeoutError) as exc:
            errors.append("%s: %s" % (url, exc))
    raise RuntimeError("all dashboard sources failed:\n" + "\n".join(errors))


def freedomswap_rates(timeout=30):
    """Fetch the Freedom Swap public rates (no auth needed).

    Returns the payload dict, which includes zanoPrice (ZANO/USD),
    buy/sell (fUSD vs USD, the peg), zanoBestAsk/Bid, and the
    emergencyStop flag. This API does NOT publish circulating supply,
    minted supply, reserves, or the coverage ratio, so it cannot
    replace the dashboard; it is a peg and price cross-check only.
    """
    url = "https://freedomswap.com/api/rates"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["payload"]


def coingecko_zano_price(timeout=30):
    """Fetch the current ZANO/USD price from the public CoinGecko API.

    Used only as a cross-check for the dashboard price. No API key needed.
    """
    url = "https://api.coingecko.com/api/v3/simple/price?ids=zano&vs_currencies=usd"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return float(data["zano"]["usd"])
