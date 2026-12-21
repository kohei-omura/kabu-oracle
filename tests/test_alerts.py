"""保有アラート：届くまで「通知済み」にしない・株価が欠けても見張る・建値ストップを漏らさない。"""
import unittest
from unittest import mock

import pandas as pd

from kabu import data as D
from kabu import notify as N
from kabu import report as REP

CFG = {"risk": {"max_stop_pct": 8, "breakeven_at": 0.5}, "secrets": {}}


def daily(close):
    idx = pd.bdate_range("2026-10-01", periods=40)
    return pd.DataFrame({"Open": close, "High": close + 5, "Low": close - 5, "Close": close,
                         "Volume": 1e5}, index=idx, dtype=float)


class HoldingsAlertTest(unittest.TestCase):
    def setUp(self):
        self.st = {"alerts": {}, "runs": {}, "levels": {"1111": {
            "buy": 500.0, "target": 560.0, "stop": 470.0, "set": "2026-12-01", "since": "2026-12-21", "hi": 500.0}}}
        self.sent = []

    def check(self, price, delivered=True, frame=None):
        def send(cfg, subject, text):
            self.sent.append(text)
            return delivered
        px = {} if price is None else {"1111": price}
        with mock.patch("kabu.config.load_holdings", return_value=[{"code": "1111", "buy": 500.0, "long": False}]), \
                mock.patch("kabu.config.load_universe", return_value=[("1111", "テスト")]), \
                mock.patch.object(D, "fetch_last_prices", return_value=px), \
                mock.patch.object(D, "fetch_many", return_value={} if frame is None else {"1111": frame}), \
                mock.patch.object(D, "fetch_one", return_value=None), \
                mock.patch.object(N, "notify_all", side_effect=send):
            return REP.check_holdings(CFG, self.st)

    def test_undelivered_stop_alert_is_sent_again(self):
        self.check(465, delivered=False)
        self.assertEqual(self.st["alerts"], {})
        self.check(465)
        self.check(465)
        self.assertEqual(len(self.sent), 2)             # 届いた後は同じ日に繰り返さない

    def test_falls_back_to_daily_price(self):
        self.check(None, frame=daily(460))
        self.assertIn("損切の目安に到達", self.sent[0])

    def test_no_price_at_all_is_silent(self):
        self.check(None)
        self.assertEqual(self.sent, [])

    def test_breakeven_found_during_build_is_still_told_once(self):
        REP.fixed_levels({"code": "1111", "buy": 500.0}, 0.0, 535.0, CFG, self.st)   # 昼の作り直しで切り替わった
        self.check(533, delivered=False)
        self.check(533)
        self.check(533)
        self.assertEqual(sum("建値ストップ" in x for x in self.sent), 2)

    def test_old_breakeven_is_not_told_again(self):
        self.st["levels"]["1111"].update(be=True, hi=540.0)     # 以前の版で通知済みの記録
        self.check(533)
        self.assertEqual(self.sent, [])


class BreakevenOffTest(unittest.TestCase):
    def test_default_off_but_never_lowers_raised_stop(self):
        from kabu.config import load_config
        cfg = load_config()
        lv = {"buy": 500.0, "target": 560.0, "stop": 470.0, "set": "2026-12-01"}
        st = {"levels": {"1111": dict(lv), "2222": dict(lv, be=True)}}
        self.assertEqual(REP.fixed_levels({"code": "1111", "buy": 500.0}, 0.0, 555.0, cfg, st)[1], 470.0)
        self.assertEqual(REP.fixed_levels({"code": "2222", "buy": 500.0}, 0.0, 555.0, cfg, st)[1], 500.0)


class NotifyTest(unittest.TestCase):
    SEC = {"secrets": {"line_token": "t", "line_user_id": "u"}}

    def run_notify(self, results, env=None):
        with mock.patch.object(N, "send_line", side_effect=results) as line, \
                mock.patch.object(N, "send_email", return_value=False), \
                mock.patch.object(N.time, "sleep"), mock.patch.dict("os.environ", env or {"KABU_DRY_RUN": ""}):
            return N.notify_all(self.SEC, "s", "t"), line.call_count

    def test_retries_until_delivered(self):
        self.assertEqual(self.run_notify([False, True]), (True, 2))

    def test_gives_up_and_reports_failure(self):
        self.assertEqual(self.run_notify([False] * 3), (False, 3))

    def test_dry_run_is_not_delivered(self):
        self.assertEqual(self.run_notify([], {"KABU_DRY_RUN": "true"}), (False, 0))


if __name__ == "__main__":
    unittest.main()
