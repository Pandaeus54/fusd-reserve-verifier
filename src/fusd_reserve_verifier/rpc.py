"""JSON-RPC clients for the on-chain legs: daemon supply and wallet balance.

Supply leg (primary): Zano daemon RPC `get_asset_info` with
params {"asset_id": <fUSD asset id>}. The response carries
result.asset_descriptor.current_supply (atomic units) and decimal_point.
Live-probed 5 Dec 2026: current_supply 120000000000, decimal_point 4,
so minted = 12,000,000 fUSD, exactly the dashboard figure.

Supply leg (fallback only): Zano Explorer REST API `get_asset_supply`.
Probed 5 Dec 2026 it returned {"success": false, "data": "Internal
server error"} (GET) and "Server misconfiguration" (POST), so it is used
only when the daemon fails, and a failure of both legs fails the
verification loudly instead of guessing a number.

Reserve leg (ZANO): wallet RPC `getbalance` on port 11212 (daemon RPC is
11211, wallet RPC is 11212). Returns balance and unlocked_balance in
atomic ZANO (12 decimals) plus a balances[] list per asset. It does NOT
report fUSD: the fUSD leg goes through dump_transfers analysis instead
(see dump.py), because getbalance shows no fUSD row even though the
outputs exist in the wallet database (spike finding, 5 Dec 2026).
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from fusd_reserve_verifier.fetch import FUSD_ASSET_ID, FUSD_DECIMALS, ZANO_DECIMALS

__all__ = [
    "EXPLORER_API_BASE",
    "get_minted",
    "get_minted_daemon",
    "get_minted_explorer",
    "get_zano_balance",
    "json_rpc",
]

EXPLORER_API_BASE = "https://explorer.zano.org/api"


def json_rpc(url, method, params=None, timeout=60):
    """One JSON-RPC 2.0 call. Returns the result object.

    Raises:
        RuntimeError: On an HTTP error, a JSON-RPC error object, or a
            response without a result.
    """
    payload = {"jsonrpc": "2.0", "id": 0, "method": method}
    if params is not None:
        payload["params"] = params
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("JSON-RPC HTTP %s from %s: %s" % (exc.code, url, exc)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("JSON-RPC request to %s failed: %s" % (url, exc)) from exc
    if isinstance(data, dict) and "error" in data and data["error"] is not None:
        err = data["error"]
        raise RuntimeError("JSON-RPC error from %s: %s" % (url, err))
    if not isinstance(data, dict) or "result" not in data:
        raise RuntimeError("JSON-RPC response from %s has no result: %r" % (url, data))
    return data["result"]


def _daemon_rpc_url(daemon_address):
    """Normalise a daemon address to its /json_rpc endpoint."""
    base = daemon_address.rstrip("/")
    if base.endswith("/json_rpc"):
        return base
    return base + "/json_rpc"


def get_minted_daemon(daemon_address, asset_id=FUSD_ASSET_ID, timeout=60):
    """Total minted fUSD from the daemon (primary supply source).

    Returns:
        A dict with minted (float fUSD), supply_atomic (int),
        decimal_point (int), ticker, full_name, and source "daemon".
    """
    url = _daemon_rpc_url(daemon_address)
    result = json_rpc(url, "get_asset_info", {"asset_id": asset_id}, timeout=timeout)
    descriptor = result.get("asset_descriptor") if isinstance(result, dict) else None
    if not isinstance(descriptor, dict) or "current_supply" not in descriptor:
        raise RuntimeError("get_asset_info response has no asset_descriptor.current_supply: %r" % (result,))
    supply_atomic = int(descriptor["current_supply"])
    decimals = int(descriptor.get("decimal_point", FUSD_DECIMALS))
    return {
        "minted": supply_atomic / (10 ** decimals),
        "supply_atomic": supply_atomic,
        "decimal_point": decimals,
        "ticker": descriptor.get("ticker"),
        "full_name": descriptor.get("full_name"),
        "source": "daemon",
        "daemon_address": daemon_address,
    }


def get_minted_explorer(asset_id=FUSD_ASSET_ID, timeout=30):
    """Total minted fUSD from the Explorer REST API (fallback only).

    The Explorer response shape on success is not fully documented, so
    the supply is read defensively: a bare number, or a dict carrying
    one of supply / current_supply / total_supply. The decimal point
    defaults to the known fUSD value (4) unless the payload states one.

    Raises:
        RuntimeError: When the Explorer reports failure or the supply
            cannot be read from its response.
    """
    url = EXPLORER_API_BASE + "/get_asset_supply?asset_id=" + urllib.parse.quote(asset_id)
    req = urllib.request.Request(url, headers={"User-Agent": "fUSD-Reserve-Verifier/0.1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Explorer API HTTP %s: %s" % (exc.code, exc)) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Explorer API request failed: %s" % exc) from exc
    if not isinstance(data, dict) or not data.get("success"):
        raise RuntimeError("Explorer get_asset_supply failed: %r" % (data,))
    payload = data.get("data")
    supply_atomic = None
    decimals = FUSD_DECIMALS
    if isinstance(payload, (int, float)):
        supply_atomic = int(payload)
    elif isinstance(payload, dict):
        for key in ("supply", "current_supply", "total_supply"):
            if key in payload:
                supply_atomic = int(payload[key])
                break
        if "decimal_point" in payload:
            decimals = int(payload["decimal_point"])
    if supply_atomic is None:
        raise RuntimeError("Explorer get_asset_supply response has no readable supply: %r" % (data,))
    return {
        "minted": supply_atomic / (10 ** decimals),
        "supply_atomic": supply_atomic,
        "decimal_point": decimals,
        "ticker": None,
        "full_name": None,
        "source": "explorer",
        "daemon_address": None,
    }


def get_minted(supply_source, daemon_address, asset_id=FUSD_ASSET_ID, timeout=60):
    """Total minted fUSD from the chosen supply source.

    supply_source is one of "auto" (daemon first, Explorer fallback),
    "daemon" (daemon only), or "explorer" (Explorer only).

    Returns:
        (minted_dict, errors) where errors lists the leg failures that
        were hit along the way (empty on a first-try success).

    Raises:
        RuntimeError: If every tried source failed, with each error listed.
    """
    errors = []
    sources = {"auto": ("daemon", "explorer"), "daemon": ("daemon",), "explorer": ("explorer",)}[supply_source]
    for source in sources:
        try:
            if source == "daemon":
                return get_minted_daemon(daemon_address, asset_id, timeout=timeout), errors
            return get_minted_explorer(asset_id, timeout=timeout), errors
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            errors.append("%s: %s" % (source, exc))
    raise RuntimeError("all supply sources failed:\n" + "\n".join(errors))


def get_zano_balance(wallet_rpc_url, timeout=30):
    """ZANO balance from the wallet RPC `getbalance` (no params).

    Returns:
        A dict with balance_zano, unlocked_zano (floats, 12 decimals),
        balance_atomic, unlocked_atomic (ints), and the raw balances[]
        list. fUSD is intentionally NOT read here: getbalance never
        reports it (see module docstring); use dump.py for fUSD.
    """
    result = json_rpc(wallet_rpc_url, "getbalance", timeout=timeout)
    balance_atomic = int(result["balance"])
    unlocked_atomic = int(result["unlocked_balance"])
    return {
        "balance_zano": balance_atomic / (10 ** ZANO_DECIMALS),
        "unlocked_zano": unlocked_atomic / (10 ** ZANO_DECIMALS),
        "balance_atomic": balance_atomic,
        "unlocked_atomic": unlocked_atomic,
        "balances": result.get("balances", []),
    }
