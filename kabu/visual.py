"""ダッシュボードの絵（SVG）を作る：噛み合う歯車と、値動きのチャート。

どちらも線の情報だけの SVG なので、拡大しても・高精細な画面でもぼけない。外部ライブラリは使わない。
"""
from __future__ import annotations
import math

UP, DN, EMA_C = "#1d7a50", "#b62a3d", "#3a5488"


# ---------------- 歯車 ----------------

def gear_path(teeth: int, m: float, spokes: int, phase: float = 0.0) -> str:
    """中心(0,0)の歯車の輪郭。m＝モジュール（ピッチ円の半径＝m×歯数÷2）。

    同じ m の歯車どうしは、中心距離がピッチ円の半径の和なら噛み合う。歯先は少し細くする（実物の台形歯）。
    phase は歯の向き（ラジアン）。肉抜きの穴も同じパスに入れ、fill-rule=evenodd で抜く。
    """
    rp = m * teeth / 2
    ro, rr, step = rp + m * .92, rp - m * 1.12, 2 * math.pi / teeth
    pts = []
    for i in range(teeth):
        a = phase + i * step
        for r, k in ((rr, -.30), (rp, -.235), (ro, -.13), (ro, .13), (rp, .235), (rr, .30)):
            pts.append((r * math.cos(a + k * step), r * math.sin(a + k * step)))
    d = "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in pts) + "Z"
    r1, r0 = rr - m * 1.5, m * 2.6                      # 肉抜きの外側・内側
    half = math.pi / spokes
    for s in range(spokes):
        c = s * 2 * half
        g1, g0 = m * .95 / r1, m * .95 / r0             # スポークの幅（外でも内でも同じ太さ）
        a, b, e, f = c + g1, c + 2 * half - g1, c + 2 * half - g0, c + g0
        P = lambda r, t: f"{r * math.cos(t):.2f} {r * math.sin(t):.2f}"
        d += (f"M{P(r1, a)}A{r1:.2f} {r1:.2f} 0 0 1 {P(r1, b)}L{P(r0, e)}"
              f"A{r0:.2f} {r0:.2f} 0 0 0 {P(r0, f)}Z")
    hub = m * 1.15
    return d + f"M{hub:.2f} 0A{hub:.2f} {hub:.2f} 0 1 0 {-hub:.2f} 0A{hub:.2f} {hub:.2f} 0 1 0 {hub:.2f} 0Z"


def _gear_svg(cls: str, cx: float, cy: float, teeth: int, m: float, spokes: int, phase: float,
              box=(400, 260)) -> str:
    """box 座標の (cx,cy) に置く1枚の歯車。回転は要素ごと（GPU が回すので描き直しが起きない）。"""
    r = m * teeth / 2 + m * 1.2
    rp = m * teeth / 2
    gid = f"gm-{cls}"
    pos = (f"left:{(cx - r) / box[0] * 100:.3f}%;top:{(cy - r) / box[1] * 100:.3f}%;"
           f"width:{2 * r / box[0] * 100:.3f}%")
    return (f'<svg class="gear {cls}" style="{pos}" viewBox="{-r:.2f} {-r:.2f} {2 * r:.2f} {2 * r:.2f}">'
            f'<defs><radialGradient id="{gid}" gradientUnits="userSpaceOnUse" cx="0" cy="0" r="{r:.2f}">'
            '<stop offset="0" stop-color="#7d5a1d"/><stop offset=".3" stop-color="#d9b56a"/>'
            '<stop offset=".62" stop-color="#8f6a26"/><stop offset=".8" stop-color="#f3dc9c"/>'
            '<stop offset=".9" stop-color="#b98c3c"/><stop offset="1" stop-color="#ecd08a"/></radialGradient></defs>'
            f'<path d="{gear_path(teeth, m, spokes, phase)}" fill="url(#{gid})" fill-rule="evenodd" '
            'stroke="#f7e6b4" stroke-width=".45" stroke-linejoin="round"/>'
            f'<g fill="none" stroke="#5e4212" stroke-opacity=".55" stroke-width=".5">'
            f'<circle r="{rp - m * 1.5:.2f}"/><circle r="{rp - m * 1.85:.2f}"/><circle r="{m * 2.1:.2f}"/></g></svg>')


GEARS = (24, 12)            # 歯数。回る速さは歯数に反比例（CSS の 72秒 / 36秒 と対応）


def hero_gears() -> str:
    """見出しの噛み合う2枚の歯車。中心距離と歯の向きを計算で合わせる。"""
    m, (n1, n2) = 3.9, GEARS
    x1, y1 = 338.0, 58.0
    ang = math.radians(140)                              # 大→小の向き（画面の左下）
    dist = m * (n1 + n2) / 2
    x2, y2 = x1 + dist * math.cos(ang), y1 + dist * math.sin(ang)
    # 大の歯が小の方を向いた時、小は大の方に「谷」を向ける（半歯ずらす）
    return (_gear_svg("g1", x1, y1, n1, m, 6, ang)
            + _gear_svg("g2", x2, y2, n2, m, 4, ang + math.pi + math.pi / n2))


# ---------------- チャート ----------------

W, H, PAD = 320.0, 100.0, 4.0


def _nice(v: float) -> str:
    return f"¥{v:,.0f}"


def spread(ps: list[float], gap: float = 14.0, lo: float = 8.0, hi: float = 92.0) -> list[float]:
    """右端の札の位置(%)を、重ならず・枠からはみ出さないようにずらす（上下の順は保つ）。"""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    out = [min(max(p, lo), hi) for p in ps]
    for a, b in zip(order, order[1:]):                  # 上から順に下へ押す
        out[b] = max(out[b], out[a] + gap)
    if order and out[order[-1]] > hi:                    # 下にはみ出した分を上へ戻す
        out[order[-1]] = hi
        for b, a in zip(order[::-1], order[::-1][1:]):
            out[a] = min(out[a], out[b] - gap)
    return out


def chart(df, code: str, lines: list[tuple[str, float | None, str]], bars: int = 60) -> str:
    """直近 bars 営業日のローソク足＋25日線。lines は (名前, 価格, 種類 tgt/stp/buy/lim) の横線。

    横線が値動きの範囲から大きく外れる時は、足がつぶれないよう線を省く（金額はカードに出ている）。
    data-lo/hi は、app.js が最新株価の目印を動かすための上下の値。
    """
    if df is None or len(df) < 30:
        return ""
    d = df[["Open", "High", "Low", "Close"]].astype(float).dropna()
    ema = d["Close"].ewm(span=25, adjust=False).mean().tail(bars)
    d = d.tail(bars)
    n = len(d)
    lo, hi = float(d["Low"].min()), float(d["High"].max())
    if not (n >= 20 and hi > lo > 0):
        return ""
    span = hi - lo
    keep = [(t, float(v), k) for t, v, k in lines if v and lo - span * .6 <= v <= hi + span * .6]
    lo = min([lo] + [v for _, v, _ in keep])
    hi = max([hi] + [v for _, v, _ in keep])
    y = lambda v: PAD + (hi - v) / (hi - lo) * (H - 2 * PAD)
    step = W / n
    w = step * .64
    wick, body = {"u": [], "d": []}, {"u": [], "d": []}
    for i, (o, h, lw, c) in enumerate(d.itertuples(index=False)):
        k = "u" if c >= o else "d"
        x = (i + .5) * step
        top, bot = y(max(o, c)), y(min(o, c))
        wick[k].append(f"M{x:.1f} {y(h):.1f}V{y(lw):.1f}")
        body[k].append(f"M{x - w / 2:.1f} {top:.1f}h{w:.1f}v{max(bot - top, .8):.1f}h{-w:.1f}z")
    e = "M" + "L".join(f"{(i + .5) * step:.1f} {y(v):.1f}" for i, v in enumerate(ema))
    out = [f'<svg viewBox="0 0 {W:.0f} {H:.0f}" preserveAspectRatio="none" aria-hidden="true">']
    for t, v, k in keep:
        out.append(f'<path class="cl {k}" d="M0 {y(v):.1f}H{W:.0f}"/>')
    for k, col in (("u", UP), ("d", DN)):
        if wick[k]:
            out.append(f'<path class="cw" stroke="{col}" d="{"".join(wick[k])}"/>'
                       f'<path fill="{col}" d="{"".join(body[k])}"/>')
    out.append(f'<path class="ce" stroke="{EMA_C}" d="{e}"/></svg>')
    pct = lambda v: y(v) / H * 100
    tags = "".join(f'<span class="ct {k}" style="top:{p:.1f}%">{t}</span>'
                   for (t, _, k), p in zip(keep, spread([pct(v) for _, v, _ in keep])))
    last = float(d["Close"].iloc[-1])
    first, end = d.index[0], d.index[-1]
    desc = (f"直近{n}営業日の値動き。安値{_nice(float(d['Low'].min()))}、高値{_nice(float(d['High'].max()))}、"
            f"最後の終値{_nice(last)}")
    return (f'<figure class="chart" role="img" aria-label="{desc}">'
            f'<div class="cv">{"".join(out)}{tags}'
            f'<i class="now" data-now="{code}" data-lo="{lo:.2f}" data-hi="{hi:.2f}" style="top:{pct(last):.1f}%"></i></div>'
            f'<figcaption><span>{first:%-m/%-d}</span><span class="ck">25日線</span><span>{end:%-m/%-d}</span>'
            '</figcaption></figure>')
