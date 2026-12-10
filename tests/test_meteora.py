import unittest

from helpers import FakeHttp, load_fixture

from pool_scout import meteora
from pool_scout.meteora import SOL_MINT, USDC_MINT, Pool


def fixture_pools() -> list[Pool]:
    return [Pool.from_api(raw) for raw in load_fixture("meteora_pools.json")["data"]]


class ParsePoolTest(unittest.TestCase):
    def setUp(self):
        self.pools = {p.name: p for p in fixture_pools()}

    def test_parses_core_fields(self):
        pool = self.pools["BONKX-SOL"]
        self.assertEqual(pool.bin_step, 100)
        self.assertEqual(pool.base_fee_pct, 1.0)
        self.assertEqual(pool.tvl, 120000)
        self.assertEqual(pool.token_x.symbol, "BONKX")
        self.assertEqual(pool.token_x.holders, 5400)
        self.assertTrue(pool.token_x.freeze_authority_disabled)
        self.assertEqual(pool.volume["24h"], 2400000)

    def test_missing_name_falls_back_to_symbols(self):
        self.assertIn("NEWCOIN-SOL", self.pools)

    def test_string_numbers_are_parsed(self):
        self.assertEqual(self.pools["NEWCOIN-SOL"].tvl, 15000.0)

    def test_fee_yield_uses_api_ratio(self):
        self.assertAlmostEqual(self.pools["BONKX-SOL"].fee_yield("24h"), 20.0)

    def test_fee_yield_falls_back_to_fees_over_tvl(self):
        self.assertAlmostEqual(self.pools["NEWCOIN-SOL"].fee_yield("24h"), 40.0)

    def test_fee_pace_extrapolates_last_hour(self):
        self.assertAlmostEqual(self.pools["BONKX-SOL"].fee_pace(), 36.0)

    def test_base_token_is_the_non_quote_side(self):
        self.assertEqual(self.pools["BONKX-SOL"].base_token(SOL_MINT).symbol, "BONKX")
        self.assertEqual(self.pools["SOL-USDC"].base_token(SOL_MINT).symbol, "USDC")

    def test_age_handles_seconds_and_milliseconds(self):
        now = 1765400000 + 7200
        self.assertAlmostEqual(self.pools["NEWCOIN-SOL"].age_hours(now), 2.0)
        self.assertAlmostEqual(self.pools["BONKX-SOL"].age_hours(now), (now - 1765000000) / 3600)
        self.assertIsNone(self.pools["SCAM-SOL"].age_hours(now))

    def test_malformed_token_does_not_crash(self):
        pool = Pool.from_api({"address": "X", "token_x": None, "token_y": "oops"})
        self.assertEqual(pool.name, "?-?")
        self.assertEqual(pool.fee_yield(), 0.0)


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.pools = fixture_pools()

    def names(self, pools):
        return sorted(p.name for p in pools)

    def test_blacklisted_pools_are_dropped(self):
        self.assertNotIn("SCAM-SOL", self.names(meteora.filter_pools(self.pools)))

    def test_quote_filter(self):
        usdc = meteora.filter_pools(self.pools, quote_mint=USDC_MINT)
        self.assertEqual(self.names(usdc), ["SOL-USDC"])

    def test_bin_step_and_thresholds(self):
        selected = meteora.filter_pools(
            self.pools, quote_mint=SOL_MINT, bin_steps=[100, 125], min_tvl=10_000, min_volume_24h=500_000
        )
        self.assertEqual(self.names(selected), ["BONKX-SOL"])

    def test_resolve_quote(self):
        self.assertEqual(meteora.resolve_quote("sol"), SOL_MINT)
        self.assertIsNone(meteora.resolve_quote("ANY"))
        self.assertEqual(meteora.resolve_quote(USDC_MINT), USDC_MINT)
        with self.assertRaises(ValueError):
            meteora.resolve_quote("DOGE")


class FetchPoolsTest(unittest.TestCase):
    def test_paginates_dedupes_and_sends_filters(self):
        raw = load_fixture("meteora_pools.json")["data"]
        pages = {1: raw[:3], 2: raw[2:]}  # pool #3 shows up on both pages

        def handler(url, params):
            return {"total": 6, "pages": 2, "current_page": params["page"], "data": pages[params["page"]]}

        http = FakeHttp({f"{meteora.API_URL}/pools": handler})
        pools = meteora.fetch_pools(min_tvl=10_000, min_volume_24h=50_000, pages=5, get_json=http)

        self.assertEqual(len(pools), 5)
        self.assertEqual(len(http.calls), 2)  # stops at the last page
        params = http.calls[0][1]
        self.assertEqual(params["sort_by"], "fee_tvl_ratio_24h:desc")
        self.assertEqual(params["filter_by"], "is_blacklisted=false && tvl>=10000 && volume_24h>=50000")

    def test_skips_items_without_address(self):
        http = FakeHttp({meteora.API_URL: {"pages": 1, "data": [{"name": "broken"}]}})
        self.assertEqual(meteora.fetch_pools(get_json=http), [])


if __name__ == "__main__":
    unittest.main()
