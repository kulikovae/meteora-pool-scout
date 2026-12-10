import io
import json
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import FakeHttp, dexscreener_handler, load_fixture, rugcheck_handler

from pool_scout import cli, dexscreener, meteora, rugcheck
from pool_scout.config import ConfigError, load_config
from pool_scout.fmt import hours, pct, short_addr, signed_pct, table, usd

ROOT = Path(__file__).resolve().parent.parent


def fake_apis(stack: ExitStack) -> dict[str, FakeHttp]:
    """Patch every API client with fixture-backed fakes."""
    fakes = {
        "meteora": FakeHttp({meteora.API_URL: load_fixture("meteora_pools.json")}),
        "dexscreener": FakeHttp({dexscreener.API_URL: dexscreener_handler}),
        "rugcheck": FakeHttp({rugcheck.API_URL: rugcheck_handler}),
    }
    stack.enter_context(mock.patch.object(meteora, "_default_get_json", fakes["meteora"]))
    stack.enter_context(mock.patch.object(dexscreener, "_default_get_json", fakes["dexscreener"]))
    stack.enter_context(mock.patch.object(rugcheck, "_default_get_json", fakes["rugcheck"]))
    stack.enter_context(mock.patch("pool_scout.rugcheck.time.sleep"))
    return fakes


class FormatTest(unittest.TestCase):
    def test_usd(self):
        self.assertEqual(usd(1_234_567), "$1.2M")
        self.assertEqual(usd(15_000), "$15.0K")
        self.assertEqual(usd(950), "$950")
        self.assertEqual(usd(None), "-")

    def test_pct_and_addr(self):
        self.assertEqual(pct(12.345), "12.3%")
        self.assertEqual(signed_pct(-35.2), "-35%")
        self.assertEqual(short_addr("ABCDEFGHIJKLMNOP"), "ABCD..MNOP")

    def test_hours(self):
        self.assertEqual(hours(0.5), "30m")
        self.assertEqual(hours(5), "5h")
        self.assertEqual(hours(72), "3d")
        self.assertEqual(hours(None), "-")

    def test_table_alignment(self):
        out = table(["a", "b"], [["x", 1], ["yy", 22]], align="lr").splitlines()
        self.assertEqual(out[0], "a    b")
        self.assertEqual(out[2], "x    1")
        self.assertEqual(out[3], "yy  22")


class ConfigTest(unittest.TestCase):
    def test_example_config_loads(self):
        cfg = load_config(ROOT / "pool-scout.example.toml")
        self.assertEqual(cfg.scan.quote, "SOL")
        self.assertEqual(cfg.score.w_fee_pace, 0.40)

    def test_unknown_key_is_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write("[scan]\nmin_tvll = 5\n")
        self.addCleanup(Path(fh.name).unlink)
        with self.assertRaises(ConfigError):
            load_config(fh.name)


class ScanCommandTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> tuple[str, dict[str, FakeHttp]]:
        out, _, fakes = self.run_cli_full(*argv)
        return out, fakes

    def run_cli_full(self, *argv: str) -> tuple[str, str, dict[str, FakeHttp]]:
        out, err = io.StringIO(), io.StringIO()
        with ExitStack() as stack:
            fakes = fake_apis(stack)
            stack.enter_context(redirect_stdout(out))
            stack.enter_context(redirect_stderr(err))
            code = cli.main(["--config", str(ROOT / "pool-scout.example.toml"), *argv])
        self.assertEqual(code, 0)
        return out.getvalue(), err.getvalue(), fakes

    @staticmethod
    def rows(out: str) -> list[str]:
        return [line for line in out.splitlines() if line[:1].isdigit()]

    def test_default_sort_is_score(self):
        out, fakes = self.run_cli("scan", "--no-risk")
        rows = self.rows(out)
        self.assertTrue(rows[0].startswith("1  NEWCOIN-SOL"))
        self.assertIn("dump -35%", rows[0])
        self.assertIn("https://app.meteora.ag/dlmm/PoolBonkx", out)
        self.assertNotIn("SCAM-SOL", out)
        self.assertEqual(len(fakes["dexscreener"].calls), 1)
        self.assertEqual(fakes["rugcheck"].calls, [])

    def test_fee24_sort(self):
        out, _ = self.run_cli("scan", "--sort", "fee24", "--min-volume", "0", "--no-risk")
        self.assertEqual([r.split()[1] for r in self.rows(out)], ["NEWCOIN-SOL", "BONKX-SOL", "WIF-SOL", "SOL-USDC"])

    def test_json_output_and_pace_sort(self):
        out, _ = self.run_cli("scan", "--json", "--sort", "pace", "--top", "2")
        data = json.loads(out)
        self.assertEqual([p["pool"]["name"] for p in data], ["BONKX-SOL", "WIF-SOL"])  # NEWCOIN is a rug risk
        self.assertEqual(data[0]["market"]["pairs"], 2)
        self.assertEqual(data[0]["risk"]["score_normalised"], 9)

    def test_rug_risks_are_excluded_and_reported(self):
        out, err, fakes = self.run_cli_full("scan", "--show-excluded")
        rows = self.rows(out)
        self.assertEqual([r.split()[1] for r in rows], ["BONKX-SOL", "SOL-USDC", "WIF-SOL"])
        self.assertIn("rug: 2 warn", rows[0])
        self.assertIn("rug: unchecked", rows[2])  # RugCheck has no report for WIF
        self.assertIn("NEWCOIN-SOL", err)
        self.assertIn("freeze authority enabled", err)
        self.assertEqual(len(fakes["rugcheck"].calls), 3)  # USDC is never sent

    def test_no_market_data_skips_dexscreener(self):
        out, fakes = self.run_cli("scan", "--no-market-data", "--min-mcap", "1000000", "--no-risk")
        self.assertEqual(fakes["dexscreener"].calls, [])
        self.assertNotIn("NEWCOIN-SOL", out)  # $400K market cap from Meteora token data


if __name__ == "__main__":
    unittest.main()
