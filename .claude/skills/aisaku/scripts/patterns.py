"""和の文様・素材を SVG の data URI にする道具箱（世界観に合う時だけ使う。アイコンにも画面の背景にも）。

どれも「線の色・濃さ」を引数で受け取るので、アプリの配色に合わせて使い回せる。
  seigaiha  青海波（波＝荒波を越える・平穏が続く）
  kumiko    組子×電子回路×歯車（伝統の木組み＋ものづくり・技術）
  asanoha   麻の葉（成長・魔除け）
  shippo    七宝（円満・調和・ご縁）
  kinpaku   金砂子・金箔の欠片（高級感）
  kasumi    すやり霞（場面の切り替え・奥行き）
  washi     和紙の繊維（紙の質感）
  grid      方眼（計器・設計図・データ）          ← ここから下は和以外の世界観用
  scanlines 走査線（モニター・HUD）
  grain     粒子のノイズ（写真・フィルムの質感。単色の地を上質に見せる）
  linen     布目（手仕事・暮らしの道具）
  GLOW      光のにじみ（SVG の <filter>。<defs> に入れて filter="url(#glow)"）
"""
from __future__ import annotations
import random
from urllib.parse import quote


def uri(svg: str) -> str:
    """SVG 文字列を CSS の url("data:...") にする（# などを安全にエンコード）。"""
    return "url(\"data:image/svg+xml," + quote(" ".join(svg.split()), safe="=/:;,'() ") + "\")"


def seigaiha(bg: str, stroke: str, op: float = .5, sw: float = 1.1) -> str:
    """青海波。bg＝波の塗り（下の色と同じにすると重なりが自然）、stroke＝線の色。80×40 のタイル。"""
    def wave(cx, cy):
        return (f"<circle cx='{cx}' cy='{cy}' r='20' fill='{bg}'/>"
                + "".join(f"<circle cx='{cx}' cy='{cy}' r='{r}'/>" for r in (19, 14.5, 10, 5.5)))
    body = wave(40, 0) + wave(0, 20) + wave(80, 20) + wave(40, 40)
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='80' height='40'>"
            f"<g fill='none' stroke='{stroke}' stroke-opacity='{op}' stroke-width='{sw}'>{body}</g></svg>")


def kumiko(stroke: str, op: float = .15) -> str:
    """組子の格子に電子回路の配線・ビア、交点に歯車。112×112 のタイル。"""
    return f"""<svg xmlns='http://www.w3.org/2000/svg' width='112' height='112' viewBox='0 0 112 112'>
<g fill='none' stroke='{stroke}' stroke-opacity='{op}' stroke-width='1'>
<path d='M0 56H38M74 56H112M56 0V38M56 74V112'/>
<path d='M56 38L74 56L56 74L38 56Z'/><path d='M56 44L68 56L56 68L44 56Z'/>
<path d='M14 14L30 30M98 14L82 30M14 98L30 82M98 98L82 82'/>
<path d='M30 30H44V18M82 82H68V94M82 30V44H94M30 82V68H18'/>
<circle cx='44' cy='18' r='2.2'/><circle cx='68' cy='94' r='2.2'/><circle cx='94' cy='44' r='2.2'/><circle cx='18' cy='68' r='2.2'/>
<g stroke-width='3.2' stroke-dasharray='2.6 2.64'><circle cx='0' cy='0' r='11'/><circle cx='112' cy='0' r='11'/><circle cx='0' cy='112' r='11'/><circle cx='112' cy='112' r='11'/></g>
<circle cx='0' cy='0' r='6'/><circle cx='112' cy='0' r='6'/><circle cx='0' cy='112' r='6'/><circle cx='112' cy='112' r='6'/>
</g></svg>"""


def asanoha(stroke: str, op: float = .2, sw: float = 1, side: float = 40) -> str:
    """麻の葉。正三角形の格子に、各三角形の重心から3頂点へ線を引く（伝統的な描き方）。"""
    h = side * 3 ** .5 / 2
    w, H = side, 2 * h
    d = []
    for row in range(-1, 3):
        y0 = row * h
        off = (side / 2) if row % 2 else 0
        for k in range(-2, 3):
            x0 = k * side + off
            for tri in (((x0, y0), (x0 + side, y0), (x0 + side / 2, y0 + h)),
                        ((x0 + side / 2, y0 + h), (x0 + side, y0), (x0 + 1.5 * side, y0 + h))):
                (ax, ay), (bx, by), (cx, cy) = tri
                gx, gy = (ax + bx + cx) / 3, (ay + by + cy) / 3
                d.append(f"M{ax:.2f} {ay:.2f}L{bx:.2f} {by:.2f}L{cx:.2f} {cy:.2f}Z")
                for vx, vy in tri:
                    d.append(f"M{gx:.2f} {gy:.2f}L{vx:.2f} {vy:.2f}")
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{w:.2f}' height='{H:.2f}' viewBox='0 0 {w:.2f} {H:.2f}'>"
            f"<path d='{' '.join(d)}' fill='none' stroke='{stroke}' stroke-opacity='{op}' stroke-width='{sw}'/></svg>")


def shippo(stroke: str, op: float = .2, sw: float = 1) -> str:
    """七宝つなぎ。40×40 のタイル。"""
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='40' height='40'><g fill='none' stroke='{stroke}' "
            f"stroke-opacity='{op}' stroke-width='{sw}'><circle cx='0' cy='0' r='20'/><circle cx='40' cy='0' r='20'/>"
            f"<circle cx='0' cy='40' r='20'/><circle cx='40' cy='40' r='20'/><circle cx='20' cy='20' r='20'/></g></svg>")


def kinpaku(color: str = "#e9c879", n: int = 26, size: int = 240, omin: float = .25, omax: float = .8,
            smin: float = 1.6, smax: float = 4.2, seed: int = 11) -> str:
    """金砂子（金箔の小片）。大きさ・向き・濃さをばらつかせた四角形を散らす。"""
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        x, y = rnd.uniform(0, size), rnd.uniform(0, size)
        s = rnd.uniform(smin, smax)
        pts = [(x + s * a, y + s * b) for a, b in ((0, 0), (1, .15), (.9, 1), (.1, .85))]
        out.append(f"<polygon points='{' '.join(f'{px:.1f},{py:.1f}' for px, py in pts)}' "
                   f"transform='rotate({rnd.uniform(0, 90):.0f} {x:.0f} {y:.0f})' fill='{color}' "
                   f"opacity='{rnd.uniform(omin, omax):.2f}'/>")
    return f"<svg xmlns='http://www.w3.org/2000/svg' width='{size}' height='{size}'>{''.join(out)}</svg>"


def kasumi(color: str = "#f4efe4") -> str:
    """すやり霞（横長の雲の帯）。600×120。"""
    return f"""<svg xmlns='http://www.w3.org/2000/svg' width='600' height='120' viewBox='0 0 600 120'>
<g fill='{color}'><path d='M0 70 C60 70 70 52 130 52 H330 C380 52 385 70 430 70 H600 V120 H0Z' opacity='.55'/>
<path d='M0 96 C40 96 50 82 100 82 H250 C290 82 300 96 340 96 H520 C560 96 570 84 600 84 V120 H0Z' opacity='.8'/></g></svg>"""


def washi(r: float = .36, g: float = .31, b: float = .22, a: float = .075) -> str:
    """和紙の繊維（細かいざらつき＋長い繊維）。260×260。"""
    return f"""<svg xmlns='http://www.w3.org/2000/svg' width='260' height='260'>
<filter id='a'><feTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/>
<feColorMatrix values='0 0 0 0 {r} 0 0 0 0 {g} 0 0 0 0 {b} 0 0 0 {a} 0'/></filter>
<filter id='b'><feTurbulence type='fractalNoise' baseFrequency='.012 .22' numOctaves='3' seed='7' stitchTiles='stitch'/>
<feColorMatrix values='0 0 0 0 .5 0 0 0 0 .45 0 0 0 0 .35 0 0 0 .11 -.035'/></filter>
<rect width='100%' height='100%' filter='url(#a)'/><rect width='100%' height='100%' filter='url(#b)'/></svg>"""


def grid(stroke: str, op: float = .12, step: int = 32, sw: float = 1) -> str:
    """方眼。step 間隔の格子。"""
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{step}' height='{step}'><path d='M{step} 0V{step}M0 {step}H{step}' "
            f"fill='none' stroke='{stroke}' stroke-opacity='{op}' stroke-width='{sw}'/></svg>")


def scanlines(color: str = "#000", op: float = .18, gap: int = 4) -> str:
    """横の走査線。"""
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='8' height='{gap}'><rect width='8' height='1' "
            f"fill='{color}' fill-opacity='{op}'/></svg>")


def grain(op: float = .08, freq: float = .9) -> str:
    """粒子のノイズ（白黒）。地のグラデーションの上に重ねると、ベタ塗りの安っぽさが消える。"""
    return f"""<svg xmlns='http://www.w3.org/2000/svg' width='200' height='200'>
<filter id='n'><feTurbulence type='fractalNoise' baseFrequency='{freq}' numOctaves='2' stitchTiles='stitch'/>
<feColorMatrix type='saturate' values='0'/><feComponentTransfer><feFuncA type='linear' slope='{op * 6:.2f}'/></feComponentTransfer></filter>
<rect width='100%' height='100%' filter='url(#n)' opacity='.6'/></svg>"""


# SVG の <defs> にそのまま入れて使う、光のにじみ（発光する線・点に）
GLOW = """<filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
<feGaussianBlur stdDeviation="14" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>"""


def linen(color: str = "#7a6a58", op: float = .12) -> str:
    """布目（縦横の糸）。紙や布のぬくもりを出す。"""
    return f"""<svg xmlns='http://www.w3.org/2000/svg' width='120' height='120'>
<filter id='l'><feTurbulence type='fractalNoise' baseFrequency='.9 .02' numOctaves='2' seed='3' result='a'/>
<feTurbulence type='fractalNoise' baseFrequency='.02 .9' numOctaves='2' seed='5' result='b'/>
<feBlend in='a' in2='b' mode='multiply'/><feColorMatrix type='saturate' values='0'/></filter>
<rect width='100%' height='100%' filter='url(#l)' opacity='{op * 4:.2f}' fill='{color}'/></svg>"""
