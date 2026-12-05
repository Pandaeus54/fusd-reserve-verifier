"""fUSD reserve leg: parse `dump_transfers` output from simplewallet.

Why this exists: wallet RPC `getbalance` (and the CLI `balance` command)
never shows an fUSD row, even after `add_custom_asset_id`, although the
fUSD outputs are present in the wallet database. The fUSD reserve must
therefore be read by analysing transfers, not by asking for a balance
(spike finding, 5 Dec 2026).

How it works: run simplewallet non-interactively with
"dump_transfers\\nexit\\n" on stdin (it refreshes on startup, then writes
dump_transfers.txt next to the simplewallet binary, not in the working
directory, and exits 0), then parse that file entry by entry.

The dump file is truncated at the end: the JSON array is never closed
(the real spike file ends mid-stream after the last entry, with no
closing `]`). The parser therefore decodes one entry at a time with
json.JSONDecoder().raw_decode in a loop, skips whitespace and commas
first (raw_decode does NOT skip leading whitespace), and stops at the
first decode error. It flags truncated=True when the closing `]` of
the transfers array is never found, so callers know the tail is missing
while the parsed entries remain usable.

Entry shape (the zc_out_info, m_spent_height and tx_id fields live
INSIDE "entry", not at the top level of the object):
  {"i": N, "entry": {"m_amount": <atomic>, "m_key_image": "<64 hex>",
   "m_spent_height": 0, "tx_id": "...",
   "zc_out_info": {"asset_id": "..."}}}

fUSD rule: zc_out_info.asset_id equals the fUSD asset id AND
m_key_image is 64 zeroes (unspent; m_spent_height 0 confirms it).
Sum m_amount / 10^4. Validated on the real spike file: 16 outputs,
total exactly 6,300,004.3286 fUSD. Other assets are ignored.
"""

import json
import os
import subprocess
import time

from fusd_reserve_verifier.fetch import FUSD_ASSET_ID, FUSD_DECIMALS

__all__ = [
    "ZERO_KEY_IMAGE",
    "parse_dump_transfers",
    "run_dump_transfers",
]

ZERO_KEY_IMAGE = "0" * 64


def parse_dump_transfers(text):
    """Parse a dump_transfers file (possibly truncated at the end).

    Args:
        text: The full text of dump_transfers.txt.

    Returns:
        A dict with entries (parsed entry count), fusd_unspent_count,
        fusd_unspent (float fUSD), fusd_unspent_atomic (int),
        fusd_spent_count (fUSD outputs whose key image is not zero),
        other_count (outputs of any other asset), and truncated (True
        when the closing `]` of the transfers array was not found).

    Raises:
        ValueError: If no "transfers" array can be found at all.
    """
    marker = text.find('"transfers"')
    if marker < 0:
        raise ValueError('dump_transfers text has no "transfers" array')
    start = text.find("[", marker)
    if start < 0:
        raise ValueError('dump_transfers text has no "[" after "transfers"')
    decoder = json.JSONDecoder()
    pos = start + 1
    end = len(text)
    entries = 0
    fusd_unspent_count = 0
    fusd_unspent_atomic = 0
    fusd_spent_count = 0
    other_count = 0
    truncated = False
    closed = False
    while True:
        while pos < end and text[pos] in " \t\r\n,":
            pos += 1
        if pos >= end:
            truncated = True
            break
        if text[pos] == "]":
            closed = True
            break
        if text[pos] == "}":
            # Outer object closed without closing the array first.
            truncated = True
            break
        try:
            obj, next_pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            truncated = True
            break
        pos = next_pos
        entries += 1
        entry = obj.get("entry") if isinstance(obj, dict) else None
        if not isinstance(entry, dict):
            other_count += 1
            continue
        zc_out = entry.get("zc_out_info") or {}
        asset_id = zc_out.get("asset_id") if isinstance(zc_out, dict) else None
        if asset_id != FUSD_ASSET_ID:
            other_count += 1
            continue
        key_image = entry.get("m_key_image")
        amount = entry.get("m_amount")
        if key_image == ZERO_KEY_IMAGE:
            fusd_unspent_count += 1
            if isinstance(amount, int):
                fusd_unspent_atomic += amount
        else:
            fusd_spent_count += 1
    if not closed:
        truncated = True
    return {
        "entries": entries,
        "fusd_unspent_count": fusd_unspent_count,
        "fusd_unspent": fusd_unspent_atomic / (10 ** FUSD_DECIMALS),
        "fusd_unspent_atomic": fusd_unspent_atomic,
        "fusd_spent_count": fusd_spent_count,
        "other_count": other_count,
        "truncated": truncated,
    }


def run_dump_transfers(simplewallet_bin, wallet_file, password, daemon_address,
                       workdir, timeout=900):
    """Run `dump_transfers` non-interactively and parse the result.

    The wallet CLI refreshes on startup (cheap once the wallet file is
    synced; the first scan from the seed timestamp took about 33 minutes
    in the spike and must NOT be repeated per run), writes
    dump_transfers.txt in workdir, and exits. The raw stdout is NOT
    saved or returned: it contains the tracking address.

    Args:
        simplewallet_bin: Path to the simplewallet binary.
        wallet_file: Path to the synced tracking wallet file.
        password: Wallet password (read from file by the caller).
        daemon_address: Daemon address for the startup refresh.
        workdir: Directory where dump_transfers.txt will be written.
        timeout: Seconds to allow the CLI run (refresh + dump).

    Returns:
        A dict with the parsed dump (see parse_dump_transfers) plus
        duration_seconds and returncode.

    Raises:
        RuntimeError: If the CLI fails or writes no dump file.
    """
    started = time.time()
    argv = [
        simplewallet_bin,
        "--wallet-file", wallet_file,
        "--password", password,
        "--daemon-address", daemon_address,
    ]
    try:
        proc = subprocess.run(
            argv,
            input="dump_transfers\nexit\n",
            capture_output=True,
            text=True,
            cwd=workdir,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("dump_transfers run timed out after %ss" % timeout) from exc
    duration = time.time() - started
    if proc.returncode != 0:
        raise RuntimeError("simplewallet dump_transfers exited %s" % proc.returncode)
    # Where the dump lands: simplewallet writes dump_transfers.txt next
    # to the simplewallet BINARY, not in the process working directory
    # (proven live 5 Dec 2026: a run with cwd in a temp dir wrote the
    # file into the binary's directory instead). Look in both places.
    candidates = [os.path.join(workdir, "dump_transfers.txt")]
    bin_dir = os.path.dirname(os.path.abspath(simplewallet_bin))
    if bin_dir and bin_dir != os.path.abspath(workdir):
        candidates.append(os.path.join(bin_dir, "dump_transfers.txt"))
    dump_path = next((p for p in candidates if os.path.exists(p)), None)
    if dump_path is None:
        raise RuntimeError(
            "simplewallet wrote no dump_transfers.txt (looked in %s)"
            % ", ".join(candidates))
    with open(dump_path, encoding="utf-8", errors="replace") as fh:
        parsed = parse_dump_transfers(fh.read())
    parsed["duration_seconds"] = round(duration, 1)
    parsed["returncode"] = proc.returncode
    parsed["dump_path"] = dump_path
    return parsed
