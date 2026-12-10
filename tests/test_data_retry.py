"""株価の一括取得で、回数制限で抜けた銘柄を取り直すテスト（yfinance は偽物に差し替え）。"""
import unittest
from unittest import mock

import pandas as pd

from kabu import data as D


def frame(tickers):
    idx = pd.date_range("2026-12-01", periods=3)
    cols = pd.MultiIndex.from_product([tickers, ["Open", "High", "Low", "Close", "Volume"]])
    return pd.DataFrame(1.0, index=idx, columns=cols)


class RetryTest(unittest.TestCase):
    def run_fetch(self, fake):
        with mock.patch.object(D.yf, "download", side_effect=fake), \
                mock.patch.object(D.time, "sleep"):
            return D.fetch_many([str(1000 + i) for i in range(10)], chunk_size=5, retry_chunk=3)

    def test_recovers_rate_limited(self):
        calls = {"n": 0}

        def fake(tickers, **kw):
            calls["n"] += 1
            if calls["n"] <= 2:            # 最初の一巡は半分だけ取れる（残りは制限で失敗）
                return frame(tickers[:2])
            return frame(tickers)
        out = self.run_fetch(fake)
        self.assertEqual(len(out), 10)

    def test_stops_when_nothing_recovers(self):
        calls = {"n": 0}

        def fake(tickers, **kw):
            calls["n"] += 1
            return frame([t for t in tickers if t != "1009.T"])   # 1009 は本当にデータが無い
        out = self.run_fetch(fake)
        self.assertEqual(len(out), 9)
        self.assertLessEqual(calls["n"], 4)    # 一巡2回＋取り直し1回（空なので内部で1回再試行）で打ち切る


if __name__ == "__main__":
    unittest.main()
