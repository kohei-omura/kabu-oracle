"""歯車の噛み合わせ・チャート・同梱した書体のテスト。"""
import json
import math
import re
import unittest

import pandas as pd

from kabu import report as REP
from kabu import visual as V


def outline(teeth, m, phase):
    d = V.gear_path(teeth, m, 6, phase).split("Z")[0][1:]
    return [tuple(map(float, q.split())) for q in d.split("L")]


def inside(p, poly):
    x, y, r = p[0], p[1], False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            r = not r
    return r


class GearTest(unittest.TestCase):
    def test_gears_mesh_without_collision(self):
        m, (n1, n2), ang = 3.9, V.GEARS, math.radians(140)
        dist = m * (n1 + n2) / 2
        cx, cy = dist * math.cos(ang), dist * math.sin(ang)
        reach = 0
        for k in range(24):                               # 大の1歯分を24こまで回す（小は逆向きに2倍）
            t = 2 * math.pi / n1 * k / 24
            a = outline(n1, m, ang + t)
            b = [(x + cx, y + cy) for x, y in outline(n2, m, ang + math.pi + math.pi / n2 - t * n1 / n2)]
            self.assertFalse(any(inside(p, a) for p in b) or any(inside(p, b) for p in a), k)
            reach += min(math.hypot(x, y) for x, y in b) < m * n1 / 2 + m * .5    # 歯が相手の歯の間に入っている
        self.assertGreater(reach, 20)

    def test_css_speed_matches_teeth(self):
        s1 = int(re.search(r"\.gear\{[^}]*spin (\d+)s", REP.CSS).group(1))
        s2 = int(re.search(r"\.gear\.g2\{animation:spin (\d+)s linear infinite reverse", REP.CSS).group(1))
        self.assertEqual(s1 * V.GEARS[1], s2 * V.GEARS[0])


class ChartTest(unittest.TestCase):
    def df(self, n=80):
        idx = pd.bdate_range("2026-08-03", periods=n)
        c = pd.Series([500 + 20 * math.sin(i / 7) for i in range(n)], index=idx)
        return pd.DataFrame({"Open": c - 2, "High": c + 5, "Low": c - 5, "Close": c})

    def test_far_lines_are_dropped(self):
        h = V.chart(self.df(), "1111", [("利確", 540, "tgt"), ("買値", 100, "buy"), ("損切", None, "stp")])
        self.assertIn('cl tgt', h)
        self.assertNotIn('cl buy', h)
        self.assertNotIn('cl stp', h)
        self.assertEqual(len(re.findall(r"V", "".join(re.findall(r'class="cw"[^>]*d="([^"]*)"', h)))), 60)

    def test_no_chart_without_data(self):
        self.assertEqual(V.chart(None, "1", []), "")
        self.assertEqual(V.chart(self.df(10), "1", []), "")
        flat = self.df(); flat[:] = 100.0
        self.assertEqual(V.chart(flat, "1", []), "")

    def test_tags_do_not_overlap_or_leave_frame(self):
        for ps in ([50, 52, 51], [99, 98, 97], [0, 1, 2], [10, 90], []):
            out = V.spread(list(ps))
            self.assertEqual(sorted(range(len(ps)), key=lambda i: ps[i]), sorted(range(len(ps)), key=lambda i: out[i]))
            s = sorted(out)
            self.assertTrue(all(b - a >= 13.99 for a, b in zip(s, s[1:])))
            self.assertTrue(all(7.99 <= v <= 92.01 for v in out))


class FontTest(unittest.TestCase):
    """画面の文字や社名が増えた時に、同梱した書体の作り直し忘れに気づく。"""

    def setUp(self):
        self.cs = json.loads((REP.FONTS / "charset.json").read_text(encoding="utf-8"))

    def test_titles_are_in_mincho(self):
        src = (REP.ASSETS.parent / "report.py").read_text(encoding="utf-8")
        t = "".join(re.findall(r'class="st">([^<{]+)', src) + re.findall(r'_section\("([^"]+)"', src)) + "株オラクル買売待"
        self.assertEqual({c for c in t if ord(c) > 0x2000 and ord(c) < 0x1F000} - set(self.cs["mincho"]), set())

    def test_company_names_are_covered(self):
        from kabu.config import load_universe
        names = "".join(n for _, n in load_universe({"universe_file": "data/universe_all.csv", "markets": "all"}))
        miss = {c for c in names if 0x3000 < ord(c) < 0xFFFF} - set(self.cs["core"]) - set(self.cs["names"])
        self.assertLess(len(miss), 10, f"tools/build_fonts.py で作り直してください: {miss}")

    def test_no_external_font_requests(self):
        self.assertNotIn("fonts.googleapis", REP._font_css() + REP._font_preload() + REP.CSS)


if __name__ == "__main__":
    unittest.main()
