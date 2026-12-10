import unittest
from unittest import mock

from helpers import FakeHttp, load_fixture, rugcheck_handler

from pool_scout import pipeline, rugcheck
from pool_scout.config import Config, RiskConfig, ScoreConfig
from pool_scout.meteora import SOL_MINT, USDC_MINT, Pool
from pool_scout.risk import assess
from pool_scout.rugcheck import Risk, RiskReport
from pool_scout.scoring import score_pool

BONKX = "MintBonkx11111111111111111111111111111111111"
NEWCOIN = "MintNewcoin111111111111111111111111111111111"
WIF = "MintWif111111111111111111111111111111111111"
NOW = 1765400000 + 2 * 3600


def scored(name: str):
    pools = {p.name: p for p in (Pool.from_api(r) for r in load_fixture("meteora_pools.json")["data"])}
    return score_pool(pools[name], quote_mint=SOL_MINT, market=None, cfg=ScoreConfig(), now=NOW)


def report(mint: str) -> RiskReport:
    return rugcheck.parse_summary(mint, load_fixture("rugcheck_summaries.json")[mint])


class RugcheckClientTest(unittest.TestCase):
    def test_parse_summary(self):
        rep = report(NEWCOIN)
        self.assertEqual(rep.score_normalised, 78)
        self.assertEqual(rep.lp_locked_pct, 0.0)
        self.assertEqual([r.name for r in rep.danger], ["Freeze Authority still enabled"])
        self.assertEqual(len(rep.warnings), 1)  # level is matched case-insensitively

    def test_parse_tolerates_garbage(self):
        rep = rugcheck.parse_summary("x", {"risks": [None, {"level": "warn"}], "score_normalised": "n/a"})
        self.assertEqual(rep.score_normalised, 0)
        self.assertIsNone(rep.lp_locked_pct)
        self.assertEqual(rep.warnings[0].name, "unknown")

    def test_missing_or_failed_report_is_none(self):
        http = FakeHttp({rugcheck.API_URL: rugcheck_handler})
        self.assertIsNone(rugcheck.fetch_report(WIF, get_json=http))
        error = FakeHttp({rugcheck.API_URL: {"error": "token not found"}})
        self.assertIsNone(rugcheck.fetch_report(BONKX, get_json=error))

    def test_fetch_reports_skips_quotes_dedupes_and_waits(self):
        http = FakeHttp({rugcheck.API_URL: rugcheck_handler})
        sleep = mock.Mock()
        reports = rugcheck.fetch_reports([BONKX, SOL_MINT, BONKX, USDC_MINT, NEWCOIN, WIF], get_json=http, sleep=sleep)
        self.assertEqual(list(reports), [BONKX, NEWCOIN, WIF])
        self.assertIsNone(reports[WIF])
        self.assertEqual(len(http.calls), 3)
        self.assertEqual(sleep.call_count, 2)  # no pause before the first request


class AssessTest(unittest.TestCase):
    def test_dangerous_token_is_excluded_with_all_reasons(self):
        s = scored("NEWCOIN-SOL")
        reasons = assess(s, report(NEWCOIN), RiskConfig())
        self.assertEqual(
            reasons,
            [
                "freeze authority enabled",
                "danger: Freeze Authority still enabled",
                "rugcheck score 78 > 50",
            ],
        )

    def test_warnings_penalise_but_keep(self):
        s = scored("BONKX-SOL")
        before = s.score
        self.assertEqual(assess(s, report(BONKX), RiskConfig()), [])
        self.assertAlmostEqual(s.score, before * 0.8)
        self.assertIn("rug: 2 warn", s.flags)
        self.assertEqual(s.risk.score_normalised, 9)

    def test_warn_penalty_has_a_floor(self):
        s = scored("BONKX-SOL")
        before = s.score
        many = RiskReport(BONKX, 0, 0, None, tuple(Risk(f"w{i}", "warn") for i in range(10)))
        assess(s, many, RiskConfig())
        self.assertAlmostEqual(s.score, before * 0.5)

    def test_danger_can_be_downgraded_to_a_flag(self):
        cfg = RiskConfig(exclude_danger=False, require_no_freeze=False, max_score=0)
        s = scored("NEWCOIN-SOL")
        self.assertEqual(assess(s, report(NEWCOIN), cfg), [])
        self.assertIn("rug: 1 danger", s.flags)

    def test_unchecked_and_holder_floor(self):
        s = scored("NEWCOIN-SOL")
        cfg = RiskConfig(require_no_freeze=False, min_holders=500)
        self.assertEqual(assess(s, None, cfg), ["only 120 holders"])
        self.assertIn("rug: unchecked", s.flags)


class ApplyRiskTest(unittest.TestCase):
    def test_only_top_candidates_are_checked(self):
        cfg = Config()
        cfg.risk.check_top = 1
        ranked = [scored("BONKX-SOL"), scored("WIF-SOL"), scored("SOL-USDC")]
        http = FakeHttp({rugcheck.API_URL: rugcheck_handler})
        with mock.patch.object(rugcheck, "_default_get_json", http):
            result = pipeline.apply_risk(ranked, cfg)
        self.assertEqual(len(http.calls), 1)
        flags = {s.pool.name: s.flags for s in result.pools}
        self.assertEqual(flags["BONKX-SOL"], ["rug: 2 warn"])
        self.assertEqual(flags["WIF-SOL"], ["rug: unchecked"])  # beyond check_top
        self.assertEqual(flags["SOL-USDC"], [])  # USDC is a quote token: not applicable


if __name__ == "__main__":
    unittest.main()
