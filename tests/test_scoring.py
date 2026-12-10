import unittest

from helpers import FakeHttp, dexscreener_handler, load_fixture

from pool_scout import dexscreener
from pool_scout.config import ScoreConfig
from pool_scout.meteora import SOL_MINT, Pool
from pool_scout.scoring import momentum, rank, score_pool, turnover

BONKX = "MintBonkx11111111111111111111111111111111111"
NEWCOIN = "MintNewcoin111111111111111111111111111111111"
NOW = 1765400000 + 2 * 3600  # two hours after NEWCOIN's first pair


def pools_by_name() -> dict[str, Pool]:
    pools = [Pool.from_api(raw) for raw in load_fixture("meteora_pools.json")["data"]]
    return {p.name: p for p in pools}


def markets() -> dict:
    return {
        addr: dexscreener.summarize(addr, load_fixture("dexscreener_pairs.json"))
        for addr in (BONKX, NEWCOIN)
    }


class DexscreenerTest(unittest.TestCase):
    def test_summarize_aggregates_pairs_where_token_is_base(self):
        market = dexscreener.summarize(BONKX, load_fixture("dexscreener_pairs.json"))
        self.assertEqual(market.pairs, 2)  # the reversed SOL/BONKX pair is ignored
        self.assertEqual(market.liquidity_usd, 420000)
        self.assertEqual(market.volume_h24, 3300000)
        self.assertEqual(market.buys_h1, 520)
        # price change and market cap come from the most liquid pair (raydium)
        self.assertEqual(market.price_change_h1, 3.9)
        self.assertEqual(market.market_cap, 2150000)
        self.assertEqual(market.created_at_ms, 1764900000000)

    def test_summarize_unknown_token(self):
        self.assertIsNone(dexscreener.summarize("nope", load_fixture("dexscreener_pairs.json")))

    def test_market_cap_falls_back_to_fdv(self):
        wif = dexscreener.summarize("MintWif111111111111111111111111111111111111", load_fixture("dexscreener_pairs.json"))
        self.assertEqual(wif.market_cap, 1900000000)

    def test_fetch_batches_and_dedupes(self):
        http = FakeHttp({dexscreener.API_URL: dexscreener_handler})
        addresses = [BONKX, BONKX, NEWCOIN] + [f"Filler{i:038d}" for i in range(30)]
        result = dexscreener.fetch_token_markets(addresses, get_json=http)
        self.assertEqual(len(http.calls), 2)  # 32 unique addresses -> 30 + 2
        self.assertEqual(set(result), {BONKX, NEWCOIN})
        self.assertTrue(http.calls[0][0].startswith(f"{dexscreener.API_URL}/tokens/v1/solana/{BONKX},{NEWCOIN},"))


class ScoringTest(unittest.TestCase):
    def setUp(self):
        self.pools = pools_by_name()
        self.cfg = ScoreConfig()

    def test_metrics(self):
        bonkx = self.pools["BONKX-SOL"]
        self.assertAlmostEqual(momentum(bonkx), 1.8)
        self.assertAlmostEqual(turnover(bonkx), 20.0)

    def test_score_components(self):
        scored = score_pool(self.pools["BONKX-SOL"], quote_mint=SOL_MINT, market=markets()[BONKX], cfg=self.cfg, now=NOW)
        self.assertAlmostEqual(scored.components["fee_pace"], 0.36)
        self.assertAlmostEqual(scored.components["fee_24h"], 0.4)
        self.assertAlmostEqual(scored.components["momentum"], 1.3 / 1.5)
        self.assertAlmostEqual(scored.components["turnover"], 1.0)
        self.assertAlmostEqual(scored.score, 100 * (0.4 * 0.36 + 0.25 * 0.4 + 0.2 * 1.3 / 1.5 + 0.15))
        self.assertEqual(scored.flags, [])

    def test_dump_penalty_and_new_flag(self):
        scored = score_pool(self.pools["NEWCOIN-SOL"], quote_mint=SOL_MINT, market=markets()[NEWCOIN], cfg=self.cfg, now=NOW)
        self.assertAlmostEqual(scored.score, 95 * 0.8)  # all components capped except fee_24h (0.8)
        self.assertEqual(scored.flags, ["dump -35%", "new"])
        self.assertAlmostEqual(scored.age_hours(NOW), 2.0)

    def test_weights_are_normalised(self):
        cfg = ScoreConfig(w_fee_pace=1, w_fee_24h=0, w_momentum=0, w_turnover=0)
        scored = score_pool(self.pools["BONKX-SOL"], quote_mint=SOL_MINT, market=None, cfg=cfg, now=NOW)
        self.assertAlmostEqual(scored.score, 36.0)

    def test_rank_orders_and_applies_floors(self):
        pools = [self.pools[n] for n in ("BONKX-SOL", "NEWCOIN-SOL", "WIF-SOL")]
        ranked = rank(pools, quote_mint=SOL_MINT, markets=markets(), cfg=self.cfg, now=NOW)
        self.assertEqual([s.pool.name for s in ranked], ["NEWCOIN-SOL", "BONKX-SOL", "WIF-SOL"])

        floored = rank(pools, quote_mint=SOL_MINT, markets=markets(), cfg=self.cfg, now=NOW, min_mcap=1_000_000, min_age_hours=24)
        self.assertEqual([s.pool.name for s in floored], ["BONKX-SOL", "WIF-SOL"])

    def test_without_market_data_uses_meteora_token_info(self):
        ranked = rank([self.pools["NEWCOIN-SOL"]], quote_mint=SOL_MINT, markets={}, cfg=self.cfg, now=NOW)
        self.assertEqual(ranked[0].market_cap, 400000)
        self.assertIsNone(ranked[0].price_change_h1)
        self.assertAlmostEqual(ranked[0].score, 95.0)  # no dump penalty without price data


if __name__ == "__main__":
    unittest.main()
