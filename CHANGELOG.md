# fUSD Reserve Verifier changelog

All notable changes to this project are documented here.
Format follows Keep a Changelog.

## [0.1.0] - 2026-12-05

### Added
- `verify`: one full check (dashboard + daemon supply + tracking
  wallet reserves), dashboard-vs-chain comparison with COCOK / SELISIH
  status per figure, record saved to `data/history.jsonl`.
- Supply leg: Zano daemon RPC `get_asset_info` (primary) with Explorer
  API `get_asset_supply` as fallback only (`--supply-source
  auto/daemon/explorer`).
- Reserve leg: wallet RPC `getbalance` for ZANO (port 11212) with
  start/wait/stop lifecycle, and CLI `dump_transfers` analysis for
  fUSD (unspent outputs only: fUSD asset id + 64-zero key image).
- Truncation-tolerant dump parser (entry-by-entry raw_decode, truncated
  flag when the closing bracket is missing).
- Chain math: circulating (upper bound) and coverage (lower bound)
  recomputed from chain figures only; every chain figure labelled with
  its bound in CLI output, report, and history.
- Comparison thresholds: minted 0.1% relative, reserve ZANO 1%
  relative, coverage 0.02 absolute, held/circulating 5% relative gap.
- Price cross-check: CoinGecko ZANO plus Freedom Swap rates, failures
  reported instead of guessed.
- `history` and `report` commands; static HTML report with
  dashboard-vs-chain table, bound labels, thresholds, and chain
  coverage trend chart.
- Wallet restore from the published tracking seed (file / argument /
  env / live verify-reserves page), with the ~33 minute first-scan
  warning; the synced wallet file is reused afterwards.
- `tools/connect-forwarder.py`: local TCP forwarder for machines
  without direct TCP egress (stdlib-only).
- Test suite: 34 stdlib unittest tests, all passing, including parser
  tests against the real dashboard page and the real spike dump file.
- Live verification 5 Dec 2026 09:27:52 UTC: minted COCOK exactly,
  held/circulating/reserve ZANO COCOK inside their bands, coverage
  SELISIH (-0.0241) fully explained by the lower-bound held gap; both
  sides CRITICAL (below 1.00x).
