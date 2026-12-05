# Test fixtures

- `how-it-works-2026-12-04.html`: a real saved copy of the
  freedomdollar.com dashboard page, fetched 4 Dec 2026. Copied from
  fUSD Watch (`~/workspace/zano-quest/fusd-watch/tests/fixtures/`),
  same file, same date. Used for the dashboard parser test.
- `dump-complete.json`: synthetic dump_transfers output, built by hand
  for tests. The fUSD entries sum to exactly 6,300,004.3286 fUSD
  (2,500,000.0000 + 3,800,004.3286), mirroring the real spike total;
  the amounts are invented, the total is not live data. Contains one
  spent fUSD output (non-zero key image, must be excluded), one ZANO
  output, and one unknown-asset output (both must be ignored).
- `dump-truncated-mid-entry.txt`: same entries, then a partial entry
  cut off mid-object (no closing bracket).
- `dump-truncated-mid-string.txt`: entries, then a partial entry cut
  off in the middle of a string value.
- `dump-no-marker.txt`: all entries complete, but the file ends after
  the last entry with no closing `]` (mirrors the real spike file,
  which ends `}},` and then EOF).
- `verify-reserves-snippet.html`: synthetic verify-reserves page
  fragment with an INVENTED tracking seed (address, view key, and
  timestamp are all made up). Used only for the seed-extraction test.
  The real tracking seed is never stored in this repo.

No fixture contains the real tracking seed, the real wallet password,
or any live wallet output.
