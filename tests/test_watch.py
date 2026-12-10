import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import load_fixture

from pool_scout import telegram
from pool_scout.config import Config, ScoreConfig, WatchConfig
from pool_scout.http import HttpError
from pool_scout.meteora import SOL_MINT, Pool
from pool_scout.pipeline import ScanResult
from pool_scout.scoring import score_pool
from pool_scout.watch import State, format_alert, is_alert, run_forever, run_once, select_alerts

NOW = 1765400000 + 2 * 3600
TOKEN = "123456:SECRET-TOKEN"


def scored(name: str):
    pools = {p.name: p for p in (Pool.from_api(r) for r in load_fixture("meteora_pools.json")["data"])}
    return score_pool(pools[name], quote_mint=SOL_MINT, market=None, cfg=ScoreConfig(), now=NOW)


def fake_scanner(*names: str):
    def scanner(cfg, *, sort, now):
        return ScanResult(pools=[scored(n) for n in names])

    return scanner


class AlertRulesTest(unittest.TestCase):
    def test_thresholds(self):
        cfg = WatchConfig()
        self.assertTrue(is_alert(scored("BONKX-SOL"), cfg))  # score 57, pace 36%, momentum 1.8x
        self.assertFalse(is_alert(scored("WIF-SOL"), cfg))
        self.assertFalse(is_alert(scored("BONKX-SOL"), WatchConfig(min_momentum=2.0)))
        self.assertFalse(is_alert(scored("BONKX-SOL"), WatchConfig(min_fee_pace=40)))

    def test_cooldown_and_limit(self):
        cfg = WatchConfig(max_alerts=1)
        state = State()
        pools = [scored("NEWCOIN-SOL"), scored("BONKX-SOL")]
        self.assertEqual([s.pool.name for s in select_alerts(pools, cfg, state, NOW)], ["NEWCOIN-SOL"])
        state.mark(pools[0].pool.address, NOW - 3600)
        self.assertEqual([s.pool.name for s in select_alerts(pools, cfg, state, NOW)], ["BONKX-SOL"])
        self.assertTrue(state.in_cooldown(pools[0].pool.address, NOW, cfg.cooldown_hours))
        self.assertFalse(state.in_cooldown(pools[0].pool.address, NOW + 6 * 3600, cfg.cooldown_hours))

    def test_format_alert(self):
        s = scored("BONKX-SOL")
        s.flags.append("rug: <2> warn")
        text = format_alert(s, WatchConfig(), NOW)
        self.assertIn("<b>BONKX-SOL</b>", text)
        self.assertIn("Bid-Ask bins: -50% → 70 · -60% → 93 · -70% → 121", text)
        self.assertIn("rug: &lt;2&gt; warn", text)  # flags are HTML-escaped
        self.assertTrue(text.endswith("https://app.meteora.ag/dlmm/PoolBonkx11111111111111111111111111111111111"))


class StateTest(unittest.TestCase):
    def test_round_trip_prune_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            state = State.load(path)
            state.mark("a", NOW)
            state.mark("old", NOW - 100 * 3600)
            state.prune(NOW, keep_hours=24)
            state.save()
            self.assertEqual(json.loads(path.read_text()), {"alerts": {"a": NOW}})
            self.assertEqual(State.load(path).alerts, {"a": NOW})

            path.write_text("{not json")
            self.assertEqual(State.load(path).alerts, {})


class RunTest(unittest.TestCase):
    def test_run_once_notifies_marks_and_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = State(Path(tmp) / "s.json")
            sent: list[str] = []
            scanner = fake_scanner("WIF-SOL", "BONKX-SOL")
            alerts = run_once(Config(), notify=sent.append, state=state, now=NOW, scanner=scanner)
            self.assertEqual([a.pool.name for a in alerts], ["BONKX-SOL"])
            self.assertEqual(len(sent), 1)
            self.assertTrue((Path(tmp) / "s.json").is_file())
            # second round within the cooldown: nothing new
            self.assertEqual(run_once(Config(), notify=sent.append, state=state, now=NOW + 600, scanner=scanner), [])
            self.assertEqual(len(sent), 1)

    def test_run_forever_survives_errors_and_sleeps_between_rounds(self):
        calls = {"n": 0}

        def flaky(cfg, *, sort, now):
            calls["n"] += 1
            if calls["n"] == 1:
                raise HttpError("https://example", 503, "unavailable")
            return ScanResult(pools=[scored("BONKX-SOL")])

        sleep, logs, sent = mock.Mock(), [], []
        run_forever(
            Config(), notify=sent.append, state=State(), rounds=2,
            sleep=sleep, clock=lambda: NOW, log=logs.append, scanner=flaky,
        )
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(sent), 1)
        self.assertIn("scan failed", logs[0])
        sleep.assert_called_once_with(600.0)  # no sleep after the last round


class TelegramTest(unittest.TestCase):
    def test_send_message_payload(self):
        post = mock.Mock(return_value={"ok": True})
        telegram.send_message(TOKEN, "42", "<b>hi</b>", post_json=post)
        url, payload = post.call_args.args
        self.assertEqual(url, f"https://api.telegram.org/bot{TOKEN}/sendMessage")
        self.assertEqual(payload["chat_id"], "42")
        self.assertEqual(payload["parse_mode"], "HTML")

    def test_errors_never_leak_the_token(self):
        post = mock.Mock(side_effect=HttpError(f"https://api.telegram.org/bot{TOKEN}/sendMessage", 401, "Unauthorized"))
        with self.assertRaises(telegram.TelegramError) as ctx:
            telegram.send_message(TOKEN, "42", "x", post_json=post)
        self.assertNotIn("SECRET", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertTrue(ctx.exception.__suppress_context__)

    def test_api_level_error(self):
        post = mock.Mock(return_value={"ok": False, "description": "Bad Request: chat not found"})
        with self.assertRaisesRegex(telegram.TelegramError, "chat not found"):
            telegram.send_message(TOKEN, "42", "x", post_json=post)

    def test_credentials_from_env(self):
        self.assertEqual(
            telegram.credentials_from_env({"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": " 42 "}), (TOKEN, "42")
        )
        with self.assertRaises(telegram.TelegramError):
            telegram.credentials_from_env({"TELEGRAM_BOT_TOKEN": TOKEN})


if __name__ == "__main__":
    unittest.main()
