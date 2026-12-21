"""ダッシュボードの書体を、使う文字だけに絞って作る（開発用。実行は書体や社名一覧を変えた時だけ）。

  pip install fonttools brotli
  python3 tools/build_fonts.py <元の ttf を置いたフォルダ>   # zk400 zk700 sm800 pm500 pm600 .ttf

Google Fonts は日本語を約120個に分けて配るため、1回の表示で 82 ファイル・約850KB を読んでいた。
使う文字は画面用と社名用で約1,300字しかないので、画面用（必ず読む）と社名用（その字がある時だけ
読む＝unicode-range）に分けて kabu/assets/fonts/ に置く。docs/ へは report.py が書き出す。
含めた文字は charset.json に残し、tests/test_fonts.py が画面の文字と社名の不足を見張る。
"""
import csv
import json
import re
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "kabu" / "assets" / "fonts"
UI_SRC = ("report.py", "xmarket.js", "signals.py", "ranking.py", "xmarket.py")
ASCII = "".join(map(chr, range(0x20, 0x7F))) + "¥±×÷·–—…‘’“”•−→←↑↓⇄▲▼△▽○●◎★☆✓"
KANA = "".join(map(chr, [*range(0x3041, 0x3097), *range(0x309B, 0x309F), *range(0x30A0, 0x3100)]))
WIDE = "".join(map(chr, [*range(0x3000, 0x3020), *range(0xFF01, 0xFF5F)]))


def is_jp(c):
    o = ord(c)
    return o > 0x2000 and not 0x1F000 <= o <= 0x1FFFF and not 0xFE00 <= o <= 0xFE0F


def ui_chars():
    return {c for f in UI_SRC for c in (ROOT / "kabu" / f).read_text(encoding="utf-8") if is_jp(c)}


def name_chars():
    with open(ROOT / "data" / "universe_all.csv", encoding="utf-8") as f:
        return {c for r in csv.DictReader(f) for c in r["name"] if is_jp(c)}


def title_chars():
    """明朝で出す文字：見出し・落款・順位・判定の印。"""
    s = (ROOT / "kabu" / "report.py").read_text(encoding="utf-8")
    t = re.findall(r'class="st">([^<{]+)', s) + re.findall(r'_section\("([^"]+)"', s)
    return {c for c in "".join(t) if is_jp(c)} | set("株オラクル買売待")


def make(src, out, chars):
    o = subset.Options()
    o.flavor, o.layout_features, o.name_IDs, o.notdef_outline = "woff2", ["*"], [], True
    o.hinting = False
    font = TTFont(src)
    cmap = font.getBestCmap()
    s = subset.Subsetter(o)
    s.populate(unicodes=[ord(c) for c in chars])
    s.subset(font)
    subset.save_font(font, str(out), o)
    return "".join(sorted(c for c in chars if ord(c) in cmap))


def main(d):
    OUT.mkdir(parents=True, exist_ok=True)
    ui, names = ui_chars(), name_chars()
    core = set(ASCII + KANA + WIDE) | ui
    extra = names - core
    cs = {}
    for w in ("400", "700"):
        cs["core"] = make(d / f"zk{w}.ttf", OUT / f"gothic-{w}-core.woff2", core)
        cs["names"] = make(d / f"zk{w}.ttf", OUT / f"gothic-{w}-names.woff2", extra)
    cs["mincho"] = make(d / "sm800.ttf", OUT / "mincho-800.woff2", set(ASCII) | title_chars())
    for w in ("500", "600"):
        cs["mono"] = make(d / f"pm{w}.ttf", OUT / f"mono-{w}.woff2", set(ASCII))
    (OUT / "charset.json").write_text(json.dumps(cs, ensure_ascii=False, indent=1), encoding="utf-8")
    lic = ["このフォルダの書体は、次の書体から使う文字だけを取り出したものです（SIL Open Font License 1.1）。",
           "改変版のため、元の予約名は使わず KO Gothic / KO Mincho / KO Mono と名付けています。",
           "ライセンス全文: https://openfontlicense.org/open-font-license-official-text/", ""]
    for f in ("zk400", "sm800", "pm500"):
        n = TTFont(d / f"{f}.ttf")["name"]
        lic.append(f"- {n.getDebugName(1)}: {n.getDebugName(0)}")
    full = (Path(__file__).parent / "OFL.txt").read_text(encoding="utf-8")      # 全文の同梱が配布の条件
    (OUT / "LICENSE.txt").write_text("\n".join(lic) + "\n\n" + full, encoding="utf-8")
    for p in sorted(OUT.glob("*.woff2")):
        print(f"{p.name:28} {p.stat().st_size / 1024:6.1f} KB")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
