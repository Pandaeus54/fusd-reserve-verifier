"""fUSD Reserve Verifier - verify the Freedom Dollar (fUSD) reserve
against the Zano chain, independently of the official dashboard.

Public API: verify, fetch_snapshot, derive, render_report.
See README.md for usage.
"""

from fusd_reserve_verifier.compare import compare_all, compute_chain
from fusd_reserve_verifier.fetch import fetch_snapshot
from fusd_reserve_verifier.report import render_report
from fusd_reserve_verifier.snapshot import derive

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "compare_all",
    "compute_chain",
    "derive",
    "fetch_snapshot",
    "render_report",
]
