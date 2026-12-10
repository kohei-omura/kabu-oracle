"""保有カードの「見直し」の目印（時間切れ）の出し方のテスト。"""
import unittest
from unittest import mock

from kabu import report as REP

CFG = {"risk": {"time_stop_days": 15, "time_stop_min_pct": 2}}
ST = {"levels": {"4350": {"since": "2026-11-25", "buy": 522.0}}}


class TimeStopChipTest(unittest.TestCase):
    def chips(self, pl, long=False, days=15):
        with mock.patch.object(REP, "held_days", return_value=days):
            return REP._risk_chips({"code": "4350", "long": long}, ST, pl, CFG)

    def test_shown_when_not_grown(self):
        html = self.chips(1.2)
        self.assertIn('data-ts-min="2"', html)
        self.assertNotIn(" hidden", html)

    def test_hidden_but_present_when_grown(self):
        html = self.chips(2.3)          # 株価が戻ったら隠す（後で下がったら app.js が出す）
        self.assertIn('data-ts-min="2" hidden', html)

    def test_absent_before_limit_and_for_long_hold(self):
        self.assertNotIn("data-ts-min", self.chips(0.5, days=10))
        self.assertNotIn("data-ts-min", self.chips(0.5, long=True))

    def test_app_js_toggles_chip(self):
        self.assertIn("ts.hidden = v >= parseFloat(ts.getAttribute('data-ts-min'))", REP.APP_JS)


if __name__ == "__main__":
    unittest.main()
