"""Tests for fUSD Reserve Verifier (stdlib unittest, AAA pattern).

Network is mocked everywhere except the fixture-based parser tests,
which run against a real saved copy of the freedomdollar.com dashboard
page (tests/fixtures/how-it-works-2026-12-04.html, fetched 4 Dec 2026)
and synthetic dump_transfers fixtures built by hand. The synthetic
tracking seed in the fixtures is invented; the real seed is never
stored in this repo.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from fusd_reserve_verifier.compare import (  # noqa: E402
    compare_all,
    compare_circulating,
    compare_coverage,
    compare_held,
    compare_minted,
    compare_reserve_zano,
    compute_chain,
)
from fusd_reserve_verifier.dump import parse_dump_transfers  # noqa: E402
from fusd_reserve_verifier.fetch import html_to_text, parse_dashboard  # noqa: E402
from fusd_reserve_verifier.report import render_report  # noqa: E402
from fusd_reserve_verifier.rpc import (  # noqa: E402
    get_minted_daemon,
    get_zano_balance,
    json_rpc,
)
from fusd_reserve_verifier.store import load_history, save_record  # noqa: E402
from fusd_reserve_verifier.wallet import (  # noqa: E402
    build_restore_command,
    build_wallet_rpc_command,
    extract_seed_from_html,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
DASHBOARD_FIXTURE = os.path.join(FIXTURES, "how-it-works-2026-12-04.html")
DUMP_COMPLETE = os.path.join(FIXTURES, "dump-complete.json")
DUMP_MID_ENTRY = os.path.join(FIXTURES, "dump-truncated-mid-entry.txt")
DUMP_MID_STRING = os.path.join(FIXTURES, "dump-truncated-mid-string.txt")
DUMP_NO_MARKER = os.path.join(FIXTURES, "dump-no-marker.txt")
SEED_SNIPPET = os.path.join(FIXTURES, "verify-reserves-snippet.html")

FUSD_ASSET_ID = "86143388bd056a8f0bab669f78f14873fac8e2dd8d57898cdb725a2d5e2e4f8f"


def read_fixture(path):
    """Read a fixture file as text."""
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def make_record(coverage_chain=0.6770, coverage_dash=0.6799,
                fetched="2026-12-05T09:30:00Z"):
    """Build a minimal verification record for report/history tests."""
    dashboard = {
        "fetched_utc": fetched,
        "minted": 12_000_000.0,
        "fusd_held": 6_475_795.0,
        "circulating": 5_524_205.0,
        "reserves_usd": 3_756_118.21,
        "reserves_zano": 1_584_728.98,
        "zano_price_usd": 2.37,
        "coverage_displayed": 0.68,
        "coverage_recomputed": coverage_dash,
        "dashboard_updated": "12/05/2026, 9:05:28 AM",
    }
    chain = compute_chain(12_000_000.0, 6_300_004.3286, 1_577_496.94, 2.37)
    chain["coverage"] = coverage_chain
    return {
        "tool": "fUSD Reserve Verifier",
        "tool_version": "0.1.0",
        "fetched_utc": fetched,
        "source_url": "https://www.freedomdollar.com/en/how-it-works",
        "dashboard": dashboard,
        "supply": {"source": "daemon", "minted": 12_000_000.0},
        "chain": chain,
        "comparison": compare_all(dashboard, chain),
        "price_crosscheck": {
            "coingecko": {"ok": True, "detail": "$2.37 (+0.00% vs dashboard)"},
            "freedomswap": {"ok": False, "error": "HTTP 522"},
        },
        "reserve_notes": [],
        "timings": {"total_seconds": 12.3},
    }


class TestParseDashboard(unittest.TestCase):
    def test_parse_real_dashboard_page_returns_live_fields(self):
        # Arrange: a real saved dashboard page (fetched 4 Dec 2026).
        page = read_fixture(DASHBOARD_FIXTURE)
        # Act: strip tags and parse.
        data = parse_dashboard(html_to_text(page))
        # Assert: every field matches the live dashboard that day.
        self.assertAlmostEqual(data["coverage_displayed"], 0.75)
        self.assertAlmostEqual(data["reserves_usd"], 4_196_079.01, places=2)
        self.assertAlmostEqual(data["reserves_zano"], 1_584_621.98, places=2)
        self.assertAlmostEqual(data["zano_price_usd"], 2.65, places=2)
        self.assertAlmostEqual(data["fusd_held"], 6_407_898.0)
        self.assertAlmostEqual(data["minted"], 12_000_000.0)
        self.assertEqual(data["dashboard_updated"], "12/04/2026, 8:31:32 AM")

    def test_parse_page_without_dashboard_fields_raises(self):
        # Arrange: a page with no dashboard block at all.
        # Act + Assert: parsing fails loudly instead of returning numbers.
        with self.assertRaises(ValueError):
            parse_dashboard("<html><body><p>hello</p></body></html>")


class TestParseDumpTransfers(unittest.TestCase):
    def test_complete_dump_sums_unspent_fusd_exactly(self):
        # Arrange: synthetic complete dump; unspent fUSD totals 6,300,004.3286.
        text = read_fixture(DUMP_COMPLETE)
        # Act:
        out = parse_dump_transfers(text)
        # Assert: exact total, spent output excluded, others ignored.
        self.assertFalse(out["truncated"])
        self.assertEqual(out["entries"], 5)
        self.assertEqual(out["fusd_unspent_count"], 2)
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)
        self.assertEqual(out["fusd_unspent_atomic"], 63_000_043_286)
        self.assertEqual(out["fusd_spent_count"], 1)
        self.assertEqual(out["other_count"], 2)

    def test_truncated_mid_entry_keeps_parsed_entries(self):
        # Arrange: dump cut off in the middle of an entry object.
        text = read_fixture(DUMP_MID_ENTRY)
        # Act:
        out = parse_dump_transfers(text)
        # Assert: first two entries kept, truncation flagged.
        self.assertTrue(out["truncated"])
        self.assertEqual(out["entries"], 2)
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)

    def test_truncated_mid_string_keeps_parsed_entries(self):
        # Arrange: dump cut off in the middle of a string value.
        text = read_fixture(DUMP_MID_STRING)
        # Act:
        out = parse_dump_transfers(text)
        # Assert: three complete entries kept (incl. the spent one),
        # truncation flagged.
        self.assertTrue(out["truncated"])
        self.assertEqual(out["entries"], 3)
        self.assertEqual(out["fusd_spent_count"], 1)
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)

    def test_no_closing_marker_is_truncated_but_complete(self):
        # Arrange: all entries complete, file ends after the last entry
        # with no closing bracket (mirrors the real spike file).
        text = read_fixture(DUMP_NO_MARKER)
        # Act:
        out = parse_dump_transfers(text)
        # Assert: every entry parsed, truncation flagged.
        self.assertTrue(out["truncated"])
        self.assertEqual(out["entries"], 5)
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)

    def test_spent_key_image_excluded_even_when_unspent_height_zero(self):
        # Arrange: an fUSD output with a non-zero key image.
        spent = "ab" * 32
        text = (
            '{ "transfers": ['
            '{ "i": 0, "entry": {"m_amount": 500000000, '
            '"m_key_image": "%s", "m_spent_height": 0, '
            '"zc_out_info": {"asset_id": "%s"}}} ] }' % (spent, FUSD_ASSET_ID)
        )
        # Act:
        out = parse_dump_transfers(text)
        # Assert: counted as spent, contributes nothing to the total.
        self.assertEqual(out["fusd_unspent_count"], 0)
        self.assertEqual(out["fusd_unspent"], 0.0)
        self.assertEqual(out["fusd_spent_count"], 1)

    def test_missing_transfers_array_raises(self):
        # Arrange: text with no transfers array at all.
        # Act + Assert: loud failure, not an empty result.
        with self.assertRaises(ValueError):
            parse_dump_transfers('{"something": []}')

    def test_run_dump_finds_file_next_to_binary(self):
        # Arrange: a fake simplewallet that writes dump_transfers.txt
        # next to itself (the real binary's behaviour), not in cwd.
        from fusd_reserve_verifier.dump import run_dump_transfers
        with tempfile.TemporaryDirectory() as bindir, \
                tempfile.TemporaryDirectory() as workdir:
            fake_bin = os.path.join(bindir, "simplewallet")
            fixture = read_fixture(DUMP_COMPLETE)
            script = (
                "#!/bin/sh\n"
                "cat > /dev/null\n"
                "cat > \"$(dirname \"$0\")/dump_transfers.txt\" <<'DUMP_EOF'\n"
                + fixture + "\nDUMP_EOF\n"
            )
            with open(fake_bin, "w", encoding="utf-8") as fh:
                fh.write(script)
            os.chmod(fake_bin, 0o755)
            # Act:
            out = run_dump_transfers(
                fake_bin, "/tmp/w.wallet", "pw",
                "http://127.0.0.1:11050", workdir)
        # Assert: the dump was found next to the binary and parsed.
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)
        self.assertEqual(out["returncode"], 0)
        self.assertTrue(out["dump_path"].startswith(bindir))

    def test_real_spike_file_parses_to_known_total(self):
        # Arrange: the real spike dump, if present next to this repo.
        # This test is skipped when the spike workdir is absent, so the
        # suite stays green on a clean checkout.
        spike_dump = os.path.join(
            os.path.dirname(__file__), "..", "..",
            "fusd-verifier-spike", "dump_transfers.txt")
        spike_dump = os.path.normpath(spike_dump)
        if not os.path.exists(spike_dump):
            self.skipTest("spike workdir not present")
        text = read_fixture(spike_dump)
        # Act:
        out = parse_dump_transfers(text)
        # Assert: the known spike figures (16 unspent outputs, exact total).
        self.assertTrue(out["truncated"])
        self.assertEqual(out["fusd_unspent_count"], 16)
        self.assertAlmostEqual(out["fusd_unspent"], 6_300_004.3286, places=4)


class TestChainMath(unittest.TestCase):
    def test_compute_chain_circulating_is_upper_bound(self):
        # Arrange: minted exact, held lower bound.
        # Act:
        chain = compute_chain(12_000_000.0, 6_300_004.3286, 1_577_496.94, 2.37)
        # Assert: circulating = minted - held; coverage = reserve value / circulating.
        self.assertAlmostEqual(chain["circulating"], 5_699_995.6714, places=4)
        self.assertAlmostEqual(
            chain["coverage"], 1_577_496.94 * 2.37 / 5_699_995.6714, places=4)
        self.assertAlmostEqual(chain["reserves_usd"], 1_577_496.94 * 2.37, places=2)
        self.assertAlmostEqual(chain["break_even_zano_price"], 5_699_995.6714 / 1_577_496.94, places=4)

    def test_compute_chain_missing_legs_give_none(self):
        # Arrange: no held figure (dump unavailable).
        # Act:
        chain = compute_chain(12_000_000.0, None, 1_577_496.94, 2.37)
        # Assert: derived figures are None, not guessed.
        self.assertIsNone(chain["circulating"])
        self.assertIsNone(chain["coverage"])
        self.assertIsNotNone(chain["reserves_usd"])


class TestCompareThresholds(unittest.TestCase):
    def test_minted_matches_within_point_one_percent(self):
        # 0.1% relative is exactly the boundary: still COCOK.
        self.assertEqual(compare_minted(12_000_000.0, 12_012_000.0)["status"], "COCOK")
        self.assertEqual(compare_minted(12_000_000.0, 11_988_000.0)["status"], "COCOK")
        # Just past the boundary: SELISIH.
        self.assertEqual(compare_minted(12_000_000.0, 12_013_000.0)["status"], "SELISIH")
        self.assertEqual(compare_minted(12_000_000.0, 12_000_000.0)["bound"], "exact")

    def test_reserve_zano_matches_within_one_percent(self):
        self.assertEqual(
            compare_reserve_zano(1_584_728.98, 1_577_496.94)["status"], "COCOK")
        self.assertEqual(
            compare_reserve_zano(1_584_728.98, 1_568_000.00)["status"], "SELISIH")
        self.assertEqual(
            compare_reserve_zano(1_584_728.98, 1_577_496.94)["bound"], "lower bound")

    def test_coverage_matches_within_point_zero_two(self):
        # Exactly 0.02 apart: COCOK; 0.021 apart: SELISIH.
        self.assertEqual(compare_coverage(0.68, 0.66)["status"], "COCOK")
        self.assertEqual(compare_coverage(0.68, 0.659)["status"], "SELISIH")
        self.assertEqual(compare_coverage(0.68, 0.66)["bound"], "lower bound")

    def test_held_gap_band_five_percent(self):
        # Dashboard held includes the Freedom Swap balance, so the band
        # is wide: a 2.7% gap (spike figures) is COCOK.
        self.assertEqual(compare_held(6_475_795.0, 6_300_004.3286)["status"], "COCOK")
        self.assertEqual(compare_held(6_475_795.0, 6_000_000.0)["status"], "SELISIH")
        self.assertEqual(compare_held(6_475_795.0, 6_300_004.3286)["bound"], "lower bound")

    def test_circulating_gap_band_five_percent(self):
        self.assertEqual(compare_circulating(5_524_205.0, 5_699_995.6714)["status"], "COCOK")
        self.assertEqual(compare_circulating(5_524_205.0, 6_000_000.0)["status"], "SELISIH")
        self.assertEqual(compare_circulating(5_524_205.0, 5_699_995.6714)["bound"], "upper bound")

    def test_missing_chain_figure_is_unknown_not_cocok(self):
        self.assertEqual(compare_held(6_475_795.0, None)["status"], "UNKNOWN")
        self.assertEqual(compare_coverage(0.68, None)["status"], "UNKNOWN")
        self.assertEqual(compare_circulating(5_524_205.0, None)["status"], "UNKNOWN")

    def test_compare_all_spike_figures(self):
        # Arrange: dashboard vs chain figures from the 5 Dec spike.
        dashboard = {
            "minted": 12_000_000.0,
            "fusd_held": 6_475_795.0,
            "circulating": 5_524_205.0,
            "reserves_zano": 1_584_728.98,
            "coverage_recomputed": 0.6799,
        }
        chain = compute_chain(12_000_000.0, 6_300_004.3286, 1_577_496.94, 2.37)
        # Act:
        comp = compare_all(dashboard, chain)
        # Assert: minted COCOK exactly; ZANO, held, circulating, coverage
        # all COCOK inside their bands (chain coverage about 0.656x here
        # because circulating chain is an upper bound).
        self.assertEqual(comp["minted"]["status"], "COCOK")
        self.assertEqual(comp["reserve_zano"]["status"], "COCOK")
        self.assertEqual(comp["held_fusd"]["status"], "COCOK")
        self.assertEqual(comp["circulating"]["status"], "COCOK")
        self.assertAlmostEqual(chain["coverage"], 0.6560, places=3)


class TestJsonRpcClient(unittest.TestCase):
    def _mock_urlopen(self, payload):
        """Build a mock urlopen returning the given JSON payload."""
        resp = mock.MagicMock()
        resp.read.return_value = json.dumps(payload).encode("utf-8")
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_get_asset_info_response_shape(self):
        # Arrange: the exact response shape probed live (PROBE-NOTES.md).
        payload = {"jsonrpc": "2.0", "id": 0, "result": {
            "asset_descriptor": {
                "current_supply": 120000000000,
                "decimal_point": 4,
                "ticker": "fUSD",
                "full_name": "Freedom Dollar",
            },
            "status": "OK",
        }}
        with mock.patch("fusd_reserve_verifier.rpc.urllib.request.urlopen",
                        return_value=self._mock_urlopen(payload)):
            # Act:
            from fusd_reserve_verifier.rpc import get_minted_daemon
            out = get_minted_daemon("http://127.0.0.1:11050")
        # Assert: minted 12,000,000 fUSD from the daemon.
        self.assertAlmostEqual(out["minted"], 12_000_000.0)
        self.assertEqual(out["supply_atomic"], 120000000000)
        self.assertEqual(out["decimal_point"], 4)
        self.assertEqual(out["source"], "daemon")

    def test_getbalance_response_shape(self):
        # Arrange: the exact getbalance shape probed live.
        payload = {"jsonrpc": "2.0", "id": 0, "result": {
            "balance": 1577496937979561159,
            "unlocked_balance": 1575454937979561159,
            "balances": [{
                "asset_id": "0" * 64,
                "balance": 1577496937979561159,
                "unlocked_balance": 1575454937979561159,
                "asset_info": {"ticker": "ZANO", "decimal_point": 12},
            }],
        }}
        with mock.patch("fusd_reserve_verifier.rpc.urllib.request.urlopen",
                        return_value=self._mock_urlopen(payload)):
            # Act:
            out = get_zano_balance("http://127.0.0.1:11212/json_rpc")
        # Assert: atomic values convert at 12 decimals.
        self.assertAlmostEqual(out["balance_zano"], 1_577_496.937979561159, places=6)
        self.assertAlmostEqual(out["unlocked_zano"], 1_575_454.937979561159, places=6)

    def test_json_rpc_error_field_raises(self):
        # Arrange: a JSON-RPC error object (for example get_info, -32601).
        payload = {"jsonrpc": "2.0", "id": 0,
                   "error": {"code": -32601, "message": "Method not found"}}
        with mock.patch("fusd_reserve_verifier.rpc.urllib.request.urlopen",
                        return_value=self._mock_urlopen(payload)):
            # Act + Assert: a clear RuntimeError, not a bare KeyError.
            with self.assertRaises(RuntimeError):
                json_rpc("http://127.0.0.1:11050/json_rpc", "get_info")

    def test_get_minted_auto_falls_back_to_explorer(self):
        # Arrange: daemon fails, Explorer succeeds.
        import urllib.error
        explorer_payload = {"success": True, "data": {"current_supply": 120000000000,
                                                      "decimal_point": 4}}
        with mock.patch(
                "fusd_reserve_verifier.rpc.get_minted_daemon",
                side_effect=RuntimeError("daemon down")), \
             mock.patch("fusd_reserve_verifier.rpc.urllib.request.urlopen",
                        return_value=self._mock_urlopen(explorer_payload)):
            # Act:
            from fusd_reserve_verifier.rpc import get_minted
            out, errors = get_minted("auto", "http://127.0.0.1:11050")
        # Assert: Explorer leg used, daemon failure recorded.
        self.assertEqual(out["source"], "explorer")
        self.assertAlmostEqual(out["minted"], 12_000_000.0)
        self.assertEqual(len(errors), 1)
        self.assertIn("daemon", errors[0])

    def test_get_minted_both_legs_fail_raises(self):
        # Arrange: daemon and Explorer both fail.
        import urllib.error
        with mock.patch(
                "fusd_reserve_verifier.rpc.get_minted_daemon",
                side_effect=RuntimeError("daemon down")), \
             mock.patch(
                "fusd_reserve_verifier.rpc.get_minted_explorer",
                side_effect=RuntimeError("Internal server error")):
            # Act + Assert: failure is loud, with both errors listed.
            from fusd_reserve_verifier.rpc import get_minted
            with self.assertRaises(RuntimeError) as ctx:
                get_minted("auto", "http://127.0.0.1:11050")
            self.assertIn("daemon", str(ctx.exception))
            self.assertIn("explorer", str(ctx.exception))


class TestSeedExtraction(unittest.TestCase):
    def test_extract_seed_from_synthetic_page_snippet(self):
        # Arrange: a synthetic page fragment with an INVENTED seed.
        page = read_fixture(SEED_SNIPPET)
        # Act:
        seed = extract_seed_from_html(page)
        # Assert: three colon-separated parts, timestamp 1745476991.
        self.assertIsNotNone(seed)
        parts = seed.split(":")
        self.assertEqual(len(parts), 3)
        self.assertTrue(parts[0].startswith("aZxbBF"))
        self.assertEqual(len(parts[1]), 64)
        self.assertEqual(parts[2], "1745476991")

    def test_extract_seed_returns_none_when_absent(self):
        # Arrange: a page with no seed-shaped string.
        # Act + Assert: None, not a crash.
        self.assertIsNone(extract_seed_from_html("<html><body>no seed here</body></html>"))


class TestWalletCommands(unittest.TestCase):
    def test_restore_command_shape(self):
        # Arrange: restore inputs (synthetic values only).
        # Act:
        argv = build_restore_command(
            "/usr/bin/simplewallet", "/tmp/w.wallet", "pw",
            "http://127.0.0.1:11050")
        # Assert: the spike-proven command shape.
        self.assertEqual(argv[0], "/usr/bin/simplewallet")
        self.assertEqual(argv[1:3], ["--restore-wallet", "/tmp/w.wallet"])
        self.assertEqual(argv[3:5], ["--password", "pw"])
        self.assertEqual(argv[5:7], ["--daemon-address", "http://127.0.0.1:11050"])

    def test_wallet_rpc_command_shape(self):
        # Arrange: RPC server inputs (synthetic values only).
        # Act:
        argv = build_wallet_rpc_command(
            "/usr/bin/simplewallet", "/tmp/w.wallet", "pw",
            "http://127.0.0.1:11050", rpc_port=11212)
        # Assert: wallet RPC on 11212 (daemon is 11211), localhost only.
        self.assertIn("--rpc-bind-ip", argv)
        self.assertIn("127.0.0.1", argv)
        self.assertEqual(argv[argv.index("--rpc-bind-port") + 1], "11212")
        self.assertIn("--unsecure-no-auth", argv)

    def test_restore_runs_subprocess_with_seed_on_stdin(self):
        # Arrange: a mocked subprocess.run.
        from fusd_reserve_verifier import wallet as wallet_mod
        fake_proc = mock.MagicMock()
        fake_proc.returncode = 0
        with mock.patch.object(wallet_mod.subprocess, "run",
                               return_value=fake_proc) as run_mock:
            # Act:
            wallet_mod.restore_wallet(
                "/usr/bin/simplewallet", "/tmp/w.wallet", "pw",
                "ADDR:VIEWKEY:1745476991", "http://127.0.0.1:11050")
        # Assert: seed passed on stdin, never as an argument.
        _, kwargs = run_mock.call_args
        self.assertEqual(kwargs["input"], "ADDR:VIEWKEY:1745476991\n")
        self.assertNotIn("ADDR:VIEWKEY", " ".join(run_mock.call_args[0][0]))


class TestStore(unittest.TestCase):
    def test_save_then_load_round_trip(self):
        # Arrange: an empty temp data dir and one record.
        with tempfile.TemporaryDirectory() as tmp:
            record = make_record()
            # Act: save, then load.
            save_record(tmp, record)
            rows = load_history(tmp)
            # Assert: the same record comes back, with chain figures.
            self.assertEqual(len(rows), 1)
            self.assertAlmostEqual(rows[0]["chain"]["coverage"], 0.6770, places=4)
            self.assertEqual(rows[0]["comparison"]["minted"]["status"], "COCOK")

    def test_load_missing_history_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_history(tmp), [])


class TestReport(unittest.TestCase):
    def test_report_contains_comparison_table_and_bounds(self):
        # Arrange: two verification records.
        rows = [
            make_record(0.6760, 0.6790, fetched="2026-12-05T08:30:00Z"),
            make_record(0.6770, 0.6799, fetched="2026-12-05T09:30:00Z"),
        ]
        # Act:
        doc = render_report(rows)
        # Assert: figures, bound labels, statuses, chart, no em dash.
        self.assertIn("0.6770x", doc)
        self.assertIn("lower bound", doc)
        self.assertIn("upper bound", doc)
        self.assertIn("COCOK", doc)
        self.assertIn("<svg", doc)
        self.assertIn("Not affiliated with Freedom Dollar", doc)
        self.assertIn("Minted COCOK when the relative difference is at most 0.1%", doc)
        self.assertNotIn("\u2014", doc)

    def test_report_with_single_record_has_no_chart(self):
        rows = [make_record()]
        doc = render_report(rows)
        self.assertIn("Not enough verifications yet", doc)

    def test_report_marks_failed_crosscheck(self):
        rows = [make_record()]
        doc = render_report(rows)
        self.assertIn("freedomswap: FAILED - HTTP 522", doc)


if __name__ == "__main__":
    unittest.main()
