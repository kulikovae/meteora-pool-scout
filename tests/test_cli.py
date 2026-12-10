import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import FakeHttp, load_fixture

from pool_scout import cli, meteora
from pool_scout.config import ConfigError, load_config
from pool_scout.fmt import pct, short_addr, table, usd

ROOT = Path(__file__).resolve().parent.parent


def meteora_http() -> FakeHttp:
    return FakeHttp({meteora.API_URL: load_fixture("meteora_pools.json")})


class FormatTest(unittest.TestCase):
    def test_usd(self):
        self.assertEqual(usd(1_234_567), "$1.2M")
        self.assertEqual(usd(15_000), "$15.0K")
        self.assertEqual(usd(950), "$950")
        self.assertEqual(usd(None), "-")

    def test_pct_and_addr(self):
        self.assertEqual(pct(12.345), "12.3%")
        self.assertEqual(short_addr("ABCDEFGHIJKLMNOP"), "ABCD..MNOP")

    def test_table_alignment(self):
        out = table(["a", "b"], [["x", 1], ["yy", 22]], align="lr").splitlines()
        self.assertEqual(out[0], "a    b")
        self.assertEqual(out[2], "x    1")
        self.assertEqual(out[3], "yy  22")


class ConfigTest(unittest.TestCase):
    def test_example_config_loads(self):
        cfg = load_config(ROOT / "pool-scout.example.toml")
        self.assertEqual(cfg.scan.quote, "SOL")

    def test_unknown_key_is_rejected(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as fh:
            fh.write("[scan]\nmin_tvll = 5\n")
        self.addCleanup(Path(fh.name).unlink)
        with self.assertRaises(ConfigError):
            load_config(fh.name)


class ScanCommandTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> str:
        buf = io.StringIO()
        with mock.patch.object(meteora, "_default_get_json", meteora_http()), redirect_stdout(buf):
            code = cli.main(["--config", str(ROOT / "pool-scout.example.toml"), *argv])
        self.assertEqual(code, 0)
        return buf.getvalue()

    def test_table_output_sorted_by_fee_yield(self):
        out = self.run_cli("scan", "--min-volume", "0")
        lines = [line for line in out.splitlines() if line[:1].isdigit()]
        self.assertTrue(lines[0].startswith("1  NEWCOIN-SOL"))
        self.assertIn("https://app.meteora.ag/dlmm/PoolBonkx", out)
        self.assertNotIn("SCAM-SOL", out)

    def test_json_output_and_pace_sort(self):
        data = json.loads(self.run_cli("scan", "--json", "--sort", "pace", "--top", "2"))
        self.assertEqual([p["name"] for p in data], ["NEWCOIN-SOL", "BONKX-SOL"])


if __name__ == "__main__":
    unittest.main()
