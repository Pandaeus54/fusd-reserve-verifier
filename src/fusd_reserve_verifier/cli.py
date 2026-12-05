"""Command-line interface for fUSD Reserve Verifier.

Commands:
  verify       one full check (dashboard + daemon supply + tracking
               wallet reserves), compare, and save the record
  history      show stored verifications
  report       render a static HTML report

The `verify` flow:
  1. Fetch the freedomdollar.com dashboard (same parser as fUSD Watch).
  2. Supply leg: daemon RPC get_asset_info (primary); Explorer API
     get_asset_supply only as fallback in --supply-source auto.
  3. Reserve leg: wallet RPC getbalance for ZANO; CLI dump_transfers
     analysis for fUSD (getbalance never reports fUSD). The wallet RPC
     is started and stopped by this tool when it is not already running;
     the dump runs separately afterwards, because the wallet file is
     locked while the RPC runs.
  4. Cross-check the dashboard ZANO price against CoinGecko and
     Freedom Swap (failures are reported, never guessed).
  5. Recompute circulating and coverage from chain figures only and
     compare each figure with the dashboard, with COCOK / SELISIH
     status and the documented thresholds.

The tracking seed and wallet password are read from files at runtime
only and never appear in output, logs, history, or reports.
"""

import argparse
import os
import sys
import tempfile
import time
import urllib.error

from fusd_reserve_verifier import __version__
from fusd_reserve_verifier.compare import compare_all, compute_chain
from fusd_reserve_verifier.dump import run_dump_transfers
from fusd_reserve_verifier.fetch import (
    VERIFY_RESERVES_URL,
    coingecko_zano_price,
    fetch_snapshot,
    freedomswap_rates,
    utcnow_iso,
)
from fusd_reserve_verifier.report import write_report
from fusd_reserve_verifier.rpc import get_minted, get_zano_balance
from fusd_reserve_verifier.snapshot import fmt_fusd, fmt_num, fmt_usd, status_of
from fusd_reserve_verifier.store import history_path, load_history, save_record
from fusd_reserve_verifier.wallet import (
    probe_wallet_rpc,
    read_password_file,
    resolve_seed,
    restore_wallet,
    start_wallet_rpc,
    stop_wallet_rpc,
)

__all__ = ["main"]

DEFAULT_DAEMON_ADDRESS = "http://37.27.100.59:10500"
DEFAULT_WALLET_RPC_URL = "http://127.0.0.1:11212/json_rpc"
DEFAULT_SIMPLEWALLET_BIN = "simplewallet"


def _data_dir(args):
    """Resolve the data directory: explicit flag, else ./data."""
    if args.data_dir is not None:
        return args.data_dir
    return os.path.join(os.getcwd(), "data")


def cross_check_prices(dashboard_price):
    """Compare the dashboard ZANO price with CoinGecko and Freedom Swap.

    Returns a dict with one entry per source: {"ok": bool, ...} plus
    price/detail or error. A failed source is reported, never guessed.
    """
    out = {}
    try:
        price = coingecko_zano_price()
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as exc:
        out["coingecko"] = {"ok": False, "error": str(exc)}
    else:
        diff_pct = (price - dashboard_price) / dashboard_price * 100.0 if dashboard_price else 0.0
        out["coingecko"] = {
            "ok": True,
            "price": price,
            "diff_pct": round(diff_pct, 2),
            "within_2pct": abs(diff_pct) <= 2.0,
            "detail": "%s (%+.2f%% vs dashboard)" % (fmt_usd(price), diff_pct),
        }
    try:
        rates = freedomswap_rates()
    except (urllib.error.URLError, ValueError, KeyError, TimeoutError) as exc:
        out["freedomswap"] = {"ok": False, "error": str(exc)}
    else:
        out["freedomswap"] = {
            "ok": True,
            "zano_price": rates.get("zanoPrice"),
            "fusd_buy": rates.get("buy"),
            "fusd_sell": rates.get("sell"),
            "emergency_stop": rates.get("emergencyStop"),
            "detail": "ZANO %s, fUSD buy/sell vs USD %s / %s" % (
                fmt_usd(rates["zanoPrice"]) if rates.get("zanoPrice") else "-",
                rates.get("buy"), rates.get("sell")),
        }
    return out


def print_record(record):
    """Print one verification record in human-readable form."""
    dash = record["dashboard"]
    chain = record["chain"]
    comp = record["comparison"]
    print("fUSD Reserve Verifier %s - %s" % (record["tool_version"], record["fetched_utc"]))
    print("dashboard source: %s (last updated %s)" % (
        record["source_url"], dash.get("dashboard_updated", "?")))
    print("supply source: %s" % record["supply"]["source"])
    print("")
    print("%-28s %-18s %-18s %-12s %s" % ("figure", "dashboard", "chain", "chain bound", "status"))
    rows = [
        ("minted fUSD", dash.get("minted"), chain.get("minted"), "fusd"),
        ("fUSD held", dash.get("fusd_held"), chain.get("held_fusd"), "fusd"),
        ("circulating fUSD", dash.get("circulating"), chain.get("circulating"), "fusd"),
        ("reserve ZANO", dash.get("reserves_zano"), chain.get("reserve_zano"), "zano"),
        ("coverage", dash.get("coverage_recomputed"), chain.get("coverage"), "cov"),
    ]
    keys = ["minted", "held_fusd", "circulating", "reserve_zano", "coverage"]
    for (label, dval, cval, kind), key in zip(rows, keys):
        if kind == "fusd":
            dstr = fmt_fusd(dval) if dval is not None else "-"
            cstr = fmt_fusd(cval) if cval is not None else "-"
        elif kind == "zano":
            dstr = fmt_num(dval) if dval is not None else "-"
            cstr = fmt_num(cval) if cval is not None else "-"
        else:
            dstr = "%.4fx" % dval if dval is not None else "-"
            cstr = "%.4fx" % cval if cval is not None else "-"
        print("%-28s %-18s %-18s %-12s %s" % (
            label, dstr, cstr, comp[key]["bound"], comp[key]["status"]))
    print("")
    print("chain coverage (lower bound): %s" % (
        "%.4fx" % chain["coverage"] if chain.get("coverage") is not None else "-"))
    print("dashboard coverage (recomputed): %s" % (
        "%.4fx" % dash["coverage_recomputed"] if dash.get("coverage_recomputed") is not None else "-"))
    if chain.get("break_even_zano_price") is not None:
        print("break-even ZANO price (chain): %s" % fmt_usd(chain["break_even_zano_price"]))
    if chain.get("shortfall_usd") is not None:
        if chain["shortfall_usd"] > 0:
            print("shortfall vs circulating (chain): %s" % fmt_usd(chain["shortfall_usd"]))
        else:
            print("surplus vs circulating (chain): %s" % fmt_usd(-chain["shortfall_usd"]))
    print("status (chain coverage): %s" % status_of(chain.get("coverage")))
    print("")
    print("notes:")
    print("- chain held ZANO / held fUSD / coverage are LOWER BOUNDS; chain")
    print("  circulating is an UPPER BOUND (see README for why).")
    if record.get("reserve_notes"):
        for note in record["reserve_notes"]:
            print("- %s" % note)
    cross = record.get("price_crosscheck", {})
    if cross.get("coingecko", {}).get("ok"):
        print("- CoinGecko ZANO: %s" % cross["coingecko"]["detail"])
    else:
        print("- CoinGecko price check FAILED: %s" % cross.get("coingecko", {}).get("error", "?"))
    if cross.get("freedomswap", {}).get("ok"):
        print("- Freedom Swap: %s" % cross["freedomswap"]["detail"])
    else:
        print("- Freedom Swap rates check FAILED: %s" % cross.get("freedomswap", {}).get("error", "?"))


def cmd_verify(args):
    """Run one full verification, print it, and save the record."""
    started = time.time()
    timings = {}
    notes = []
    try:
        t0 = time.time()
        dash = fetch_snapshot(source_url=args.source_url, debug_html=args.debug_html)
        timings["dashboard_seconds"] = round(time.time() - t0, 1)

        t0 = time.time()
        try:
            supply, supply_errors = get_minted(
                args.supply_source, args.daemon_address)
        except RuntimeError as exc:
            print("ERROR: supply leg failed: %s" % exc, file=sys.stderr)
            return 1
        timings["supply_seconds"] = round(time.time() - t0, 1)
        for err in supply_errors:
            notes.append("supply fallback used after failure: %s" % err)

        # Reserve leg: ZANO via wallet RPC, fUSD via dump_transfers.
        t0 = time.time()
        wallet_file = args.wallet_file
        password = None
        if args.wallet_password_file:
            try:
                password = read_password_file(args.wallet_password_file)
            except OSError as exc:
                print("ERROR: cannot read wallet password file: %s" % exc, file=sys.stderr)
                return 1
        rpc_already_up = probe_wallet_rpc(args.wallet_rpc_url)
        zano = None
        dump = None
        if rpc_already_up:
            notes.append(
                "wallet RPC was already running; used it for ZANO balance. "
                "fUSD dump skipped: the wallet file is locked while the RPC runs.")
            zano = get_zano_balance(args.wallet_rpc_url)
        else:
            if not wallet_file or not password:
                print("ERROR: wallet RPC is not running and no --wallet-file + "
                      "--wallet-password-file were given, so the reserve leg "
                      "cannot run. Start the wallet RPC first or pass both flags.",
                      file=sys.stderr)
                return 1
            if not os.path.exists(wallet_file):
                seed, seed_source = resolve_seed(
                    seed_file=args.tracking_seed_file,
                    seed_arg=args.tracking_seed,
                    seed_env=os.environ.get("FUSD_TRACKING_SEED"),
                    seed_from_page=args.seed_from_page)
                if seed is None:
                    print("ERROR: wallet file %s does not exist and no tracking "
                          "seed was provided (use --tracking-seed-file, "
                          "--tracking-seed, FUSD_TRACKING_SEED, or "
                          "--seed-from-page)." % wallet_file, file=sys.stderr)
                    return 1
                print("wallet file not found; restoring from tracking seed "
                      "(source: %s)." % seed_source)
                print("WARNING: the first scan from the seed timestamp took "
                      "about 33 minutes in the spike. This run will take a while.")
                try:
                    restore_seconds = restore_wallet(
                        args.simplewallet_bin, wallet_file, password, seed,
                        args.daemon_address)
                except RuntimeError as exc:
                    print("ERROR: wallet restore failed: %s" % exc, file=sys.stderr)
                    return 1
                timings["restore_seconds"] = round(restore_seconds, 1)
                notes.append("wallet restored from tracking seed (source: %s)" % seed_source)
            proc = None
            try:
                with tempfile.TemporaryDirectory(prefix="fusd-rpc-") as log_dir:
                    proc = start_wallet_rpc(
                        args.simplewallet_bin, wallet_file, password,
                        args.daemon_address, args.wallet_rpc_url, log_dir)
                    zano = get_zano_balance(args.wallet_rpc_url)
                    stop_wallet_rpc(proc)
                    proc = None
            except RuntimeError as exc:
                if proc is not None:
                    stop_wallet_rpc(proc)
                print("ERROR: wallet RPC leg failed: %s" % exc, file=sys.stderr)
                return 1
            with tempfile.TemporaryDirectory(prefix="fusd-dump-") as workdir:
                try:
                    dump = run_dump_transfers(
                        args.simplewallet_bin, wallet_file, password,
                        args.daemon_address, workdir)
                except RuntimeError as exc:
                    print("ERROR: dump_transfers leg failed: %s" % exc, file=sys.stderr)
                    return 1
                timings["dump_seconds"] = dump.get("duration_seconds")
                if dump.get("truncated"):
                    notes.append(
                        "dump_transfers.txt was truncated at the end (no closing "
                        "bracket); %d entries parsed before the cut, all used."
                        % dump.get("entries", 0))
                notes.append(
                    "dump_transfers: %d entries, %d unspent fUSD outputs, "
                    "%d spent fUSD outputs ignored, %d other-asset outputs ignored."
                    % (dump.get("entries", 0), dump.get("fusd_unspent_count", 0),
                       dump.get("fusd_spent_count", 0), dump.get("other_count", 0)))
        timings["reserve_seconds"] = round(time.time() - t0, 1)

        held_fusd_chain = dump["fusd_unspent"] if dump else None
        reserve_zano_chain = zano["balance_zano"] if zano else None
        chain = compute_chain(
            supply["minted"], held_fusd_chain, reserve_zano_chain,
            dash.get("zano_price_usd"))
        chain["dump"] = dump
        chain["zano_balance"] = zano
        comparison = compare_all(dash, chain)
        cross = cross_check_prices(dash.get("zano_price_usd"))
    except RuntimeError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1

    timings["total_seconds"] = round(time.time() - started, 1)
    record = {
        "tool": "fUSD Reserve Verifier",
        "tool_version": __version__,
        "fetched_utc": utcnow_iso(),
        "source_url": dash.get("source_url"),
        "dashboard_updated": dash.get("dashboard_updated"),
        "daemon_address": args.daemon_address,
        "supply_source": args.supply_source,
        "dashboard": dash,
        "supply": supply,
        "chain": chain,
        "comparison": comparison,
        "price_crosscheck": cross,
        "reserve_notes": notes,
        "timings": timings,
    }
    data_dir = _data_dir(args)
    print_record(record)
    save_record(data_dir, record)
    print("verification saved to %s" % history_path(data_dir))
    return 0


def cmd_history(args):
    """Print stored verifications, newest last, plus the latest statuses."""
    rows = load_history(_data_dir(args))
    if not rows:
        print("no verifications yet - run `verify` first")
        return 0
    rows = rows[-args.limit:]
    print("%-20s %-12s %-12s %-10s %-10s" % (
        "verified (UTC)", "cov chain", "cov dash", "cov status", "status"))
    for row in rows:
        chain = row.get("chain", {})
        dash = row.get("dashboard", {})
        cov = chain.get("coverage")
        dcov = dash.get("coverage_recomputed")
        comp = row.get("comparison", {}).get("coverage", {})
        print("%-20s %-12s %-12s %-10s %-10s" % (
            row["fetched_utc"],
            ("%.4fx" % cov) if cov is not None else "-",
            ("%.4fx" % dcov) if dcov is not None else "-",
            comp.get("status", "-"),
            status_of(cov).split(" - ")[0]))
    return 0


def cmd_report(args):
    """Render the static HTML report from stored verifications."""
    data_dir = _data_dir(args)
    rows = load_history(data_dir)
    if not rows:
        print("no verifications yet - run `verify` first")
        return 1
    out_path = args.out or os.path.join(data_dir, "report.html")
    write_report(rows, out_path)
    print("report written to %s" % out_path)
    return 0


def _add_common(parser):
    """Flags shared by every command."""
    parser.add_argument("--data-dir", default=None,
                        help="data directory (default: ./data)")


def _add_verify_args(parser):
    """Flags for the verify command."""
    parser.add_argument("--daemon-address", default=DEFAULT_DAEMON_ADDRESS,
                        help="Zano daemon RPC base URL (default: %(default)s). "
                             "On a machine without direct TCP egress, point this "
                             "at the local forwarder, e.g. http://127.0.0.1:11050")
    parser.add_argument("--wallet-rpc-url", default=DEFAULT_WALLET_RPC_URL,
                        help="wallet RPC endpoint (default: %(default)s)")
    parser.add_argument("--wallet-file", default=None,
                        help="path to the synced tracking wallet file")
    parser.add_argument("--wallet-password-file", default=None,
                        help="file holding the wallet password (read at runtime only)")
    parser.add_argument("--simplewallet-bin", default=DEFAULT_SIMPLEWALLET_BIN,
                        help="simplewallet binary (default: %(default)s)")
    parser.add_argument("--tracking-seed-file", default=None,
                        help="file holding the tracking seed (restore only)")
    parser.add_argument("--tracking-seed", default=None,
                        help="tracking seed value (restore only; prefer the file flag)")
    parser.add_argument("--seed-from-page", action="store_true",
                        help="take the tracking seed from the live verify-reserves "
                             "page (%s)" % VERIFY_RESERVES_URL)
    parser.add_argument("--supply-source", choices=["auto", "daemon", "explorer"],
                        default="auto",
                        help="supply leg source (default: auto = daemon, "
                             "Explorer fallback)")
    parser.add_argument("--source-url", default=None,
                        help="override the dashboard URL (for testing)")
    parser.add_argument("--debug-html", default=None,
                        help="save the raw fetched dashboard page to this file")


def build_parser():
    """Build the argument parser."""
    parser = argparse.ArgumentParser(
        prog="fusd-reserve-verifier",
        description="Verify the fUSD reserve against the Zano chain.")
    parser.add_argument("--version", action="version",
                        version="fUSD Reserve Verifier " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("verify", help="run one full verification and save it")
    _add_common(p)
    _add_verify_args(p)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("history", help="show stored verifications")
    _add_common(p)
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("report", help="render a static HTML report")
    _add_common(p)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_report)
    return parser


def main(argv=None):
    """Entry point for the fusd-reserve-verifier console script."""
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
