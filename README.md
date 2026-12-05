# fUSD Reserve Verifier

Verify the Freedom Dollar (fUSD) reserve against the Zano chain,
independently of the official dashboard.

fUSD is a private stablecoin on Zano, backed by ZANO held in a public
reserve. The official dashboard at freedomdollar.com shows the coverage
ratio, but only as a self-reported snapshot. This tool checks those
numbers against the chain itself: total minted fUSD from the Zano daemon,
reserve ZANO from the public tracking wallet, and reserve fUSD from the
tracking wallet's transfers. It prints dashboard vs chain side by side,
with a COCOK / SELISIH status per figure, and stores every verification
as history plus a static HTML report.

This tool is NOT affiliated with Freedom Dollar or Zano. It only reads
public data (plus a public view-only tracking seed). Nothing here is
financial advice.

## Live status (verified)

Last verified check by this tool, 5 Dec 2026 09:32:49 UTC (dashboard
stamp "Last updated: 12/05/2026, 9:29:51 AM"):

| Figure | Dashboard | Chain | Bound | Status |
| --- | --- | --- | --- | --- |
| Minted fUSD | 12,000,000 | 12,000,000 | exact | COCOK |
| fUSD held | 6,475,795 | 6,300,004.3286 | lower bound | COCOK |
| Circulating fUSD | 5,524,205 | 5,699,995.6714 | upper bound | COCOK |
| Reserve ZANO | 1,584,729.98 | 1,577,497.94 | lower bound | COCOK |
| Coverage ratio | 0.6791x | 0.6551x | lower bound | SELISIH |

The chain coverage is a lower bound and the chain circulating figure is
an upper bound, so a coverage gap in this direction is expected: the
dashboard held figure includes the Freedom Swap balance, which the
tracking wallet does not see. Recomputed with the dashboard held figure
instead, chain coverage would be 0.6759x, only 0.003 below the dashboard.
Both sides agree the reserve is below circulating (CRITICAL, under 1.00x).

See [VERIFIKASI.md](VERIFIKASI.md) for the full verification record,
including the decomposition of the coverage gap.

## How the chain figures are computed

- **Minted (chain):** Zano daemon RPC `get_asset_info` for the fUSD
  asset id. `current_supply` is 120,000,000,000 atomic at 4 decimals, so
  minted is exactly 12,000,000 fUSD. The Explorer REST API
  `get_asset_supply` is fallback only: probed 5 Dec 2026 it returned
  "Internal server error" / "Server misconfiguration", so it is used
  only when the daemon fails, and a failure of both legs fails the
  verification loudly instead of guessing.
- **Reserve ZANO (chain):** wallet RPC `getbalance` on port 11212
  (daemon RPC is 11211, wallet RPC is 11212) against the tracking wallet
  restored from the published seed. Balance is read in atomic ZANO
  (12 decimals). Staked ZANO counts: in Zarcanum, staked funds stay as
  ordinary UTXOs in the wallet, and staking rewards arrive as UTXOs too;
  only freshly arrived (immature) rewards sit outside `unlocked`.
- **Reserve fUSD (chain):** NOT from `getbalance`: the wallet RPC and
  the CLI `balance` command never show an fUSD row, even though the
  outputs exist in the wallet database. The tool runs simplewallet
  non-interactively (`dump_transfers` then `exit` on stdin) and sums the
  unspent fUSD outputs from `dump_transfers.txt`: asset id equals the
  fUSD asset id AND key image is 64 zeroes (unspent). Live result: 16
  outputs, exactly 6,300,004.3286 fUSD.
- **Circulating (chain):** minted (chain) minus held fUSD (chain).
- **Coverage (chain):** (reserve ZANO (chain) x dashboard ZANO price) /
  circulating (chain). The dashboard price is used for both sides so the
  two coverage figures are comparable; the price itself is cross-checked
  against CoinGecko and Freedom Swap.

## Why chain figures are bounds, not exact numbers

The tracking wallet scans only from the seed restore timestamp
(23 Apr 2025), so outputs received before that are invisible to it.
Zano's own auditable-wallet write-up states the auditor can be sure the
unspent coins are NOT LESS than what the wallet shows. The spike measured
the gap live: wallet ZANO 0.46% below the dashboard, wallet fUSD 175,791
below dashboard held. The dashboard held figure also includes the Freedom
Swap balance, which the tracking wallet does not see (the tooltip that
splits reserve vs Freedom Swap cannot be parsed from static HTML).

So every chain figure in the output, report, and history carries a label:

- held ZANO, held fUSD, coverage (chain): **LOWER BOUND**
- circulating (chain): **UPPER BOUND** (minted exact minus held lower bound)
- minted (chain): **exact**

If the lower-bound coverage already covers circulating, that is strong
evidence. If it shows less, the true reserve may still be higher.

## Comparison thresholds (operator bands, not protocol facts)

| Figure | COCOK when |
| --- | --- |
| Minted fUSD | relative difference at most 0.1% |
| Reserve ZANO | relative difference at most 1% |
| Coverage ratio | absolute difference at most 0.02 |
| Held fUSD, circulating fUSD | relative gap at most 5% |

The held/circulating bands are wider on purpose: the dashboard held
figure includes the Freedom Swap balance while the tracking wallet sees
only the reserve, so a gap of a few percent is expected, not a mismatch.
No protocol-published minimum collateral ratio exists, so the 1.10x
warning and 1.00x critical levels are this tool operator's own watch
levels, not protocol facts.

## Install

Python 3.8 or newer. Standard library only, no dependencies.

```sh
git clone <repo-url>
cd fusd-reserve-verifier
pip install -e . --no-deps
```

Or run without installing, from the repo root:

```sh
PYTHONPATH=src python3 -m fusd_reserve_verifier verify
```

You also need the official Zano CLI wallet (`simplewallet`) for the
reserve leg. Download it only from the official Zano release channel
(see the spike notes in VERIFIKASI.md). The daemon address must be
reachable: either a machine with direct TCP egress to the public daemon,
or the bundled forwarder (see below).

## Usage

```sh
fusd-reserve-verifier verify    # one full check + save the record
fusd-reserve-verifier history   # show stored verifications
fusd-reserve-verifier report    # render data/report.html (static, no server)
```

Options for `verify` (all commands accept `--data-dir DIR`,
default `data/` in the current directory):

- `--daemon-address URL` (default `http://37.27.100.59:10500`): Zano
  daemon RPC base URL.
- `--wallet-rpc-url URL` (default `http://127.0.0.1:11212/json_rpc`):
  wallet RPC endpoint.
- `--wallet-file FILE`: path to the synced tracking wallet file.
- `--wallet-password-file FILE`: file holding the wallet password
  (read at runtime only, never stored in the repo).
- `--simplewallet-bin PATH` (default `simplewallet`): simplewallet binary.
- `--tracking-seed-file FILE`, `--tracking-seed VALUE`,
  `FUSD_TRACKING_SEED` env, `--seed-from-page`: tracking seed sources,
  used only when the wallet file does not exist yet and a restore is
  needed. Precedence: file, argument, env, page.
- `--supply-source {auto,daemon,explorer}` (default `auto`): supply leg
  source. `auto` tries the daemon first, Explorer fallback.
- `--source-url URL`: override the dashboard page (for testing).
- `--debug-html FILE`: with `verify`, saves the raw fetched page.

Example (machine without direct TCP egress, forwarder already running):

```sh
python3 tools/connect-forwarder.py &   # listens on 127.0.0.1:11050
fusd-reserve-verifier verify \
  --daemon-address http://127.0.0.1:11050 \
  --wallet-file /path/to/reserve-tracking.wallet \
  --wallet-password-file /path/to/wallet-password.txt \
  --simplewallet-bin /path/to/simplewallet \
  --data-dir ./data
```

If the wallet RPC is already running, the tool uses it for the ZANO
balance and skips the fUSD dump (the wallet file is locked while the RPC
runs); run `verify` with the RPC stopped to get both legs. If the wallet
file does not exist and a seed is available, the tool restores it first
and warns that the first scan from the seed timestamp took about 33
minutes in the spike. The restored wallet file is then reused and
refreshed; it is never restored again per run.

## The forwarder

`tools/connect-forwarder.py` (stdlib-only) listens on 127.0.0.1:11050
and forwards each connection through the machine's HTTP egress proxy
(CONNECT) to the public daemon at 37.27.100.59:10500. It is only needed
on a machine without direct TCP egress: `simplewallet` cannot use a
proxy, so a direct daemon connection fails there ("no connection to
daemon"), while the forwarder works. On a machine with direct egress,
point `--daemon-address` at the daemon and skip the forwarder.

## Seed and password handling

The tracking seed is public (published on the verify-reserves page) and
view-only by design, but it is still handled as sensitive material: it
is read from a file (or env, or the live page) at runtime only, never
written into this repo, its docs, tests, fixtures, reports, or logs.
The wallet password is read from its file at runtime only. The raw
stdout of the wallet CLI is never saved: it contains the tracking
address. No wallet file is stored in the repo.

## Data sources

- **Dashboard: freedomdollar.com.** The only public place that
  publishes circulating supply, minted supply, reserves, and the coverage
  ratio together. Parsed from server-rendered HTML (same parser as
  fUSD Watch v0.1.0).
- **Supply (chain): Zano daemon RPC `get_asset_info`** (primary),
  **Explorer API `get_asset_supply`** (fallback only, currently broken,
  see above).
- **Reserves (chain): the public tracking wallet** from the
  [verify-reserves page](https://www.freedomdollar.com/en/verify-reserves)
  (view-only seed, no funds can move). No transparency table exists on
  that page: the page publishes only the seed and 5 restore steps.
- **Price cross-check: CoinGecko public API** (ZANO/USD, no key) and the
  **Freedom Swap public rates API** (ZANO price, fUSD buy/sell vs USD,
  emergency stop flag). Failures are reported, never guessed.

## Limitations (honest)

- Chain reserve figures are lower bounds (see above), not exact numbers.
  A SELISIH on coverage alone does not prove the dashboard wrong: check
  the decomposition in VERIFIKASI.md first.
- The first wallet scan from the seed timestamp takes about 33 minutes
  (812,708 blocks in the spike). Later refreshes take seconds.
- `dump_transfers.txt` as written by simplewallet is truncated at the
  end (the JSON array is never closed). The parser is built for that:
  it decodes entry by entry and flags the truncation, but a cut inside
  the last entry would silently drop that entry. The live run parsed 960
  entries before the cut.
- The dashboard parser fails loudly if the layout changes, instead of
  printing stale numbers.
- The dashboard numbers are self-reported; no formal audit of fUSD
  exists (per the project FAQ).

## Development

```sh
python3 -m unittest discover -s tests -v   # stdlib unittest, no pytest needed
```

Layout follows a `src/` package layout: `fetch` (dashboard + APIs),
`snapshot` (dashboard coverage math), `rpc` (daemon + wallet JSON-RPC),
`dump` (dump_transfers parser + runner), `wallet` (wallet lifecycle +
restore + seed), `compare` (chain math + thresholds), `store` (history),
`report` (HTML), `cli` (commands). See [CHANGELOG.md](CHANGELOG.md).

## fUSD facts used here

- fUSD asset ID (Zano): `86143388bd056a8f0bab669f78f14873fac8e2dd8d57898cdb725a2d5e2e4f8f`
- 4 decimals. No issuer, no admin keys, no blacklist, no freeze functions.
- Reserve ZANO is staked at about 2.5% APR per the project site, so the
  collateral grows slowly while the price is stable.
- This is fUSD on Zano, not FUSD on Flow.

## Related tool

- [fUSD Watch](https://github.com/Pandaeus54/fusd-watch) - live monitor
  of the same coverage ratio from the dashboard only (history + alerts).
  This verifier adds the independent on-chain legs on top of the same
  dashboard parser.

## License

MIT. See [LICENSE](LICENSE).
