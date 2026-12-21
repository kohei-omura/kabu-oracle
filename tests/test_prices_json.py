"""docs/prices.json と、画面側の「自動更新が止まっている」判定のテスト。"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from kabu import data as D
from kabu import report as REP

JST = timezone(timedelta(hours=9))
H = [{"code": "1111", "buy": 500.0}]


class WritePricesTest(unittest.TestCase):
    def write(self, prices, docs, now=datetime(2026, 12, 18, 16, 2, tzinfo=JST)):
        st = {"levels": {"1111": {"buy": 500.0, "target": 560.0, "stop": 470.0, "set": "2026-12-01"}}}
        with mock.patch.object(REP, "DOCS", docs), mock.patch.object(REP, "load_holdings", return_value=H), \
                mock.patch.object(REP.M, "now_jst", return_value=now), \
                mock.patch.object(D, "fetch_last_prices", return_value=prices):
            return REP.write_prices({"risk": {"max_stop_pct": 8, "breakeven_at": 0.5}}, st)

    def test_has_date_next_open_and_live_levels(self):
        with tempfile.TemporaryDirectory() as d:
            self.write({"1111": 535.0}, Path(d))
            j = json.loads((Path(d) / "prices.json").read_text())
        self.assertEqual(j["at"], "2026-12-18T16:02:00+09:00")
        self.assertTrue(j["open"].startswith("2026-12-21T09:05"))       # 金曜の大引け後 → 月曜
        self.assertEqual(j["lv"], {"1111": [560.0, 500.0, True]})        # 建値ストップで損切＝買値

    def test_keeps_previous_when_nothing_fetched(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "prices.json"
            p.write_text('{"asof":"15:55","px":{"1111":1}}')
            self.write({}, Path(d))
            self.assertIn("15:55", p.read_text())


@unittest.skipUnless(shutil.which("node"), "node が無い")
class StaleNoteTest(unittest.TestCase):
    CASES = [  # (説明, 最後の更新, 次の開始予定, 今, 止まっているか)
        ("場中に普通に更新", "2026-12-21T13:05:00+09:00", "2026-12-21T13:05:00+09:00", "2026-12-21T13:20:00+09:00", False),
        ("昼休みの間隔", "2026-12-21T11:55:00+09:00", "2026-12-21T11:55:00+09:00", "2026-12-21T12:44:00+09:00", False),
        ("場中に2時間止まった", "2026-12-21T10:05:00+09:00", "2026-12-21T10:05:00+09:00", "2026-12-21T12:10:00+09:00", True),
        ("大引け後の夜", "2026-12-21T16:01:00+09:00", "2026-12-22T09:05:05+09:00", "2026-12-21T22:00:00+09:00", False),
        ("翌朝の開始直後", "2026-12-21T16:01:00+09:00", "2026-12-22T09:05:05+09:00", "2026-12-22T09:20:00+09:00", False),
        ("翌日まだ動いていない", "2026-12-21T16:01:00+09:00", "2026-12-22T09:05:05+09:00", "2026-12-22T11:00:00+09:00", True),
        ("連休中", "2026-12-30T16:01:00+09:00", "2027-01-04T09:05:05+09:00", "2027-01-01T11:00:00+09:00", False),
    ]

    def test_cases(self):
        fn = re.search(r"  function staleNote\(.*?\n  }\n", REP.APP_JS, re.S).group(0)
        js = fn + "".join(
            f"console.log(!!staleNote({{at:'{a}',open:'{o}',asof:'x'}}, Date.parse('{n}')));" for _, a, o, n, _ in self.CASES)
        out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.split()
        for (name, *_, want), got in zip(self.CASES, out):
            with self.subTest(name):
                self.assertEqual(got, str(want).lower())


if __name__ == "__main__":
    unittest.main()
