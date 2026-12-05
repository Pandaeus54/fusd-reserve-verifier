"""Dashboard snapshot math: coverage recomputation and status.

Coverage ratio, as published on the Zano forum:
  coverage = (ZANO reserves x ZANO spot price) / circulating fUSD
  circulating fUSD = minted fUSD - fUSD held in the reserve wallet

Alert thresholds are this tool operator's own watch levels. No
protocol-published minimum collateral ratio exists, so they must never
be presented as protocol facts.

Adapted from fUSD Watch v0.1.0 (same formulas, same thresholds) so the
dashboard side of the comparison is computed identically in both tools.
"""

__all__ = [
    "CRITICAL_COVERAGE",
    "TIMELINE_EVENTS",
    "WARN_COVERAGE",
    "derive",
    "fmt_num",
    "fmt_usd",
    "status_of",
]

WARN_COVERAGE = 1.10
CRITICAL_COVERAGE = 1.00

# Timeline events worth marking on the report. Facts only, from the
# official Zano blog and Monthly Update #24 (Nov 2026).
TIMELINE_EVENTS = [
    ("2026-09-25", "Gateway Addresses flaw found; illegal minting discovered"),
    ("2026-09-27", "Emergency release v2.2.3.600 (HF7); chain resumed from block 3,833,000"),
    ("2026-10-01", "Official fUSD incident write-up published"),
    ("2026-11-12", "Zano Path Forward: Gateway re-implementation planned for Q1 2027"),
    ("2026-12-01", "Zano Quest launched"),
    ("2026-12-05", "Tracking wallet spike: reserve ZANO and fUSD verified on chain (lower bound)"),
]


def fmt_usd(value):
    """Format a number as dollars, for example $4,188,171.75."""
    return "$%s" % format(value, ",.2f")


def fmt_num(value):
    """Format a number with thousands separators and two decimals."""
    return format(value, ",.2f")


def fmt_fusd(value):
    """Format an fUSD amount with four decimals (fUSD has 4 decimals)."""
    return format(value, ",.4f")


def derive(snapshot):
    """Recompute dashboard coverage and related figures from parsed fields.

    The dashboard rounds circulating supply ("5.6M") but shows minted and
    fUSD held precisely, so minted minus held is the more exact
    circulating figure whenever both are available. The displayed value
    is kept as a cross-check.
    """
    if snapshot.get("minted") is not None and snapshot.get("fusd_held") is not None:
        derived = snapshot["minted"] - snapshot["fusd_held"]
        if snapshot.get("circulating") is not None and abs(derived - snapshot["circulating"]) > 1.0:
            snapshot["circulating_displayed"] = snapshot["circulating"]
        snapshot["circulating"] = derived
        snapshot["circulating_derived"] = True
    circulating = snapshot.get("circulating")
    reserves_usd = snapshot["reserves_usd"]
    reserves_zano = snapshot["reserves_zano"]
    snapshot["coverage_recomputed"] = reserves_usd / circulating if circulating else None
    displayed = snapshot.get("coverage_displayed")
    if displayed is not None and snapshot["coverage_recomputed"] is not None:
        snapshot["coverage_diff"] = round(snapshot["coverage_recomputed"] - displayed, 4)
    snapshot["break_even_zano_price"] = circulating / reserves_zano if reserves_zano else None
    snapshot["shortfall_usd"] = circulating - reserves_usd
    snapshot["reserve_ratio_pct"] = (reserves_usd / circulating * 100.0) if circulating else None
    return snapshot


def status_of(coverage):
    """One-line status for a coverage ratio."""
    if coverage is None:
        return "UNKNOWN"
    if coverage < CRITICAL_COVERAGE:
        return "CRITICAL - reserves below circulating fUSD"
    if coverage < WARN_COVERAGE:
        return "WARNING - thin buffer above 1.00x"
    return "OK - reserves above circulating fUSD"
