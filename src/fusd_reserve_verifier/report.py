"""Static HTML report rendering (no server, no JavaScript needed).

The report shows the latest verification as a dashboard-vs-chain
comparison table with a COCOK / SELISIH status per figure, the bound
label of every chain figure (lower bound / upper bound / exact), the
thresholds that decide the status, and the full verification history.
"""

import html

from fusd_reserve_verifier.compare import (
    COVERAGE_ABS_TOL,
    CIRCULATING_REL_TOL,
    HELD_REL_TOL,
    MINTED_REL_TOL,
    RESERVE_ZANO_REL_TOL,
)
from fusd_reserve_verifier.fetch import FUSD_ASSET_ID, utcnow_iso
from fusd_reserve_verifier.snapshot import TIMELINE_EVENTS, fmt_fusd, fmt_num, fmt_usd, status_of

__all__ = ["render_report", "svg_chart", "write_report"]


def _fmt(value, kind):
    """Format a comparison value, or "-" when unavailable."""
    if value is None:
        return "-"
    if kind == "usd":
        return fmt_usd(value)
    if kind == "fusd":
        return fmt_fusd(value)
    if kind == "zano":
        return fmt_num(value)
    if kind == "coverage":
        return "%.4fx" % value
    return str(value)


def comparison_rows(record):
    """Build the (figure, dashboard, chain, bound, status) table rows."""
    comp = record.get("comparison", {})
    chain = record.get("chain", {})
    dashboard = record.get("dashboard", {})
    specs = [
        ("Minted fUSD", "minted", "fusd"),
        ("fUSD held in reserve wallet", "held_fusd", "fusd"),
        ("Circulating fUSD", "circulating", "fusd"),
        ("Reserve ZANO", "reserve_zano", "zano"),
        ("Coverage ratio", "coverage", "coverage"),
    ]
    rows = []
    for label, key, kind in specs:
        row = comp.get(key, {})
        rows.append((
            label,
            _fmt(dashboard.get(key if key != "held_fusd" else "fusd_held"), kind)
            if key != "coverage" else _fmt(dashboard.get("coverage_recomputed"), kind),
            _fmt(chain.get(key), kind),
            row.get("bound", "-"),
            row.get("status", "UNKNOWN"),
        ))
    return rows


def svg_chart(rows, width=720, height=220):
    """Inline SVG line chart of chain coverage over time."""
    pts = [
        (r["fetched_utc"], r["chain"]["coverage"])
        for r in rows
        if r.get("chain", {}).get("coverage") is not None
    ]
    if len(pts) < 2:
        return "<p>Not enough verifications yet for a chart (need at least 2 checks with chain coverage).</p>"
    values = [v for _, v in pts]
    lo = min(min(values), 1.0) - 0.05
    hi = max(max(values), 1.0) + 0.05
    span = hi - lo or 1.0
    step_x = width / max(len(pts) - 1, 1)
    coords = []
    for i, (_, v) in enumerate(pts):
        x = 40 + i * step_x * 0.85
        y = 10 + (hi - v) / span * (height - 40)
        coords.append((x, y))
    poly = " ".join("%.1f,%.1f" % (x, y) for x, y in coords)
    y1 = 10 + (hi - 1.0) / span * (height - 40)
    circles = "".join(
        '<circle cx="%.1f" cy="%.1f" r="3" fill="#1a5fb4"/>' % (x, y) for x, y in coords)
    labels = "".join(
        '<text x="%.1f" y="%.1f" font-size="10" fill="#555">%.2f</text>' % (x, y - 8, v)
        for (x, y), (_, v) in zip(coords, pts))
    first = pts[0][0][:10]
    last = pts[-1][0][:10]
    return (
        '<svg width="%d" height="%d" viewBox="0 0 %d %d" xmlns="http://www.w3.org/2000/svg">'
        '<line x1="40" y1="%.1f" x2="%d" y2="%.1f" stroke="#888" stroke-dasharray="4 3"/>'
        '<text x="42" y="%.1f" font-size="10" fill="#888">coverage 1.00x</text>'
        '<polyline points="%s" fill="none" stroke="#1a5fb4" stroke-width="2"/>%s%s'
        '<text x="40" y="%d" font-size="10" fill="#555">%s</text>'
        '<text x="%d" y="%d" font-size="10" fill="#555" text-anchor="end">%s</text>'
        '</svg>'
        % (width + 40, height, width + 40, height, y1, width + 30, y1, y1 - 4,
           poly, circles, labels, height - 4, first, width + 30, height - 4, last)
    )


def render_report(rows):
    """Render the full HTML report document for stored verifications."""
    latest = rows[-1]
    chain = latest.get("chain", {})
    dashboard = latest.get("dashboard", {})
    cov = chain.get("coverage")
    status = status_of(cov)
    esc = html.escape
    comp_html = ""
    for label, dash, ch, bound, st in comparison_rows(latest):
        cls = "ok" if st == "COCOK" else ("bad" if st == "SELISIH" else "unknown")
        comp_html += (
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            '<td class="%s">%s</td></tr>'
            % (esc(label), esc(dash), esc(ch), esc(bound), cls, esc(st))
        )
    history_rows = ""
    for row in reversed(rows):
        c = row.get("chain", {})
        d = row.get("dashboard", {})
        comp = row.get("comparison", {})
        history_rows += (
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
            % (
                esc(row["fetched_utc"]),
                _fmt(c.get("coverage"), "coverage"),
                _fmt(d.get("coverage_recomputed"), "coverage"),
                esc(comp.get("coverage", {}).get("status", "-")),
                _fmt(c.get("reserve_zano"), "zano"),
                _fmt(c.get("circulating"), "fusd"),
            )
        )
    events_html = "".join(
        "<li><strong>%s</strong> - %s</li>" % (esc(d), esc(e)) for d, e in TIMELINE_EVENTS)
    cross = latest.get("price_crosscheck", {})
    cross_html = ""
    if cross:
        for name in ("coingecko", "freedomswap"):
            entry = cross.get(name, {})
            if entry.get("ok"):
                cross_html += "<li>%s: %s</li>" % (
                    esc(name), esc(str(entry.get("detail", ""))))
            else:
                cross_html += "<li>%s: FAILED - %s</li>" % (
                    esc(name), esc(str(entry.get("error", ""))))
    else:
        cross_html = "<li>No price cross-check recorded.</li>"
    supply = latest.get("supply", {})
    minted_note = "Minted (chain) came from %s." % esc(supply.get("source", "unknown"))
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>fUSD Reserve Verifier - dashboard vs chain report</title>
<style>
body { font-family: system-ui, sans-serif; max-width: 900px; margin: 2em auto; padding: 0 1em; color: #222; }
h1 { font-size: 1.6em; } h2 { font-size: 1.2em; margin-top: 1.5em; }
table { border-collapse: collapse; width: 100%%; font-size: 0.9em; }
th, td { border: 1px solid #ccc; padding: 4px 8px; text-align: right; }
th:first-child, td:first-child { text-align: left; }
td.ok { color: #2e7d32; font-weight: bold; }
td.bad { color: #b3261e; font-weight: bold; }
td.unknown { color: #888; }
.big { font-size: 2em; font-weight: bold; }
.muted { color: #555; font-size: 0.9em; }
</style>
</head>
<body>
<h1>fUSD Reserve Verifier - dashboard vs chain report</h1>
<p class="muted">Community verification tool. Not affiliated with Freedom Dollar or Zano.
Dashboard source: freedomdollar.com. Chain sources: Zano daemon RPC (supply) and the
public tracking wallet (reserves). Report generated %s from %d verification(s).</p>
<h2>Latest verification (%s)</h2>
<p><span class="big">%s</span> coverage ratio (chain, lower bound) - %s</p>
<p>Dashboard displays %s and recomputes to %s. Break-even ZANO price (chain):
%s. Reserves (chain, lower bound): %s (%s ZANO x %s). Circulating fUSD (chain,
upper bound): %s. %s</p>
<h2>Dashboard vs chain</h2>
<table>
<tr><th>Figure</th><th>Dashboard</th><th>Chain</th><th>Chain bound</th><th>Status</th></tr>
%s
</table>
<h2>Thresholds (operator bands, not protocol facts)</h2>
<ul>
<li>Minted COCOK when the relative difference is at most %.1f%%.</li>
<li>Reserve ZANO COCOK when the relative difference is at most %.0f%%.</li>
<li>Coverage COCOK when the absolute difference is at most %.2f.</li>
<li>Held fUSD and circulating COCOK when the relative gap is at most %.0f%%.</li>
</ul>
<h2>Price cross-check</h2>
<ul>%s</ul>
<h2>Chain coverage trend (lower bound)</h2>
%s
<h2>History</h2>
<table>
<tr><th>Verified (UTC)</th><th>Coverage chain</th><th>Coverage dashboard</th>
<th>Coverage status</th><th>Reserve ZANO chain</th><th>Circulating chain</th></tr>
%s
</table>
<h2>Timeline (official events)</h2>
<ul>%s</ul>
<h2>How the chain figures are computed</h2>
<p>circulating (chain) = minted (chain) - fUSD held (chain). coverage (chain) =
(reserve ZANO (chain) x dashboard ZANO price) / circulating (chain). The dashboard
ZANO price is used for both sides so the coverage figures are comparable; the price
itself is cross-checked against CoinGecko and Freedom Swap.</p>
<p class="muted">Why the chain figures are bounds, not exact numbers: the tracking wallet
scans only from the seed restore timestamp (23 Apr 2025), so outputs received before
that are invisible to it, and the dashboard held figure also includes the Freedom Swap
balance, which the tracking wallet does not see. The wallet therefore shows a LOWER
BOUND for held ZANO, held fUSD, and coverage, and an UPPER BOUND for circulating.
If the lower-bound coverage already covers circulating, that is strong evidence; if
it shows less, the true reserve may still be higher. The dashboard numbers are
self-reported by the Freedom Dollar project; no formal audit of fUSD exists (per the
project FAQ). Nothing here is financial advice.</p>
<p class="muted">fUSD asset ID (Zano): %s. This is fUSD on Zano, not FUSD on Flow.</p>
</body>
</html>
""" % (
        esc(utcnow_iso()),
        len(rows),
        esc(latest["fetched_utc"]),
        _fmt(cov, "coverage"),
        esc(status),
        _fmt(dashboard.get("coverage_displayed"), "coverage"),
        _fmt(dashboard.get("coverage_recomputed"), "coverage"),
        _fmt(chain.get("break_even_zano_price"), "usd"),
        _fmt(chain.get("reserves_usd"), "usd"),
        _fmt(chain.get("reserve_zano"), "zano"),
        _fmt(dashboard.get("zano_price_usd"), "usd"),
        _fmt(chain.get("circulating"), "fusd"),
        minted_note,
        comp_html,
        MINTED_REL_TOL * 100.0,
        RESERVE_ZANO_REL_TOL * 100.0,
        COVERAGE_ABS_TOL,
        HELD_REL_TOL * 100.0,
        cross_html,
        svg_chart(rows),
        history_rows,
        events_html,
        FUSD_ASSET_ID,
    )


def write_report(rows, out_path):
    """Write the rendered report to a file. Returns the path."""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(render_report(rows))
    return out_path
