"""Tracking wallet lifecycle: probe, start/stop wallet RPC, restore.

The reserve wallet is an auditable (watch-only) tracking wallet restored
from the tracking seed published on the verify-reserves page. It can
only observe, never spend. The seed and the wallet password are read
from files at runtime only; they must never be written into this repo,
its docs, tests, fixtures, reports, or chat output.

Lifecycle used by `verify`:
  1. Probe the wallet RPC (default http://127.0.0.1:11212/json_rpc).
     If it already answers, use it directly.
  2. Otherwise, if --wallet-file, --wallet-password-file and
     --simplewallet-bin are given, start a wallet RPC subprocess, poll
     the port for up to 60 seconds, call getbalance, then stop it
     cleanly with SIGTERM so the wallet is saved.
  3. Run the CLI dump_transfers separately, AFTER the RPC process has
     stopped, because the wallet file is locked while the RPC runs.
     The CLI run refreshes on startup.
  4. If no wallet file exists yet and a seed is available, restore it
     first with `simplewallet --restore-wallet`. The first scan from
     the seed timestamp took about 33 minutes in the spike; the
     restored wallet file is then reused and refreshed, never restored
     again per run.

Restore was proven end to end in the spike (5 Dec 2026); the full
restore is deliberately NOT re-run in tests. Tests cover command
construction with a mocked subprocess, and VERIFIKASI.md records that
the restore itself was proven by the spike.
"""

import os
import re
import signal
import subprocess
import time
import urllib.parse

from fusd_reserve_verifier.fetch import VERIFY_RESERVES_URL, fetch_html
from fusd_reserve_verifier.rpc import get_zano_balance

__all__ = [
    "build_restore_command",
    "build_wallet_rpc_command",
    "extract_seed_from_html",
    "fetch_seed_from_page",
    "probe_wallet_rpc",
    "read_password_file",
    "read_seed_file",
    "resolve_seed",
    "restore_wallet",
    "start_wallet_rpc",
    "stop_wallet_rpc",
    "wait_wallet_rpc",
]

# A tracking seed is three colon-separated parts: auditable address,
# secret view key (64 hex), creation timestamp (10 digits). The address
# part is about 98 characters long; the pattern allows 90-120 so a
# future address length still matches while random colons do not.
SEED_PATTERN = re.compile(r"([A-Za-z0-9]{90,120}:[0-9a-fA-F]{64}:[0-9]{10})")

WALLET_RPC_DEFAULT_PORT = 11212
RPC_WAIT_TIMEOUT = 60
RPC_WAIT_INTERVAL = 2


def read_password_file(path):
    """Read the wallet password from a file (trailing newline stripped)."""
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def read_seed_file(path):
    """Read the tracking seed from a file (trailing newline stripped)."""
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def extract_seed_from_html(page):
    """Extract the tracking seed from verify-reserves page HTML.

    Returns the seed string, or None when no seed-shaped string is
    found. The caller must treat the returned value as sensitive and
    never log or store it.
    """
    match = SEED_PATTERN.search(page)
    return match.group(1) if match else None


def fetch_seed_from_page(url=VERIFY_RESERVES_URL, timeout=30):
    """Fetch the verify-reserves page and extract the tracking seed.

    Raises:
        RuntimeError: If the page cannot be fetched or holds no seed.
    """
    page, _status = fetch_html(url, timeout=timeout)
    seed = extract_seed_from_html(page)
    if seed is None:
        raise RuntimeError("no tracking seed found on %s" % url)
    return seed


def resolve_seed(seed_file=None, seed_arg=None, seed_env=None, seed_from_page=False):
    """Resolve the tracking seed from the first available source.

    Precedence: --tracking-seed-file, --tracking-seed, the
    FUSD_TRACKING_SEED environment variable, then --seed-from-page
    (fetch the live verify-reserves page). Returns (seed, source) or
    (None, None) when no source is configured.
    """
    if seed_file:
        return read_seed_file(seed_file), "file:%s" % seed_file
    if seed_arg:
        return seed_arg, "argument"
    if seed_env:
        return seed_env, "environment"
    if seed_from_page:
        return fetch_seed_from_page(), "page:%s" % VERIFY_RESERVES_URL
    return None, None


def probe_wallet_rpc(wallet_rpc_url, timeout=5):
    """True when the wallet RPC answers getbalance, False otherwise."""
    try:
        get_zano_balance(wallet_rpc_url, timeout=timeout)
    except Exception:  # noqa: BLE001 - any failure means "not up"
        return False
    return True


def wait_wallet_rpc(wallet_rpc_url, timeout=RPC_WAIT_TIMEOUT):
    """Poll until the wallet RPC answers, or raise after the timeout."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if probe_wallet_rpc(wallet_rpc_url, timeout=5):
            return True
        time.sleep(RPC_WAIT_INTERVAL)
    raise RuntimeError("wallet RPC did not answer within %ss: %s" % (timeout, wallet_rpc_url))


def _rpc_port(wallet_rpc_url):
    """Port from a wallet RPC URL, defaulting to 11212."""
    parsed = urllib.parse.urlparse(wallet_rpc_url)
    return parsed.port or WALLET_RPC_DEFAULT_PORT


def build_wallet_rpc_command(simplewallet_bin, wallet_file, password,
                             daemon_address, rpc_port=WALLET_RPC_DEFAULT_PORT):
    """Build the simplewallet RPC server command (no execution)."""
    return [
        simplewallet_bin,
        "--wallet-file", wallet_file,
        "--password", password,
        "--daemon-address", daemon_address,
        "--rpc-bind-ip", "127.0.0.1",
        "--rpc-bind-port", str(rpc_port),
        "--unsecure-no-auth",
    ]


def start_wallet_rpc(simplewallet_bin, wallet_file, password, daemon_address,
                     wallet_rpc_url, log_dir):
    """Start the wallet RPC server as a subprocess.

    Stdout/stderr go to log files under log_dir (a temp directory, not
    the repo: the RPC log can contain the tracking address). The caller
    must stop the process with stop_wallet_rpc. Returns the Popen object.
    """
    os.makedirs(log_dir, exist_ok=True)
    argv = build_wallet_rpc_command(
        simplewallet_bin, wallet_file, password, daemon_address,
        rpc_port=_rpc_port(wallet_rpc_url))
    out = open(os.path.join(log_dir, "wallet-rpc-stdout.log"), "w", encoding="utf-8")
    err = open(os.path.join(log_dir, "wallet-rpc-stderr.log"), "w", encoding="utf-8")
    proc = subprocess.Popen(argv, stdout=out, stderr=err)
    wait_wallet_rpc(wallet_rpc_url)
    return proc


def stop_wallet_rpc(proc, timeout=15):
    """Stop the wallet RPC server cleanly with SIGTERM so it saves.

    Falls back to SIGKILL if the process does not exit in time.
    Returns the exit code, or None if the process had to be killed.
    """
    if proc.poll() is not None:
        return proc.returncode
    proc.send_signal(signal.SIGTERM)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait(timeout=timeout)


def build_restore_command(simplewallet_bin, wallet_file, password, daemon_address):
    """Build the simplewallet restore command (no execution)."""
    return [
        simplewallet_bin,
        "--restore-wallet", wallet_file,
        "--password", password,
        "--daemon-address", daemon_address,
    ]


def restore_wallet(simplewallet_bin, wallet_file, password, seed,
                   daemon_address, timeout=3600):
    """Restore a tracking wallet from its seed.

    The seed is fed on stdin when simplewallet asks for the seed phrase.
    The first scan from the seed timestamp took about 33 minutes in the
    spike; callers must warn the user about that before starting.

    Returns:
        Duration in seconds.

    Raises:
        RuntimeError: If the restore exits non-zero.
    """
    argv = build_restore_command(simplewallet_bin, wallet_file, password, daemon_address)
    started = time.time()
    try:
        proc = subprocess.run(
            argv,
            input=seed + "\n",
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("wallet restore timed out after %ss" % timeout) from exc
    if proc.returncode != 0:
        raise RuntimeError("simplewallet restore exited %s" % proc.returncode)
    return time.time() - started
