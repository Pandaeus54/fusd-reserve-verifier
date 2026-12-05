"""Chain math and dashboard-vs-chain comparison.

Recomputed from chain figures only:
  circulating_chain = minted_chain - held_fusd_chain
  coverage_chain = (reserve_zano_chain x ZANO price) / circulating_chain

The ZANO price used for coverage_chain is the dashboard price, so the
two coverage figures are comparable: the same price, different reserve
and circulating inputs. The price itself is cross-checked separately
against CoinGecko and Freedom Swap in cli.py.

BOUND LABELS (every chain figure carries one, in CLI output, report,
and history):
  - held ZANO, held fUSD, coverage chain: LOWER BOUND. The tracking
    wallet scans only from the seed restore timestamp (23 Apr 2025);
    outputs received before that are invisible to it. Zano's own
    auditable-wallet write-up states the auditor can be sure the
    unspent coins are NOT LESS than what the wallet shows. The spike
    measured the gap live: wallet ZANO 0.46% below the dashboard, and
    wallet fUSD 175,791 below dashboard held (the dashboard held also
    includes the Freedom Swap balance, which the tracking wallet does
    not see; the tooltip that splits reserve vs Freedom Swap cannot be
    parsed from static HTML).
  - circulating chain: UPPER BOUND. It is minted (exact, from the
    daemon) minus held (lower bound), so the true circulating figure
    can only be equal or smaller.
  - minted chain: exact (daemon current_supply, 4 decimals).

COMPARISON THRESHOLDS (operator-chosen bands, not protocol facts;
documented in README, VERIFIKASI.md, and the report):
  - minted: COCOK when the relative difference is at most 0.1%.
  - reserve ZANO: COCOK when the relative difference is at most 1%.
  - coverage: COCOK when the absolute difference is at most 0.02.
  - held fUSD and circulating: COCOK when the relative gap is at most 5%.

The held/circulating bands are wider on purpose: the dashboard held
includes the Freedom Swap balance while the tracking wallet sees only
the reserve, so a gap of a few percent is expected, not a mismatch.
"""

__all__ = [
    "COVERAGE_ABS_TOL",
    "CIRCULATING_REL_TOL",
    "HELD_REL_TOL",
    "MINTED_REL_TOL",
    "RESERVE_ZANO_REL_TOL",
    "compare_all",
    "compare_coverage",
    "compare_held",
    "compare_minted",
    "compare_reserve_zano",
    "compute_chain",
]

MINTED_REL_TOL = 0.001       # 0.1% relative
RESERVE_ZANO_REL_TOL = 0.01  # 1% relative
COVERAGE_ABS_TOL = 0.02      # 0.02 absolute coverage points
HELD_REL_TOL = 0.05          # 5% relative gap (band, not protocol fact)
CIRCULATING_REL_TOL = 0.05   # 5% relative gap (band, not protocol fact)

# Tiny epsilon so a difference that is exactly at a threshold in decimal
# (for example 0.68 - 0.66 = 0.02) is not pushed over it by float noise.
_EPS = 1e-9


def _rel_diff(chain, dashboard):
    """Relative difference of chain vs dashboard, or None when undefined."""
    if dashboard in (None, 0):
        return None
    return (chain - dashboard) / dashboard


def _compare(dashboard, chain, status, bound, diff, diff_label):
    """One comparison row, shared shape for every figure."""
    return {
        "dashboard": dashboard,
        "chain": chain,
        "status": status,
        "bound": bound,
        "diff": diff,
        "diff_label": diff_label,
    }


def compare_minted(dashboard, chain):
    """Minted fUSD: COCOK when the relative difference is at most 0.1%."""
    diff = _rel_diff(chain, dashboard)
    status = "COCOK" if diff is not None and abs(diff) <= MINTED_REL_TOL + _EPS else "SELISIH"
    return _compare(dashboard, chain, status, "exact",
                    (chain - dashboard) if dashboard is not None else None,
                    "relative %.4f%%" % (diff * 100.0) if diff is not None else "n/a")


def compare_reserve_zano(dashboard, chain):
    """Reserve ZANO: COCOK when the relative difference is at most 1%."""
    diff = _rel_diff(chain, dashboard)
    status = "COCOK" if diff is not None and abs(diff) <= RESERVE_ZANO_REL_TOL + _EPS else "SELISIH"
    return _compare(dashboard, chain, status, "lower bound",
                    (chain - dashboard) if dashboard is not None else None,
                    "relative %.4f%%" % (diff * 100.0) if diff is not None else "n/a")


def compare_held(dashboard, chain):
    """Held fUSD: COCOK when the relative gap is at most 5% (band)."""
    if chain is None:
        return _compare(dashboard, None, "UNKNOWN", "lower bound", None, "n/a")
    diff = _rel_diff(chain, dashboard)
    status = "COCOK" if diff is not None and abs(diff) <= HELD_REL_TOL + _EPS else "SELISIH"
    return _compare(dashboard, chain, status, "lower bound",
                    (chain - dashboard) if dashboard is not None else None,
                    "relative %.4f%%" % (diff * 100.0) if diff is not None else "n/a")


def compare_circulating(dashboard, chain):
    """Circulating fUSD: COCOK when the relative gap is at most 5% (band)."""
    if chain is None:
        return _compare(dashboard, None, "UNKNOWN", "upper bound", None, "n/a")
    diff = _rel_diff(chain, dashboard)
    status = "COCOK" if diff is not None and abs(diff) <= CIRCULATING_REL_TOL + _EPS else "SELISIH"
    return _compare(dashboard, chain, status, "upper bound",
                    (chain - dashboard) if dashboard is not None else None,
                    "relative %.4f%%" % (diff * 100.0) if diff is not None else "n/a")


def compare_coverage(dashboard, chain):
    """Coverage: COCOK when the absolute difference is at most 0.02."""
    if chain is None:
        return _compare(dashboard, None, "UNKNOWN", "lower bound", None, "n/a")
    diff = chain - dashboard if dashboard is not None else None
    status = "COCOK" if diff is not None and abs(diff) <= COVERAGE_ABS_TOL + _EPS else "SELISIH"
    return _compare(dashboard, chain, status, "lower bound", diff,
                    "absolute %+.4f" % diff if diff is not None else "n/a")


def compute_chain(minted_chain, held_fusd_chain, reserve_zano_chain, zano_price_usd):
    """Recompute circulating and coverage from chain figures only.

    held_fusd_chain and reserve_zano_chain are lower bounds (see module
    docstring), so circulating_chain is an upper bound and
    coverage_chain is a lower bound. Any of the held/reserve inputs may
    be None when that leg was unavailable; the derived figures are None
    in that case.
    """
    circulating = None
    if minted_chain is not None and held_fusd_chain is not None:
        circulating = minted_chain - held_fusd_chain
    coverage = None
    if circulating and reserve_zano_chain is not None and zano_price_usd:
        coverage = (reserve_zano_chain * zano_price_usd) / circulating
    reserves_usd_chain = None
    if reserve_zano_chain is not None and zano_price_usd:
        reserves_usd_chain = reserve_zano_chain * zano_price_usd
    break_even = None
    if circulating and reserve_zano_chain:
        break_even = circulating / reserve_zano_chain
    return {
        "minted": minted_chain,
        "held_fusd": held_fusd_chain,
        "reserve_zano": reserve_zano_chain,
        "circulating": circulating,
        "coverage": coverage,
        "reserves_usd": reserves_usd_chain,
        "break_even_zano_price": break_even,
        "shortfall_usd": (circulating - reserves_usd_chain)
        if circulating is not None and reserves_usd_chain is not None else None,
    }


def compare_all(dashboard, chain):
    """Compare every figure, dashboard vs chain. Returns a dict of rows."""
    return {
        "minted": compare_minted(dashboard.get("minted"), chain.get("minted")),
        "held_fusd": compare_held(dashboard.get("fusd_held"), chain.get("held_fusd")),
        "circulating": compare_circulating(dashboard.get("circulating"), chain.get("circulating")),
        "reserve_zano": compare_reserve_zano(dashboard.get("reserves_zano"), chain.get("reserve_zano")),
        "coverage": compare_coverage(
            dashboard.get("coverage_recomputed"), chain.get("coverage")),
    }
