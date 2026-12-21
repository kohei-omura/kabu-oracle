"""GitHub Pages 用の静的ダッシュボード（docs/index.html）を生成する。

- 全銘柄を分析し、買い/売りTOPをサーバー側で描画。
- 全銘柄の結果をページに埋め込み:
    * 検索バー … コード/名前から即引き（最大5件）
    * マイ銘柄  … ブラウザに保存した自分の銘柄の判定を一覧表示（端末内保存）
  （静的ページなのでサーバー計算不要・CORS問題なし）
"""
from __future__ import annotations
import html
import json
import math
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path

from . import ranking as R
from . import market as M
from . import visual as V
from .config import market_map, load_holdings

JST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parent.parent   # リポジトリ直下
DOCS = ROOT / "docs"
ASSETS = Path(__file__).resolve().parent / "assets"            # アプリのアイコン（和モダンのデザイン）
XMARKET_JS = Path(__file__).resolve().parent / "xmarket.js"   # 株×FX連動（FX Navi・Carry Navi・GLOBE ORACLE と共通）


def _seg(market: str) -> str:
    m = {"prime": ("P", "p"), "standard": ("S", "s"), "growth": ("G", "g")}
    if market not in m:
        return ""
    label, cls = m[market]
    return f'<span class="seg {cls}">{label}</span>'


def _esc(s) -> str:
    return html.escape(str(s))


def _search_key(name: str, code: str) -> str:
    """検索用キー：NFKC正規化＋小文字化＋ひらがな→カタカナ変換した名前＋半角空白＋コード。"""
    s = unicodedata.normalize("NFKC", str(name)).lower()
    kata = "".join(
        chr(ord(ch) + 0x60) if "\u3041" <= ch <= "\u3096" else ch
        for ch in s
    )
    return f"{kata} {str(code).lower()}"


def _score_bar(score: float) -> str:
    pct = max(-100, min(100, score)) / 100
    if pct >= 0:
        return ('<span class="bar"><span class="bar-pos" '
                f'style="width:{pct*50:.0f}%"></span></span>')
    return ('<span class="bar"><span class="bar-neg" '
            f'style="width:{abs(pct)*50:.0f}%;margin-left:{50-abs(pct)*50:.0f}%">'
            '</span></span>')


def _badge(signal: str) -> str:
    m = {"BUY": ("買", "buy"), "SELL": ("売", "sell"), "HOLD": ("待", "hold")}
    label, cls = m.get(signal, ("待", "hold"))
    return f'<span class="badge {cls}">{label}</span>'


def _val_block(price: float, fund) -> str:
    """桐谷方式：3方式の割安/割高チップ＋『割安N/M（購入検討）』判定を描画。"""
    cons = (fund or {}).get("cons")
    if not cons or not cons.get("judg"):
        theo = (fund or {}).get("theo")
        if not theo:
            return ""
        gap = (price / theo - 1) * 100
        lab = "割安" if gap <= -5 else ("割高" if gap >= 5 else "ほぼ適正")
        cls = "und" if gap <= -5 else ("over" if gap >= 5 else "fair")
        return (f'<div class="val"><span class="tchip {cls}">'
                f'理論株価 ¥{theo:,} ・ {lab}</span></div>')
    cmap = {"u": "und", "o": "over", "f": "fair"}
    lmap = {"u": "割安", "o": "割高", "f": "適正"}
    chips = "".join(
        f'<span class="cchip {cmap[d["lab"]]}">{_esc(name)} ¥{d["fair"]:,}'
        f'<i>{lmap[d["lab"]]}</i></span>'
        for name, d in cons["judg"].items())
    und, avail, buy = cons["und"], cons["avail"], cons["buy"]
    vcls = "buy" if buy else ""
    verdict = f'コンセンサス 割安 {und}/{avail}' + ('　✅ 購入検討' if buy else '')
    return (f'<div class="cons"><div class="cchips">{chips}</div>'
            f'<div class="cverdict {vcls}">{verdict}</div></div>')


def _card(rank: int, a, show_levels: bool, market: str = "", chart: str = "") -> str:
    levels = ""
    if show_levels and a.entry and a.target and a.stop:
        rr = f' ・ RR {a.rr}' if a.rr else ''
        levels = ('<div class="levels">'
                  f'<span class="lv tgt">利確 ¥{a.target:,.0f}</span>'
                  f'<span class="lv stp">損切 ¥{a.stop:,.0f}</span>'
                  f'<span class="lv rr">{_esc(rr.strip(" ・"))}</span></div>')
    reasons = ""
    if a.reasons:
        chips = "".join(f'<span class="chip">{_esc(r)}</span>'
                        for r in a.reasons[:3])
        reasons = f'<div class="reasons">{chips}</div>'
    fund = ""
    if a.fund:
        f = a.fund
        fc = []
        if f.get("per") is not None: fc.append(f'<span class="fchip">PER {f["per"]:.1f}</span>')
        if f.get("pbr") is not None: fc.append(f'<span class="fchip">PBR {f["pbr"]:.2f}</span>')
        if f.get("roe") is not None: fc.append(f'<span class="fchip">ROE {f["roe"]:.1f}%</span>')
        if f.get("divy") is not None: fc.append(f'<span class="fchip">利回り {f["divy"]:.1f}%</span>')
        if f.get("growth") is not None: fc.append(f'<span class="fchip">増益 {f["growth"]:+.0f}%</span>')
        if fc:
            fund = f'<div class="funds">{"".join(fc)}</div>'
    val = _val_block(a.price, a.fund)
    ez_html = ""
    ez = getattr(a, "ez", None)
    if ez:
        ezc, dip, hi, gap = _esc(a.code), ez["dip"], ez["hi"], ez["gap"]
        prob = ez.get("prob")
        pn = f' ・ 約定目安 {prob}%' if prob is not None else ''
        if gap < 0.3:
            inner = (f'🎯 指値 ¥{dip:,}（現値付近）'
                     f'<span class="ezn">約定しやすい{pn}</span>')
        else:
            inner = (f'🎯 指値 ¥{dip:,}'
                     f'<span class="ezn">現値比 -{gap:.1f}%{pn}</span>')
        ez_html = (f'<div class="ez" data-ez-c="{ezc}" data-ez-limit="{dip}" '
                   f'data-ez-prob="{prob if prob is not None else ""}">{inner}</div>')
    bt_html = ""
    if a.bt:
        b = a.bt
        items = [f'<span class="btchip win">利確勝率 {b["win_rate"]}%</span>']
        if b.get("days_tp"):
            items.append(f'<span class="btchip">利確まで ~{b["days_tp"]}日</span>')
        if b.get("days_sl"):
            items.append(f'<span class="btchip">損切まで ~{b["days_sl"]}日</span>')
        bt_html = f'<div class="bt">{"".join(items)}</div>'
    has_c = a.combined is not None
    disp = a.combined if has_c else a.score
    sc_cls = "pos" if disp >= 0 else "neg"
    sc_txt = f'複合 {a.combined:.0f}' if has_c else f'{a.score:+.0f}'
    return (f'<div class="card" style="animation-delay:{rank*0.05:.2f}s">'
            f'<div class="row1"><span class="rank">{rank}</span>'
            f'<div class="title"><span class="code">{_esc(a.code)}</span>'
            f'<span class="name">{_esc(a.name)}</span>{_seg(market)}</div>{_badge(a.signal)}</div>'
            f'<div class="row2"><span class="price" data-px="{_esc(a.code)}">¥{a.price:,.0f}</span>'
            f'<span class="score {sc_cls}">{sc_txt}</span>{_score_bar(disp)}</div>'
            f'{levels}{ez_html}{_size_html(a)}{_more(chart + bt_html + fund + val + reasons, "チャート・詳細" if chart else "詳細")}</div>')


RESULT_LABEL = {"win": ("利確", "pos"), "loss": ("損切", "neg"), "time": ("時間切れ", ""),
                "nofill": ("不成立", "mut"), "held": ("保有中", ""), "open": ("翌日待ち", "mut")}


def _perf_section(perf: dict, recs: list) -> str:
    """📈 ランキングの実績：表示どおりに買っていたらどうなったか（手数料・税は含まない）。"""
    n = perf.get("n", 0)
    if not recs:
        return ""
    if n:
        tiles = (
            f'<div class="pt"><span>勝率</span><b>{perf["win"]}%</b>'
            f'<i>95%: {perf["win_lo"]}〜{perf["win_hi"]}%</i></div>'
            f'<div class="pt"><span>平均損益</span><b class="{"pos" if perf["avg"] >= 0 else "neg"}">'
            f'{perf["avg"]:+.2f}%</b><i>95%: {perf["avg_lo"]:+.2f}〜{perf["avg_hi"]:+.2f}%</i></div>'
            f'<div class="pt"><span>約定率</span><b>{perf["fill"] if perf["fill"] is not None else "—"}%</b>'
            f'<i>{perf["tried"]}件中</i></div>')
        if perf.get("vs") is not None:
            tiles += (f'<div class="pt"><span>日経平均との差</span><b class="{"pos" if perf["vs"] >= 0 else "neg"}">'
                      f'{perf["vs"]:+.2f}%</b><i>95%: {perf["vs_lo"]:+.2f}〜{perf["vs_hi"]:+.2f}%</i></div>')
        mix = (f'<div class="pmix">決着 {n}件（利確 {perf["tp"]}・損切 {perf["sl"]}・時間切れ {perf["to"]}）'
               f'／未決 {perf["open"]}件／{_esc(perf.get("since") or "")} から記録</div>')
    else:
        tiles = ""
        mix = (f'<div class="pmix">記録 {len(recs)}件・まだ決着した取引はありません'
               f'（未決 {perf.get("open", 0)}件）</div>')
    rows = []
    shown = sorted([r for r in recs if r.get("s") != "open"],
                   key=lambda r: (r.get("xd") or r.get("fd") or r["d"], r["c"]), reverse=True)[:12]
    for r in shown:
        lab, cls = RESULT_LABEL.get(r.get("s"), ("", ""))
        ret = f'{r["ret"]:+.1f}%' if r.get("ret") is not None else ""
        rows.append(f'<div class="pr"><span class="pd">{_esc(r["d"][5:].replace("-", "/"))}</span>'
                    f'<span class="pc">{_esc(r["c"])}</span><span class="pn">{_esc(r.get("n", ""))}</span>'
                    f'<span class="ps {cls}">{lab}</span><span class="pv {cls}">{ret}</span></div>')
    body = (f'<div class="card perf">{f"<div class=ptiles>{tiles}</div>" if tiles else ""}{mix}'
            f'{"<div class=plist>" + "".join(rows) + "</div>" if rows else ""}'
            '<p class="pnote">※買い候補を「翌営業日に🎯指値で買い、利確/損切に先に届いた方で売る（20営業日で時間切れ）」'
            'とした場合の実績です。同じ日に両方に届いた日は損切として数えています。手数料・税は含みません。'
            '同じ銘柄を持っている間に出た候補は1回と数えます。「日経平均との差」は、同じ期間に日経平均を持っていた場合との差です。'
            '95%の範囲が0をまたぐうちは、良し悪しは言えません。'
            '過去5年の検証（891銘柄）では、テクニカルの選び方は無作為に選んだ場合と差がありませんでした。</p></div>')
    return _section("📈 ランキングの実績", "TRACK RECORD", body, "buy", sid="perf-sec",
                    count=n, open_=False)


FONTS = ASSETS / "fonts"
FONT_FACES = (("KO Gothic", 400, "gothic-400-core"), ("KO Gothic", 700, "gothic-700-core"),
              ("KO Gothic", 400, "gothic-400-names"), ("KO Gothic", 700, "gothic-700-names"),
              ("KO Mincho", 800, "mincho-800"), ("KO Mono", 500, "mono-500"), ("KO Mono", 600, "mono-600"))


def _font_url(name: str) -> str:
    """内容が変わったら URL も変わるようにする（古い書体がキャッシュに残らない）。"""
    import hashlib
    return f"fonts/{name}.woff2?v={hashlib.sha1((FONTS / (name + '.woff2')).read_bytes()).hexdigest()[:8]}"


def _font_css() -> str:
    """同梱した書体（tools/build_fonts.py で作る）。社名用は、その字が画面にある時だけ読み込まれる。"""
    cs = json.loads((FONTS / "charset.json").read_text(encoding="utf-8"))
    rng = ",".join(f"U+{ord(c):X}" for c in cs["names"])
    return "".join(
        f"@font-face{{font-family:'{fam}';font-weight:{w};font-display:swap;src:url({_font_url(n)}) format('woff2')"
        + (f";unicode-range:{rng}" if n.endswith("names") else "") + "}" for fam, w, n in FONT_FACES)


def _font_preload() -> str:
    return "".join(f'<link rel="preload" as="font" type="font/woff2" crossorigin href="{_font_url(n)}">'
                   for n in ("mincho-800", "gothic-700-core", "gothic-400-core"))


def _more(inner: str, label: str = "詳細") -> str:
    """カード内の細かい情報（勝率・財務・根拠）を「詳細▼」にしまう。"""
    if not inner:
        return ""
    return ('<details class="more"><summary><span>' + label + '</span>'
            '<span class="mchev" aria-hidden="true"></span></summary>'
            f'<div class="mbody">{inner}</div></details>')


def _size_html(a) -> str:
    from . import ranking as R
    sz = getattr(a, "size", None)
    txt = R.size_text(sz)
    if not txt:
        return ""
    cls = "psz over" if sz["shares"] <= 0 else "psz"
    return f'<div class="{cls}">{_esc(txt)}</div>'


def _section(title: str, sub: str, cards_html: str, accent: str,
             extra: str = "", head_extra: str = "", sid: str = "", count: int | None = None,
             open_: bool = True, foot: str = "") -> str:
    """▼で折り畳めるセクション。extra=見出し行の右端に置く要素 / head_extra=見出し直下のブロック。"""
    cnt = f'<span class="cnt">{count}</span>' if count is not None else ""
    idattr = f' id="{sid}"' if sid else ""
    return (f'<details class="sec {accent}"{idattr}{" open" if open_ else ""}>'
            f'<summary class="sh"><span class="st">{_esc(title)}</span>{cnt}'
            f'<em>{_esc(sub)}</em>{extra}<span class="chev" aria-hidden="true"></span></summary>'
            f'<div class="sbody">{head_extra}<div class="cards">{cards_html}</div>{foot}</div></details>')


# 長期保有ボタンから holdings.txt を書き換えるための GitHub 設定パネル
# （トークンは端末のブラウザにのみ保存。詳しい手順はパネル内に表示する）
GH_GEAR = '<button type="button" class="ghgear" id="ghgear" title="GitHub連携の設定">⚙</button>'

GH_PANEL = """<div class="ghpanel" id="ghpanel" hidden>
  <p class="ghlead">「長期保有」ボタンで <b>holdings.txt</b> を書き換えるために、GitHubのトークンを1回だけ登録します。</p>
  <ol class="ghsteps">
    <li>GitHub → Settings → Developer settings → <b>Fine-grained tokens</b> → Generate new token</li>
    <li>Repository access: <b>Only select repositories</b> → このリポジトリだけを選択</li>
    <li>Permissions → Repository permissions → <b>Contents: Read and write</b></li>
  </ol>
  <input id="ghtoken" type="password" autocomplete="off" spellcheck="false" placeholder="github_pat_… を貼り付け">
  <div class="ghrow"><input id="ghowner" placeholder="owner" autocapitalize="off" spellcheck="false"><input id="ghrepo" placeholder="repo" autocapitalize="off" spellcheck="false"><input id="ghbranch" placeholder="main" autocapitalize="off" spellcheck="false"></div>
  <div class="ghbtns"><button type="button" id="ghsave">保存</button><button type="button" id="ghdel">削除</button><span class="ghstat" id="ghstat"></span></div>
  <p class="ghnote">※トークンはこの端末のブラウザ(localStorage)にのみ保存され、リポジトリには書き込まれません。権限は上記の最小構成にしてください。</p>
</div>"""


# 長期見通しで使う年成長率の上限（高い増益率がそのまま何年も続く前提は取らない）
LT_MAX_GROWTH = 0.15
LT_YEARS = (1, 3, 5)


def _long_outlook(price: float, fund) -> dict | None:
    """長期保有した場合の目安株価（理論株価＋利益成長率）。算出不可なら None。

    年成長率 g ＝ min(増益率, 持続可能成長率 ROE×(1−配当性向), 15%) を 0〜15% にクランプ。
    n年後 ＝ 現値×(1+g)^n（PER 維持・年率一定の前提）。
    長期目標 ＝ 理論株価3方式（株マップ/PER/ROE）の中央値。到達目安年数も出す。
    """
    if not fund or not price or price <= 0:
        return None
    cands = []
    if fund.get("growth") is not None:
        cands.append(fund["growth"] / 100.0)          # 増益率
    roe, eps, div = fund.get("roe"), fund.get("eps"), fund.get("div")
    if roe is not None and roe > 0:
        payout = 0.0
        if div and eps and eps > 0:
            payout = max(0.0, min(div / eps, 1.0))    # 配当性向
        cands.append(roe / 100.0 * (1.0 - payout))    # 持続可能成長率
    if not cands:
        return None
    g = max(0.0, min(min(cands), LT_MAX_GROWTH))
    fairs = sorted(float(d["fair"]) for d in ((fund.get("cons") or {}).get("judg") or {}).values()
                   if d.get("fair"))
    if fairs:
        i = len(fairs) // 2
        target = fairs[i] if len(fairs) % 2 else (fairs[i - 1] + fairs[i]) / 2
    else:
        target = float(fund["theo"]) if fund.get("theo") else None
    years = None
    if target and target > price and g > 0:
        years = round(math.log(target / price) / math.log(1 + g), 1)
    return {
        "g": round(g * 100, 1),
        "proj": [(n, round(price * (1 + g) ** n)) for n in LT_YEARS],
        "target": round(target) if target else None,
        "years": years,
        "div5": round(div * 5) if div else None,
        "flat": (min(cands) <= 0),                    # 減益予想などで横ばい想定にした
    }


def _long_box(price: float, fund, on: bool) -> str:
    """長期見通しブロック。ONのときだけ表示（OFFでも hidden で埋めておきJSで切替）。"""
    o = _long_outlook(price, fund)
    if not o:
        return ('<div class="ltbox" data-ltbox hidden><div class="ltnote">'
                '財務データが未取得のため、長期の目安株価は表示できません。</div></div>')
    chips = "".join(f'<span class="ltc" data-lt-n="{n}">{n}年後 <b>¥{v:,}</b></span>'
                    for n, v in o["proj"])
    glabel = "横ばい想定" if o["flat"] else "年 +{:.1f}% 想定".format(o["g"])
    head = (f'<div class="lthd">📈 長期保有の目安'
            f'<span class="ltg">{glabel}</span></div>')
    notes = []
    if o["target"]:
        if o["years"]:
            yr = f' ・ 到達目安 約{o["years"]:.1f}年'
        elif o["target"] <= price:
            yr = ' ・ すでに到達'
        else:
            yr = ''
        notes.append(f'長期目標 ¥{o["target"]:,}（理論株価の中央値）'
                     f'<span data-lt-years>{yr}</span>')
    if o["div5"]:
        notes.append(f'配当 5年累計 ¥{o["div5"]:,}/株')
    note = f'<div class="ltnote">{" ／ ".join(notes)}</div>' if notes else ""
    hid = "" if on else " hidden"
    # data-lt-g / data-lt-target は app.js が最新株価で n年後を計算し直すために使う
    return (f'<div class="ltbox" data-ltbox data-lt-g="{o["g"]}" '
            f'data-lt-target="{o["target"] or ""}"{hid}>{head}'
            f'<div class="ltrow">{chips}</div>{note}'
            '<div class="ltnote2">※PER維持・年率一定で伸ばした単純計算です。予想や保証ではありません。</div>'
            '</div>')


def fixed_levels(h: dict, atr: float, cur: float, cfg: dict, st: dict):
    """保有銘柄の利確/損切。買値を基準に一度だけ計算して固定する（株価が動いても変わらない）。

    ・holdings.txt で利確/損切を手動指定していれば、それが最優先
    ・無ければ 利確＝買値＋ATR×倍率 / 損切＝買値−ATR×倍率 を、その銘柄を初めて見たときの
      ATR で計算して data/state.json の levels に保存し、以後はずっとその値を使う
    ・損切は買値の -risk.max_stop_pct% より深くしない（長期保有は max_stop_pct_long）
    ・買ってからの最高値（hi）が利確までの道のりの risk.breakeven_at 以上に届いたら、
      損切を買値に引き上げる（建値ストップ。検証で逆効果だったため既定は 0＝使わない）
    ・買値を書き換えたとき（買い増しで平均単価が変わった等）だけ計算し直す
    ・ATR が出せないときは作らない（利確=損切=買値 になって誤発報するのを防ぐ）
    返り値 (利確, 損切)。決められない側は None。
    """
    from . import signals as S
    tgt, stp = h.get("target"), h.get("stop")
    if tgt is not None and stp is not None:
        return tgt, stp
    buy = h.get("buy")
    long = bool(h.get("long"))
    levels = st.setdefault("levels", {})
    lv = levels.get(h["code"])
    today = M.now_jst().date().isoformat()
    if not (lv and lv.get("buy") == buy and lv.get("target") and lv.get("stop")):
        if not atr or atr <= 0 or not (buy or cur):
            return tgt, stp
        at, as_ = S.holding_levels(buy or cur, atr, cfg)
        since = (lv or {}).get("since") or (lv or {}).get("set") or today
        lv = {"buy": buy, "target": at, "stop": as_, "atr": round(float(atr), 2),
              "set": today, "since": since}
        levels[h["code"]] = lv
    lv.setdefault("since", lv.get("set") or today)
    if cur:
        lv["hi"] = max(float(lv.get("hi") or 0), float(cur))
    t = lv["target"] if tgt is None else tgt
    s = S.cap_stop(buy or cur, lv["stop"], cfg, long) if stp is None else stp
    be = float((cfg.get("risk") or {}).get("breakeven_at") or 0)
    hit = be > 0 and buy and t and t > buy and lv.get("hi", 0) >= buy + (t - buy) * be
    if stp is None and buy and (hit or lv.get("be")):     # 一度引き上げた損切は、設定を切っても下げない
        s = max(s, float(buy))
        if not lv.get("be"):
            lv["be"], lv["be_told"] = True, False   # 次の保有チェックで1回だけ知らせる
    return t, s


def held_days(st: dict, code: str) -> int | None:
    """買ってから（＝この銘柄を初めて保有に見つけてから）の日数。"""
    lv = (st.get("levels") or {}).get(code) or {}
    since = lv.get("since") or lv.get("set")
    if not since:
        return None
    try:
        from datetime import date
        return (M.now_jst().date() - date.fromisoformat(since)).days
    except ValueError:
        return None


def _holding_levels(h, a, cfg, st):
    return fixed_levels(h, a.atr, a.price, cfg, st)


def _yen(v) -> str:
    return f"¥{v:,.0f}" if v is not None else "—"


def _pct_from(base, v) -> str:
    return f"（{(v / base - 1) * 100:+.1f}%）" if base and v else ""


def _holding_card(h, a, cfg, st, df=None) -> str:
    code = h["code"]
    buy = h.get("buy")
    if a is None:
        lt_on = bool(h.get("long"))
        return (f'<div class="card" data-hold-long="{"1" if lt_on else "0"}">'
                '<div class="row1"><div class="title">'
                f'<span class="code">{_esc(code)}</span>'
                '<span class="name">データ取得待ち</span></div></div>'
                f'<div class="ltbar"><button type="button" class="ltbtn{" on" if lt_on else ""}" '
                f'data-lt="{_esc(code)}" aria-pressed="{"true" if lt_on else "false"}">'
                f'{"🌱 長期保有中" if lt_on else "☾ 長期保有"}</button>'
                f'<span class="ltmsg" data-ltmsg>{"利確通知OFF" if lt_on else ""}</span></div></div>')
    cur, name = a.price, a.name
    tgt, stp = _holding_levels(h, a, cfg, st)   # 決められない側は None（上場直後など）
    pl = ((cur - buy) / buy * 100) if buy else 0.0
    pl_cls = "pos" if pl >= 0 else "neg"
    if tgt is not None and cur >= tgt:
        st_label, st_cls = "利確圏", "buy"
    elif stp is not None and cur <= stp:
        st_label, st_cls = "損切圏", "sell"
    else:
        st_label, st_cls = "保有中", "hold"
    buy_s = f"¥{buy:,.0f}" if buy else "—"
    fund = ""
    if a.fund:
        f = a.fund
        fc = []
        if a.combined is not None:
            fc.append(f'<span class="fchip cmb">複合 {a.combined:.0f}</span>')
        if f.get("per") is not None: fc.append(f'<span class="fchip">PER {f["per"]:.1f}</span>')
        if f.get("pbr") is not None: fc.append(f'<span class="fchip">PBR {f["pbr"]:.2f}</span>')
        if f.get("roe") is not None: fc.append(f'<span class="fchip">ROE {f["roe"]:.1f}%</span>')
        if f.get("divy") is not None: fc.append(f'<span class="fchip">利回り {f["divy"]:.1f}%</span>')
        if f.get("growth") is not None: fc.append(f'<span class="fchip">増益 {f["growth"]:+.0f}%</span>')
        if fc:
            fund = f'<div class="funds">{"".join(fc)}</div>'
    val = _val_block(cur, a.fund)
    sig_badge = _badge(a.signal)
    bt_html = ""
    if a.bt:
        b = a.bt
        items = [f'<span class="btchip win">利確勝率 {b["win_rate"]}%</span>']
        if b.get("days_tp"):
            items.append(f'<span class="btchip">利確まで ~{b["days_tp"]}日</span>')
        if b.get("days_sl"):
            items.append(f'<span class="btchip">損切まで ~{b["days_sl"]}日</span>')
        bt_html = f'<div class="bt">{"".join(items)}</div>'
    sell_warn = ""
    if a.signal == "SELL":
        sell_warn = '<div class="hsell">⚠ テクニカルは売りシグナル</div>'
    reasons = ""
    if a.reasons:
        chips = "".join(f'<span class="chip">{_esc(r)}</span>' for r in a.reasons[:3])
        reasons = f'<div class="reasons">{chips}</div>'
    # 長期保有トグル。ONなら利確通知OFF＋長期見通しを表示（実体は holdings.txt の「長期」）
    lt_on = bool(h.get("long"))
    lt_bar = (f'<div class="ltbar">'
              f'<button type="button" class="ltbtn{" on" if lt_on else ""}" '
              f'data-lt="{_esc(code)}" aria-pressed="{"true" if lt_on else "false"}">'
              f'{"🌱 長期保有中" if lt_on else "☾ 長期保有"}</button>'
              f'<span class="ltmsg" data-ltmsg>{"利確通知OFF" if lt_on else ""}</span></div>')
    lt_box = _long_box(cur, a.fund, lt_on)
    # data-hold-* は app.js が最新株価で損益%・状態を計算し直すために使う
    return (f'<div class="card" data-hold="{_esc(code)}" '
            f'data-hold-buy="{buy if buy else ""}" '
            f'data-hold-tgt="{tgt if tgt is not None else ""}" '
            f'data-hold-stp="{stp if stp is not None else ""}" '
            f'data-hold-long="{"1" if lt_on else "0"}"><div class="row1">'
            f'<div class="title"><span class="code">{_esc(code)}</span>'
            f'<span class="name">{_esc(name)}</span></div>'
            f'<span class="hstat {st_cls}" data-hold-st>{st_label}</span>{sig_badge}</div>'
            f'<div class="row2"><span class="price" data-px="{_esc(code)}">¥{cur:,.0f}</span>'
            f'<span class="score {pl_cls}" data-hold-pl>{pl:+.1f}%</span></div>'
            f'<div class="levels"><span class="lv">買値 {buy_s}</span>'
            f'<span class="lv tgt">利確 {_yen(tgt)}{_pct_from(buy, tgt)}</span>'
            f'<span class="lv stp">損切 {_yen(stp)}{_pct_from(buy, stp)}</span></div>'
            f'{V.chart(df, _esc(code), [("利確", tgt, "tgt"), ("買値", buy, "buy"), ("損切", stp, "stp")])}'
            f'{_risk_chips(h, st, pl, cfg)}'
            f'{sell_warn}{lt_bar}{lt_box}{_more(bt_html + fund + val + reasons)}</div>')


def _risk_chips(h: dict, st: dict, pl: float, cfg: dict) -> str:
    """保有日数・建値ストップ・時間切れの目印。"""
    rc = cfg.get("risk") or {}
    lv = (st.get("levels") or {}).get(h["code"]) or {}
    days = held_days(st, h["code"])
    chips = []
    if days is not None:
        chips.append(f'<span class="btchip">保有 {days}日</span>')
    if lv.get("be") and h.get("stop") is None:
        chips.append('<span class="btchip win" data-be>🔒 建値ストップ（損切＝買値）</span>')
    lim = int(rc.get("time_stop_days") or 0)
    if lim and days is not None and days >= lim and not h.get("long"):
        # 伸びたかどうかは株価で変わるので、目印は常に置いて表示だけ切り替える
        # （app.js が最新株価で損益を計算し直す時に、基準以上なら隠す）
        mn = float(rc.get("time_stop_min_pct", 2))
        hid = " hidden" if pl >= mn else ""
        chips.append(f'<span class="btchip lose" data-ts-min="{mn:g}"{hid}>⏳ {lim}日経っても伸びず→見直し</span>')
    return f'<div class="bt">{"".join(chips)}</div>' if chips else ""


CSS = """
/* ===== 和モダン・インダストリアル 第2版 ─ 藍の空に金砂子・組子の回路・歯車、青海波と霞で和紙へ。ガラスの札 ===== */
:root{
  color-scheme:light;
  --washi:#f4efe4; --washi2:#ebe4d4; --paper:#fffcf6; --paper2:#faf6ec;
  --ai:#1b2a4a; --ai-d:#0d1730; --ai-l:#3a5488; --ai-t:rgba(27,42,74,.07);
  --shu:#cf4527; --shu-d:#a8321a; --shu-t:rgba(207,69,39,.10);
  --gold:#a8802f; --gold-l:#d9b56a; --gold-d:#8a6620;
  --gold-g:linear-gradient(135deg,#f3dc9c,#cda24c 45%,#8f6a22);
  --shu-g:linear-gradient(145deg,#e35d3d,#c33e22 60%,#9f2c15);
  --ink:#1b2133; --fg:#1b2133; --mut:#5a6174; --mut2:#666c7c;
  --line:rgba(27,42,74,.12); --line2:rgba(27,42,74,.2);
  --bg:var(--washi); --bg2:var(--paper2); --card:var(--paper); --card2:var(--paper2);
  --buy:#1d7a50; --sell:#b62a3d; --hold:#6b7286; --blue:var(--ai-l);
  --buy-t:rgba(29,122,80,.09); --sell-t:rgba(182,42,61,.08);
  --mono:'KO Mono','KO Gothic',ui-monospace,monospace; --mincho:'KO Mincho','Hiragino Mincho ProN',serif;
  --r:14px; --sat:env(safe-area-inset-top,0px); --hh:350px;
  --glass:rgba(255,253,248,.58); --glass2:rgba(255,254,251,.74);
  --sh:0 1px 0 rgba(255,255,255,.85) inset,0 10px 26px -14px rgba(13,23,48,.32),0 2px 6px -3px rgba(13,23,48,.1);
}
@media (min-width:600px){:root{--hh:262px}}
*{box-sizing:border-box;margin:0;padding:0}
html{-webkit-text-size-adjust:100%;scroll-padding-top:calc(var(--sat) + 64px);background:var(--ai-d)}
body{position:relative;min-height:100vh;
  font-family:'KO Gothic',-apple-system,BlinkMacSystemFont,sans-serif;color:var(--ink);
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='260' height='260'%3E %3Cfilter id='a'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.85' numOctaves='2' stitchTiles='stitch'/%3E %3CfeColorMatrix values='0 0 0 0 .36 0 0 0 0 .31 0 0 0 0 .22 0 0 0 .075 0'/%3E%3C/filter%3E %3Cfilter id='b'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.012 .22' numOctaves='3' seed='7' stitchTiles='stitch'/%3E %3CfeColorMatrix values='0 0 0 0 .5 0 0 0 0 .45 0 0 0 0 .35 0 0 0 .11 -.035'/%3E%3C/filter%3E %3Crect width='100%25' height='100%25' filter='url(%23a)'/%3E%3Crect width='100%25' height='100%25' filter='url(%23b)'/%3E%3C/svg%3E"),url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='300' height='300'%3E%3Cpolygon points='20.6,68.5 23.0,68.9 22.8,70.9 20.9,70.6' transform='rotate(77 21 69)' fill='%23c49a45' opacity='0.21'/%3E%3Cpolygon points='84.1,275.2 85.8,275.5 85.7,277.0 84.2,276.7' transform='rotate(1 84 275)' fill='%23c49a45' opacity='0.15'/%3E%3Cpolygon points='133.7,18.1 135.4,18.4 135.3,19.9 133.9,19.6' transform='rotate(33 134 18)' fill='%23c49a45' opacity='0.20'/%3E%3Cpolygon points='39.5,108.6 42.5,109.1 42.2,111.6 39.8,111.2' transform='rotate(88 39 109)' fill='%23c49a45' opacity='0.22'/%3E%3Cpolygon points='207.4,175.3 209.0,175.6 208.9,177.0 207.5,176.7' transform='rotate(3 207 175)' fill='%23c49a45' opacity='0.10'/%3E%3Cpolygon points='273.1,210.3 276.2,210.8 275.9,213.4 273.4,213.0' transform='rotate(2 273 210)' fill='%23c49a45' opacity='0.21'/%3E%3Cpolygon points='144.7,219.1 146.6,219.4 146.4,221.1 144.9,220.8' transform='rotate(90 145 219)' fill='%23c49a45' opacity='0.11'/%3E%3Cpolygon points='163.8,221.1 166.8,221.6 166.5,224.1 164.1,223.7' transform='rotate(66 164 221)' fill='%23c49a45' opacity='0.23'/%3E%3Cpolygon points='238.0,274.5 240.0,274.8 239.8,276.5 238.2,276.2' transform='rotate(62 238 275)' fill='%23c49a45' opacity='0.26'/%3E%3C/svg%3E"),url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='112' height='112' viewBox='0 0 112 112'%3E %3Cg fill='none' stroke='%231b2a4a' stroke-opacity='0.06' stroke-width='1'%3E %3Cpath d='M0 56H38M74 56H112M56 0V38M56 74V112'/%3E %3Cpath d='M56 38L74 56L56 74L38 56Z'/%3E%3Cpath d='M56 44L68 56L56 68L44 56Z'/%3E %3Cpath d='M14 14L30 30M98 14L82 30M14 98L30 82M98 98L82 82'/%3E %3Cpath d='M30 30H44V18M82 82H68V94M82 30V44H94M30 82V68H18'/%3E %3Ccircle cx='44' cy='18' r='2.2'/%3E%3Ccircle cx='68' cy='94' r='2.2'/%3E%3Ccircle cx='94' cy='44' r='2.2'/%3E%3Ccircle cx='18' cy='68' r='2.2'/%3E %3Cg stroke-width='3.2' stroke-dasharray='2.6 2.64'%3E%3Ccircle cx='0' cy='0' r='11'/%3E%3Ccircle cx='112' cy='0' r='11'/%3E%3Ccircle cx='0' cy='112' r='11'/%3E%3Ccircle cx='112' cy='112' r='11'/%3E%3C/g%3E %3Ccircle cx='0' cy='0' r='6'/%3E%3Ccircle cx='112' cy='0' r='6'/%3E%3Ccircle cx='0' cy='112' r='6'/%3E%3Ccircle cx='112' cy='112' r='6'/%3E %3C/g%3E%3C/svg%3E"),linear-gradient(180deg,var(--washi),var(--washi2));
  background-size:260px 260px,300px 300px,112px 112px,auto;
  line-height:1.65;font-feature-settings:"palt";
  padding:var(--sat) 0 calc(48px + env(safe-area-inset-bottom));
  -webkit-font-smoothing:antialiased;-webkit-tap-highlight-color:transparent}
/* 画面上端（時計の帯）：スクロールしても藍のガラスで覆う */
body::after{content:"";position:fixed;left:0;right:0;top:0;height:var(--sat);z-index:40;
  background:rgba(13,23,48,.86);-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px)}
.wrap{position:relative;z-index:1;max-width:720px;margin:0 auto;padding:0 14px}

/* --- 藍の空：画面いっぱいに広げ、青海波と霞で和紙へ溶け込ませる（枠で区切らない） --- */
.sky{position:absolute;left:0;right:0;top:0;height:calc(var(--sat) + var(--hh) + 210px);z-index:0;overflow:hidden;pointer-events:none;
  background:
    radial-gradient(120% 70% at 85% 0%,rgba(110,140,205,.32),transparent 60%),
    radial-gradient(90% 60% at 0% 30%,rgba(207,69,39,.10),transparent 60%),
    linear-gradient(180deg,#081230 0%,#0f1d44 38%,#18295a 62%,#2a3f72 78%,#8c9bbb 90%,#d9d8d4 96%,var(--washi) 100%);
  -webkit-mask-image:linear-gradient(180deg,#000 calc(100% - 150px),transparent);mask-image:linear-gradient(180deg,#000 calc(100% - 150px),transparent)}
.sky::before{content:"";position:absolute;inset:0;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='112' height='112' viewBox='0 0 112 112'%3E %3Cg fill='none' stroke='%23d9b56a' stroke-opacity='0.17' stroke-width='1'%3E %3Cpath d='M0 56H38M74 56H112M56 0V38M56 74V112'/%3E %3Cpath d='M56 38L74 56L56 74L38 56Z'/%3E%3Cpath d='M56 44L68 56L56 68L44 56Z'/%3E %3Cpath d='M14 14L30 30M98 14L82 30M14 98L30 82M98 98L82 82'/%3E %3Cpath d='M30 30H44V18M82 82H68V94M82 30V44H94M30 82V68H18'/%3E %3Ccircle cx='44' cy='18' r='2.2'/%3E%3Ccircle cx='68' cy='94' r='2.2'/%3E%3Ccircle cx='94' cy='44' r='2.2'/%3E%3Ccircle cx='18' cy='68' r='2.2'/%3E %3Cg stroke-width='3.2' stroke-dasharray='2.6 2.64'%3E%3Ccircle cx='0' cy='0' r='11'/%3E%3Ccircle cx='112' cy='0' r='11'/%3E%3Ccircle cx='0' cy='112' r='11'/%3E%3Ccircle cx='112' cy='112' r='11'/%3E%3C/g%3E %3Ccircle cx='0' cy='0' r='6'/%3E%3Ccircle cx='112' cy='0' r='6'/%3E%3Ccircle cx='0' cy='112' r='6'/%3E%3Ccircle cx='112' cy='112' r='6'/%3E %3C/g%3E%3C/svg%3E"),url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='240' height='240'%3E%3Cpolygon points='108.6,134.3 112.6,134.9 112.2,138.3 109.0,137.7' transform='rotate(42 109 134)' fill='%23e9c879' opacity='0.50'/%3E%3Cpolygon points='141.0,44.3 143.9,44.8 143.6,47.2 141.3,46.8' transform='rotate(57 141 44)' fill='%23e9c879' opacity='0.65'/%3E%3Cpolygon points='22.6,72.8 24.4,73.1 24.2,74.7 22.8,74.4' transform='rotate(73 23 73)' fill='%23e9c879' opacity='0.60'/%3E%3Cpolygon points='10.1,235.7 14.2,236.3 13.7,239.8 10.5,239.2' transform='rotate(59 10 236)' fill='%23e9c879' opacity='0.56'/%3E%3Cpolygon points='37.8,3.6 40.8,4.0 40.5,6.6 38.1,6.1' transform='rotate(5 38 4)' fill='%23e9c879' opacity='0.35'/%3E%3Cpolygon points='58.1,7.2 60.9,7.6 60.6,10.0 58.3,9.6' transform='rotate(40 58 7)' fill='%23e9c879' opacity='0.67'/%3E%3Cpolygon points='124.6,153.7 127.5,154.1 127.2,156.6 124.9,156.1' transform='rotate(60 125 154)' fill='%23e9c879' opacity='0.48'/%3E%3Cpolygon points='66.8,239.4 70.9,240.1 70.5,243.6 67.2,243.0' transform='rotate(76 67 239)' fill='%23e9c879' opacity='0.60'/%3E%3Cpolygon points='75.7,55.1 78.0,55.5 77.8,57.5 75.9,57.1' transform='rotate(6 76 55)' fill='%23e9c879' opacity='0.63'/%3E%3Cpolygon points='96.1,203.2 98.7,203.6 98.4,205.8 96.4,205.4' transform='rotate(86 96 203)' fill='%23e9c879' opacity='0.67'/%3E%3Cpolygon points='0.1,50.3 4.1,50.9 3.7,54.3 0.5,53.7' transform='rotate(42 0 50)' fill='%23e9c879' opacity='0.74'/%3E%3Cpolygon points='95.4,17.5 98.6,18.0 98.3,20.8 95.7,20.3' transform='rotate(70 95 18)' fill='%23e9c879' opacity='0.38'/%3E%3Cpolygon points='20.9,79.8 25.0,80.4 24.6,83.9 21.3,83.3' transform='rotate(68 21 80)' fill='%23e9c879' opacity='0.31'/%3E%3Cpolygon points='59.1,24.3 60.9,24.5 60.7,26.0 59.3,25.7' transform='rotate(72 59 24)' fill='%23e9c879' opacity='0.34'/%3E%3Cpolygon points='134.2,107.4 136.3,107.7 136.1,109.5 134.4,109.2' transform='rotate(66 134 107)' fill='%23e9c879' opacity='0.32'/%3E%3Cpolygon points='154.5,28.0 157.2,28.4 156.9,30.7 154.8,30.3' transform='rotate(19 154 28)' fill='%23e9c879' opacity='0.38'/%3E%3Cpolygon points='233.0,192.8 235.4,193.2 235.2,195.2 233.3,194.9' transform='rotate(80 233 193)' fill='%23e9c879' opacity='0.36'/%3E%3Cpolygon points='94.6,205.1 97.9,205.5 97.6,208.3 95.0,207.8' transform='rotate(9 95 205)' fill='%23e9c879' opacity='0.74'/%3E%3Cpolygon points='51.2,62.0 54.8,62.5 54.4,65.6 51.5,65.1' transform='rotate(30 51 62)' fill='%23e9c879' opacity='0.40'/%3E%3Cpolygon points='17.6,21.6 20.7,22.1 20.4,24.7 17.9,24.3' transform='rotate(22 18 22)' fill='%23e9c879' opacity='0.55'/%3E%3Cpolygon points='89.2,108.8 93.3,109.4 92.9,112.9 89.6,112.2' transform='rotate(44 89 109)' fill='%23e9c879' opacity='0.54'/%3E%3Cpolygon points='208.0,43.9 210.0,44.2 209.8,45.9 208.2,45.6' transform='rotate(82 208 44)' fill='%23e9c879' opacity='0.66'/%3E%3Cpolygon points='59.9,45.6 63.4,46.1 63.0,49.1 60.2,48.5' transform='rotate(85 60 46)' fill='%23e9c879' opacity='0.35'/%3E%3Cpolygon points='228.0,211.7 231.2,212.2 230.9,214.9 228.3,214.4' transform='rotate(38 228 212)' fill='%23e9c879' opacity='0.30'/%3E%3Cpolygon points='9.3,231.0 11.5,231.4 11.3,233.3 9.5,232.9' transform='rotate(63 9 231)' fill='%23e9c879' opacity='0.38'/%3E%3Cpolygon points='197.7,143.2 200.1,143.5 199.8,145.5 197.9,145.2' transform='rotate(16 198 143)' fill='%23e9c879' opacity='0.61'/%3E%3C/svg%3E");background-size:112px 112px,240px 240px;
  -webkit-mask-image:linear-gradient(180deg,#000 55%,transparent 85%);mask-image:linear-gradient(180deg,#000 55%,transparent 85%);opacity:.95}
.sky .wave{position:absolute;left:0;right:0;top:calc(var(--sat) + var(--hh) - 78px);height:150px;
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='40'%3E %3Cg fill='none' stroke='%237d9bd6' stroke-opacity='0.5' stroke-width='1.1'%3E%3Ccircle cx='40' cy='0' r='20' fill='%2318295a'/%3E%3Ccircle cx='40' cy='0' r='19'/%3E%3Ccircle cx='40' cy='0' r='14.5'/%3E%3Ccircle cx='40' cy='0' r='10'/%3E%3Ccircle cx='40' cy='0' r='5.5'/%3E%3Ccircle cx='0' cy='20' r='20' fill='%2318295a'/%3E%3Ccircle cx='0' cy='20' r='19'/%3E%3Ccircle cx='0' cy='20' r='14.5'/%3E%3Ccircle cx='0' cy='20' r='10'/%3E%3Ccircle cx='0' cy='20' r='5.5'/%3E%3Ccircle cx='80' cy='20' r='20' fill='%2318295a'/%3E%3Ccircle cx='80' cy='20' r='19'/%3E%3Ccircle cx='80' cy='20' r='14.5'/%3E%3Ccircle cx='80' cy='20' r='10'/%3E%3Ccircle cx='80' cy='20' r='5.5'/%3E%3Ccircle cx='40' cy='40' r='20' fill='%2318295a'/%3E%3Ccircle cx='40' cy='40' r='19'/%3E%3Ccircle cx='40' cy='40' r='14.5'/%3E%3Ccircle cx='40' cy='40' r='10'/%3E%3Ccircle cx='40' cy='40' r='5.5'/%3E%3C/g%3E%3C/svg%3E");background-size:56px 28px;
  -webkit-mask-image:linear-gradient(180deg,transparent,#000 35%,#000 60%,transparent);mask-image:linear-gradient(180deg,transparent,#000 35%,#000 60%,transparent)}
.sky .kasumi{position:absolute;left:-10%;right:-10%;top:calc(var(--sat) + var(--hh) + 20px);height:120px;
  -webkit-mask-image:linear-gradient(180deg,#000 45%,transparent);mask-image:linear-gradient(180deg,#000 45%,transparent);
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='600' height='120' viewBox='0 0 600 120'%3E %3Cg fill='%23f4efe4'%3E%3Cpath d='M0 70 C60 70 70 52 130 52 H330 C380 52 385 70 430 70 H600 V120 H0Z' opacity='.55'/%3E %3Cpath d='M0 96 C40 96 50 82 100 82 H250 C290 82 300 96 340 96 H520 C560 96 570 96 600 96 V120 H0Z' opacity='.8'/%3E%3C/g%3E%3C/svg%3E");background-size:600px 120px;background-repeat:repeat-x;opacity:.3}
.sky .in{position:absolute;inset:0;max-width:720px;margin:0 auto}
.hbox{position:absolute;right:0;top:calc(var(--sat) + 6px);width:min(100%,460px);height:var(--hh);display:flex;align-items:flex-end;justify-content:flex-end}
.hb2{position:relative;width:min(100%,calc(var(--hh)*400/260));aspect-ratio:400/260}
.hart{position:absolute;inset:0;width:100%;height:100%}
.gear{position:absolute;display:block;opacity:.62;will-change:transform;animation:spin 72s linear infinite}
.gear.g2{animation:spin 36s linear infinite reverse}
.sky.rest .gear{animation-play-state:paused}
.hart .rise{stroke-dasharray:520;stroke-dashoffset:520;animation:draw 2.2s cubic-bezier(.3,.7,.2,1) .2s forwards}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes draw{to{stroke-dashoffset:0}}

/* --- 見出し：空の上に直接のせる --- */
header{position:relative;min-height:var(--hh);padding:24px 4px 92px;color:#f3efe6}
.brand{display:flex;align-items:center;gap:13px;flex-wrap:wrap}
.logo{position:relative;width:46px;height:46px;flex:none;display:grid;place-items:center;border-radius:7px;
  font-family:var(--mincho);font-weight:800;font-size:26px;color:#fff6ea;background:var(--shu-g);
  box-shadow:0 0 0 2px rgba(255,240,220,.22) inset,0 0 0 1px #8f2a13,0 0 0 4px rgba(217,181,106,.35),0 10px 22px -8px rgba(207,69,39,.85);transform:rotate(-3deg)}
.logo::after{content:"";position:absolute;inset:3px;border:1.5px solid rgba(255,240,225,.55);border-radius:4px}
.brand h1{font-family:var(--mincho);font-weight:800;font-size:30px;letter-spacing:.1em;line-height:1.1;
  background:linear-gradient(180deg,#fffaf0 25%,#efd79c 70%,#c99a45);-webkit-background-clip:text;background-clip:text;color:transparent;
  filter:drop-shadow(0 2px 8px rgba(5,10,25,.75))}
.brand .en{flex-basis:100%;margin-top:-6px;padding-left:59px;font-family:var(--mono);font-size:9.5px;letter-spacing:.44em;color:#d9b56a;text-transform:uppercase}
.meta{font-family:var(--mono);font-size:11px;color:#d3dbec;margin-top:16px;display:flex;gap:7px;flex-wrap:wrap}
.meta span:not(:empty),.regime,header .xapp,.refresh{
  background:linear-gradient(180deg,rgba(255,255,255,.14),rgba(255,255,255,.05))!important;
  border:1px solid rgba(255,255,255,.22)!important;
  box-shadow:0 1px 0 rgba(255,255,255,.25) inset,0 6px 16px -10px rgba(0,0,0,.6);
  -webkit-backdrop-filter:blur(10px) saturate(140%);backdrop-filter:blur(10px) saturate(140%)}
.meta span:not(:empty){padding:3px 10px;border-radius:99px}
.meta b{color:#fff6e6;font-weight:600}
.refresh{margin-left:2px;color:#f3dc9c!important;border-radius:99px!important}
.regime{display:inline-flex;align-items:center;margin-top:10px;font-size:12.5px;font-weight:700;color:#fff6e6;padding:6px 13px;border-radius:12px}
header .xapp{color:#f3dc9c!important;margin-left:6px}
.stale{margin-top:10px;font-size:12.5px;font-weight:700;line-height:1.55;color:#fff3ec;padding:9px 13px;border-radius:12px;
  background:linear-gradient(180deg,rgba(207,69,39,.78),rgba(168,50,26,.7));border:1px solid rgba(255,190,165,.55);
  box-shadow:0 1px 0 rgba(255,255,255,.25) inset}
.stale[hidden]{display:none}

/* --- ジャンプメニュー：すりガラス --- */
.jump{position:sticky;top:var(--sat);z-index:20;display:flex;gap:5px;align-items:center;overflow-x:auto;
  margin:-74px -14px 4px;padding:9px 14px;
  border-bottom:1px solid transparent;transition:background .25s ease,border-color .25s ease,box-shadow .25s ease;scrollbar-width:none}
.jump.stuck{background:rgba(244,239,228,.72);-webkit-backdrop-filter:blur(18px) saturate(170%);backdrop-filter:blur(18px) saturate(170%);
  border-bottom-color:rgba(27,42,74,.12);box-shadow:0 8px 18px -14px rgba(13,23,48,.5)}
.jump::-webkit-scrollbar{display:none}
.jump a{flex:none;font-size:12px;font-weight:700;color:var(--ai-d);text-decoration:none;
  padding:6px 12px;border-radius:99px;border:1px solid rgba(255,255,255,.7);
  background:linear-gradient(180deg,rgba(255,255,255,.85),rgba(255,253,246,.62));
  box-shadow:0 1px 0 #fff inset,0 4px 10px -6px rgba(13,23,48,.45)}
.jump a:active{color:#fff6e6;background:var(--ai);border-color:var(--ai)}
#foldall{flex:none;margin-left:auto;font-family:inherit;font-size:11px;font-weight:700;color:#fff6e6;
  padding:6px 10px;border-radius:99px;border:1px solid rgba(207,69,39,.7);background:rgba(207,69,39,.55);cursor:pointer;
  box-shadow:0 1px 0 rgba(255,255,255,.3) inset}

/* --- 折り畳みセクション：ガラスの札＋金の細縁 --- */
details.sec{position:relative;margin-top:14px;border-radius:20px;
  background:linear-gradient(180deg,rgba(255,255,255,.72),var(--glass) 40%,rgba(250,246,236,.55));
  -webkit-backdrop-filter:blur(20px) saturate(160%);backdrop-filter:blur(20px) saturate(160%);
  border:1px solid rgba(255,255,255,.75);
  box-shadow:0 0 0 1px rgba(27,42,74,.08),0 0 0 4px rgba(255,255,255,.18),inset 0 0 0 1px rgba(217,181,106,.28),var(--sh)}
#hold-sec ~ details.sec{-webkit-backdrop-filter:none;backdrop-filter:none;background:linear-gradient(180deg,rgba(255,254,250,.86),rgba(251,247,238,.82))}
details.sec::before,details.sec::after{content:"";position:absolute;width:10px;height:10px;pointer-events:none;border-color:var(--gold-l)}
details.sec::before{top:5px;left:5px;border-top:1.5px solid var(--gold-l);border-left:1.5px solid var(--gold-l);border-radius:5px 0 0 0}
details.sec::after{bottom:5px;right:5px;border-bottom:1.5px solid var(--gold-l);border-right:1.5px solid var(--gold-l);border-radius:0 0 5px 0}
section{margin-top:14px}
.sh{list-style:none;cursor:pointer;display:flex;align-items:center;gap:9px;padding:15px 16px 14px 20px;
  position:relative;user-select:none;-webkit-user-select:none}
.sh::-webkit-details-marker{display:none}
.sh::before{content:"";width:9px;height:9px;flex:none;transform:rotate(45deg);background:var(--shu);
  box-shadow:0 0 0 2px rgba(255,255,255,.9),0 0 0 3px rgba(207,69,39,.35)}
details.watch>.sh::before{background:var(--ai-l);box-shadow:0 0 0 2px rgba(255,255,255,.9),0 0 0 3px rgba(58,84,136,.35)}
details.find>.sh::before{background:var(--gold);box-shadow:0 0 0 2px rgba(255,255,255,.9),0 0 0 3px rgba(168,128,47,.35)}
details.sell>.sh::before{background:var(--sell)}
.st{font-family:var(--mincho);font-size:18px;font-weight:800;letter-spacing:.07em;color:var(--ai-d);white-space:nowrap}
@media (max-width:380px){.sh em{display:none}.st{font-size:17px}}
.sh em{font-style:normal;font-family:var(--mono);font-size:9px;letter-spacing:.24em;color:var(--mut2);
  text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.cnt{font-family:var(--mono);font-size:11px;font-weight:600;color:var(--shu-d);min-width:22px;text-align:center;
  padding:0 6px;border-radius:5px;border:1.5px solid rgba(207,69,39,.5);background:rgba(255,255,255,.6);line-height:18px}
.cnt:empty{display:none}
.cnt{white-space:nowrap;max-width:42vw;overflow:hidden;text-overflow:ellipsis;flex:none}
.chev{margin-left:auto;flex:none;width:28px;height:28px;border-radius:99px;display:grid;place-items:center;
  border:1px solid rgba(255,255,255,.8);background:rgba(255,255,255,.6);box-shadow:0 2px 6px -3px rgba(13,23,48,.35);transition:transform .3s ease}
.chev::after{content:"";width:7px;height:7px;border-right:2px solid var(--ai);border-bottom:2px solid var(--ai);transform:translateY(-2px) rotate(45deg)}
details[open]>.sh .chev{transform:rotate(180deg);background:var(--ai);border-color:var(--ai)}
details[open]>.sh .chev::after{border-color:#f3dc9c}
.sh .ghgear+.chev{margin-left:8px}
.sbody{padding:0 12px 16px}
details[open]>.sh{margin-bottom:12px}
details[open]>.sh::after{content:"";position:absolute;left:14px;right:14px;bottom:0;height:5px;
  background:linear-gradient(90deg,transparent,var(--gold-l) 15%,var(--gold-l) 85%,transparent) top/100% 1px no-repeat,
             linear-gradient(90deg,transparent,rgba(27,42,74,.2) 15%,rgba(27,42,74,.2) 85%,transparent) bottom/100% 1px no-repeat}
h2{font-family:var(--mincho);font-size:18px;font-weight:800;display:flex;align-items:baseline;gap:10px;margin-bottom:12px;color:var(--ai-d)}
h2 em{font-style:normal;font-family:var(--mono);font-size:10px;letter-spacing:.2em;color:var(--mut);text-transform:uppercase}

/* --- カード：半透明の和紙の札 --- */
.cards{display:flex;flex-direction:column;gap:10px}
.card{position:relative;background:linear-gradient(180deg,rgba(255,255,253,.86),rgba(250,246,236,.72));
  border:1px solid rgba(255,255,255,.85);outline:1px solid rgba(27,42,74,.07);outline-offset:-1px;border-radius:var(--r);padding:14px 14px 13px;
  opacity:0;transform:translateY(6px);animation:rise .45s cubic-bezier(.2,.7,.2,1) forwards;box-shadow:var(--sh)}
.card::before{content:"";position:absolute;left:0;top:14px;bottom:14px;width:3px;border-radius:0 3px 3px 0;background:var(--ai-l);opacity:.55}
@keyframes rise{to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){.card{animation:none;opacity:1;transform:none}.chev{transition:none}
  .gear{animation:none}.hart .rise{animation:none;stroke-dashoffset:0}}
.row1{display:flex;align-items:center;gap:10px}
.rank{font-family:var(--mincho);font-weight:800;font-size:14px;color:#fff6ea;min-width:26px;height:26px;
  display:grid;place-items:center;border-radius:5px;flex:none;padding:0 5px;background:var(--shu-g);
  box-shadow:0 0 0 1px #8f2a13,0 2px 6px -2px rgba(207,69,39,.6);transform:rotate(-2deg)}
.title{flex:1;min-width:0;display:flex;align-items:center;gap:0 8px;flex-wrap:wrap;line-height:1.4}
.code{font-family:var(--mono);font-size:15px;font-weight:600;letter-spacing:.02em;color:var(--ai-d)}
.name{font-size:13.5px;font-weight:700;color:var(--ink);min-width:0;overflow:hidden;text-overflow:ellipsis}
.seg{flex:none;font-family:var(--mono);font-size:9.5px;font-weight:600;padding:0 5px;border-radius:4px;
  border:1px solid var(--line2);color:var(--mut)}
.seg.p{color:var(--ai-l);border-color:rgba(58,84,136,.45)}
.seg.g{color:var(--gold);border-color:rgba(168,128,47,.5)}
.hstat{flex:none;font-size:11.5px;font-weight:800;padding:2px 10px;border-radius:6px;border:1px solid var(--line2);color:var(--mut);background:var(--paper)}
.hstat.buy{color:var(--buy);border-color:rgba(29,122,80,.4);background:var(--buy-t)}
.hstat.sell{color:var(--sell);border-color:rgba(182,42,61,.4);background:var(--sell-t)}
.funds{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.fchip{font-size:11px;font-weight:700;color:var(--gold-d);background:rgba(217,181,106,.12);
  border:1px solid rgba(168,128,47,.35);border-radius:6px;padding:1px 8px}
.fchip.cmb{color:#fffaf0;background:var(--gold-g);border-color:transparent}
.hsell{margin-top:9px;font-size:12.5px;font-weight:700;color:var(--sell);background:var(--sell-t);
  border:1px solid rgba(182,42,61,.3);border-radius:10px;padding:7px 11px}
.bt{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.btchip{font-size:11px;font-weight:700;color:var(--mut);background:var(--ai-t);border:1px solid var(--line);border-radius:6px;padding:1px 8px}
.btchip.win{color:var(--buy);border-color:rgba(29,122,80,.3);background:var(--buy-t)}
.btchip[hidden]{display:none}
.btchip.lose{color:var(--sell);border-color:rgba(182,42,61,.3);background:var(--sell-t)}
.val{margin-top:9px}
.tchip{display:inline-block;font-size:12px;font-weight:800;border-radius:7px;padding:2px 11px;border:1px solid var(--line2);color:var(--mut)}
.tchip.und{color:var(--buy);background:var(--buy-t);border-color:rgba(29,122,80,.35)}
.tchip.over{color:var(--sell);background:var(--sell-t);border-color:rgba(182,42,61,.35)}
.cons{margin-top:9px}
.cchips{display:flex;flex-wrap:wrap;gap:6px}
.cchip{font-size:11px;font-weight:700;border-radius:6px;padding:1px 8px;border:1px solid var(--line);color:var(--mut)}
.cchip i{font-style:normal;font-weight:800;margin-left:5px}
.cchip.und{color:var(--buy);border-color:rgba(29,122,80,.35);background:var(--buy-t)}
.cchip.over{color:var(--sell);border-color:rgba(182,42,61,.35);background:var(--sell-t)}
.cchip.fair{color:var(--mut)}
.cverdict{margin-top:6px;font-size:12px;font-weight:800;color:var(--mut)}
.cverdict.buy{color:var(--buy)}
.ez{margin-top:9px;font-size:12.5px;font-weight:800;color:var(--ai-d);
  background:linear-gradient(90deg,rgba(58,84,136,.12),rgba(58,84,136,.03));
  border:1px solid rgba(58,84,136,.28);border-left:3px solid var(--ai-l);border-radius:8px;padding:7px 11px}
.ezn{margin-left:8px;font-size:11px;font-weight:700;color:var(--mut)}
.psz{margin-top:7px;font-size:12px;font-weight:700;color:var(--ink);
  background:linear-gradient(90deg,rgba(217,181,106,.2),rgba(217,181,106,.05));
  border:1px solid rgba(168,128,47,.3);border-left:3px solid var(--gold);border-radius:8px;padding:7px 11px}
.psz.over{color:var(--sell);background:linear-gradient(90deg,rgba(182,42,61,.1),rgba(182,42,61,.02));
  border-color:rgba(182,42,61,.3);border-left-color:var(--sell)}
.badge{flex:none;width:28px;height:28px;display:grid;place-items:center;border-radius:7px;font-family:var(--mincho);font-size:14px;font-weight:800}
.badge.buy{color:var(--buy);background:var(--buy-t);border:1px solid rgba(29,122,80,.35)}
.badge.sell{color:var(--sell);background:var(--sell-t);border:1px solid rgba(182,42,61,.35)}
.badge.hold{color:var(--mut);background:var(--ai-t);border:1px solid var(--line2)}
.row2{display:flex;align-items:center;gap:12px;margin-top:10px}
.price{font-family:var(--mono);font-size:20px;font-weight:600;letter-spacing:-.01em;color:var(--ai-d);font-variant-numeric:tabular-nums}
.score{font-family:var(--mono);font-size:13px;font-weight:600;min-width:42px;text-align:right;font-variant-numeric:tabular-nums}
.score.pos{color:var(--buy)} .score.neg{color:var(--sell)}
.bar{flex:1;height:6px;background:var(--ai-t);border-radius:99px;position:relative;overflow:hidden;box-shadow:0 1px 1px rgba(13,23,48,.08) inset}
.bar::before{content:"";position:absolute;left:50%;top:0;bottom:0;width:1px;background:var(--line2)}
.bar-pos{position:absolute;left:50%;top:0;bottom:0;background:linear-gradient(90deg,var(--gold-l),var(--shu));border-radius:99px}
.bar-neg{position:absolute;top:0;bottom:0;background:linear-gradient(90deg,var(--ai-l),rgba(58,84,136,.35));border-radius:99px}
.levels{display:grid;grid-template-columns:repeat(auto-fit,minmax(88px,1fr));gap:6px;margin-top:10px}
.lv{font-family:var(--mono);font-size:11.5px;padding:6px 9px;border-radius:8px;border:1px solid var(--line);
  background:var(--paper);font-variant-numeric:tabular-nums;text-align:center;color:var(--ink)}
.lv.tgt{color:var(--buy);border-color:rgba(29,122,80,.3);background:var(--buy-t)}
.lv.stp{color:var(--sell);border-color:rgba(182,42,61,.3);background:var(--sell-t)}
.lv.rr{color:var(--mut)}
.lv.rr:empty{display:none}
.reasons{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}
.chip{font-size:11px;color:var(--mut);background:var(--paper);border:1px solid var(--line);padding:2px 9px;border-radius:99px}
.rankline{font-family:var(--mono);font-size:11px;color:var(--gold-d);margin-top:10px}
.empty{color:var(--mut);font-size:12.5px;padding:8px 2px}
#q,#myq{width:100%;font-family:var(--mono);font-size:16px;color:var(--ink);
  background:#fffefa;border:1px solid var(--line2);border-radius:10px;padding:13px 15px;outline:none;-webkit-appearance:none;
  box-shadow:0 1px 2px rgba(13,23,48,.08) inset}
#q:focus,#myq:focus{border-color:var(--ai-l);box-shadow:0 0 0 3px rgba(58,84,136,.15)}
#q::placeholder,#myq::placeholder{color:var(--mut2)}
#results,#mylist{margin-top:12px}
.myadd{display:flex;gap:8px}
.myadd #myq{flex:1}
#myadd{flex:none;padding:0 18px;border-radius:10px;border:1px solid var(--ai);background:var(--ai);color:#f3efe6;font-weight:700;font-size:15px;cursor:pointer}
.mytools{display:flex;align-items:center;gap:10px;margin-top:12px;flex-wrap:wrap}
#mycopy{padding:8px 14px;border-radius:10px;border:1px solid var(--line2);background:var(--paper);color:var(--ink);font-size:13px;cursor:pointer}
.mut{font-size:12px;color:var(--mut)}
.chart{margin:12px 0 2px}
.cv{position:relative;height:112px;border-radius:10px;overflow:hidden;border:1px solid var(--line);
  background:linear-gradient(180deg,rgba(255,255,255,.85),rgba(244,239,228,.6)),repeating-linear-gradient(0deg,transparent 0 27px,rgba(27,42,74,.05) 27px 28px)}
.cv svg{position:absolute;inset:0;width:calc(100% - 38px);height:100%}
.cv path{vector-effect:non-scaling-stroke}
.cw{fill:none;stroke-width:1.1}.ce{fill:none;stroke-width:1.5;stroke-opacity:.8;stroke-linejoin:round}
.cl{fill:none;stroke-width:1.2;stroke-dasharray:5 4}
.cl.tgt{stroke:var(--buy)}.cl.stp{stroke:var(--sell)}.cl.buy{stroke:var(--gold);stroke-dasharray:none;stroke-width:1}.cl.lim{stroke:var(--ai-l);stroke-dasharray:none;stroke-width:1}
.ct{position:absolute;right:3px;transform:translateY(-50%);font-size:9.5px;font-weight:700;line-height:14px;padding:0 4px;border-radius:4px;color:#fff;background:var(--gold-d)}
.ct.tgt{background:var(--buy)}.ct.stp{background:var(--sell)}.ct.lim{background:var(--ai-l)}
.now{position:absolute;right:34px;width:8px;height:8px;margin:-4px 0 0;border-radius:50%;background:var(--shu);box-shadow:0 0 0 2px #fff,0 0 0 4px rgba(207,69,39,.25);transition:top .5s ease}
.chart figcaption{display:flex;justify-content:space-between;padding:3px 42px 0 2px;font-family:var(--mono);font-size:10px;color:var(--mut2)}
.ck::before{content:"";display:inline-block;width:14px;height:2px;margin-right:5px;vertical-align:3px;background:#3a5488;border-radius:2px}
details.more{margin-top:10px;border-top:1px dashed var(--line2)}
details.more>summary{list-style:none;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:6px;
  padding:8px 0 0;font-size:11.5px;font-weight:700;color:var(--ai-l);letter-spacing:.1em}
details.more>summary::-webkit-details-marker{display:none}
.mchev{width:6px;height:6px;border-right:1.6px solid var(--ai-l);border-bottom:1.6px solid var(--ai-l);
  transform:translateY(-2px) rotate(45deg);transition:transform .2s ease}
details.more[open] .mchev{transform:translateY(1px) rotate(225deg)}
details.more[open]>summary span:first-child::after{content:"を閉じる"}
.mbody{padding-top:2px}
.perf{padding:14px}
.ptiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:8px}
.pt{position:relative;border:1px solid var(--line);border-radius:10px;padding:9px 8px;text-align:center;background:var(--paper)}
.pt::before{content:"";position:absolute;left:10px;right:10px;top:-1px;height:2px;background:var(--gold-g);border-radius:2px}
.pt span{display:block;font-size:10.5px;color:var(--mut);font-weight:700}
.pt b{display:block;font-family:var(--mono);font-size:19px;font-weight:600;margin-top:2px;color:var(--ai-d);font-variant-numeric:tabular-nums}
.pt i{display:block;font-style:normal;font-family:var(--mono);font-size:9.5px;color:var(--mut2);margin-top:2px}
.pt b.pos,.pv.pos,.ps.pos{color:var(--buy)} .pt b.neg,.pv.neg,.ps.neg{color:var(--sell)}
.pmix{margin-top:10px;font-size:11.5px;color:var(--mut)}
.plist{margin-top:10px;border-top:1px solid var(--line)}
.pr{display:grid;grid-template-columns:44px 46px 1fr auto 56px;gap:6px;align-items:center;
  padding:7px 2px;border-bottom:1px solid var(--line);font-size:12px}
.pd,.pc,.pv{font-family:var(--mono);font-variant-numeric:tabular-nums}
.pd{color:var(--mut)} .pn{color:var(--ink);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ps{font-size:11px;font-weight:700} .ps.mut{color:var(--mut2)} .pv{text-align:right}
.pnote{margin-top:10px;font-size:10.5px;color:var(--mut2);line-height:1.7}
footer{position:relative;margin-top:28px;padding:22px 6px 8px;font-size:10.5px;color:var(--mut);line-height:1.8}
footer::before{content:"";position:absolute;left:-14px;right:-14px;top:0;height:14px;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='80' height='40'%3E %3Cg fill='none' stroke='%231b2a4a' stroke-opacity='0.16' stroke-width='1.1'%3E%3Ccircle cx='40' cy='0' r='20' fill='%23efe9dc'/%3E%3Ccircle cx='40' cy='0' r='19'/%3E%3Ccircle cx='40' cy='0' r='14.5'/%3E%3Ccircle cx='40' cy='0' r='10'/%3E%3Ccircle cx='40' cy='0' r='5.5'/%3E%3Ccircle cx='0' cy='20' r='20' fill='%23efe9dc'/%3E%3Ccircle cx='0' cy='20' r='19'/%3E%3Ccircle cx='0' cy='20' r='14.5'/%3E%3Ccircle cx='0' cy='20' r='10'/%3E%3Ccircle cx='0' cy='20' r='5.5'/%3E%3Ccircle cx='80' cy='20' r='20' fill='%23efe9dc'/%3E%3Ccircle cx='80' cy='20' r='19'/%3E%3Ccircle cx='80' cy='20' r='14.5'/%3E%3Ccircle cx='80' cy='20' r='10'/%3E%3Ccircle cx='80' cy='20' r='5.5'/%3E%3Ccircle cx='40' cy='40' r='20' fill='%23efe9dc'/%3E%3Ccircle cx='40' cy='40' r='19'/%3E%3Ccircle cx='40' cy='40' r='14.5'/%3E%3Ccircle cx='40' cy='40' r='10'/%3E%3Ccircle cx='40' cy='40' r='5.5'/%3E%3C/g%3E%3C/svg%3E");background-size:40px 20px;opacity:.9}
footer b{color:var(--shu-d)}

/* --- 長期保有トグル & 長期見通し & GitHub連携パネル --- */
.ltbar{display:flex;align-items:center;gap:10px;margin-top:11px;flex-wrap:wrap}
.ltbtn{font-family:inherit;font-size:12px;font-weight:700;color:var(--mut);cursor:pointer;
  background:var(--bg);border:1px solid var(--line);border-radius:99px;padding:5px 13px}
.ltbtn.on{color:#fffaf0;background:var(--gold-g);border-color:var(--gold)}
.ltbtn:disabled{opacity:.55}
.ltmsg{font-size:11px;color:var(--mut)}
.ltmsg.err{color:var(--sell)}
.ltbox{margin-top:9px;border:1px solid rgba(168,128,47,.30);background:rgba(168,128,47,.06);
  border-radius:10px;padding:9px 11px}
.lthd{display:flex;align-items:baseline;gap:9px;flex-wrap:wrap;font-size:12px;font-weight:800;color:var(--gold)}
.lthd .ltg{font-family:var(--mono);font-size:11px;font-weight:600;color:var(--mut)}
.ltrow{display:flex;flex-wrap:wrap;gap:8px;margin-top:7px}
.ltc{font-family:var(--mono);font-size:11px;color:var(--mut);
  border:1px solid var(--line);border-radius:7px;padding:3px 9px}
.ltc b{color:var(--ink);font-size:12.5px}
.ltnote{margin-top:7px;font-size:11.5px;color:var(--ink)}
.ltnote2{margin-top:5px;font-size:10.5px;color:var(--mut);line-height:1.6}
.ghgear{margin-left:auto;flex:none;width:28px;height:28px;background:rgba(27,42,74,.03);
  border:1px solid var(--line2);color:var(--mut);border-radius:9px;font-size:13px;cursor:pointer}
.ghpanel{margin-bottom:12px;border:1px solid var(--line);background:var(--bg2);
  border-radius:12px;padding:13px 14px}
.ghlead{font-size:12.5px;color:var(--ink)}
.ghsteps{margin:8px 0 10px 18px;font-size:11.5px;color:var(--mut);line-height:1.8}
.ghpanel input{width:100%;margin-top:6px;font-family:var(--mono);font-size:16px;
  color:var(--ink);background:var(--bg);border:1px solid var(--line);border-radius:10px;
  padding:10px 12px;outline:none}
.ghpanel input:focus{border-color:var(--gold-d)}
.ghrow{display:flex;gap:8px}
.ghrow input{flex:1;min-width:0;font-size:14px}
.ghbtns{display:flex;align-items:center;gap:9px;margin-top:10px;flex-wrap:wrap}
.ghbtns button{font-family:inherit;font-size:13px;font-weight:700;cursor:pointer;
  border-radius:10px;padding:8px 16px;border:1px solid var(--gold-d);
  background:rgba(168,128,47,.12);color:var(--gold)}
.ghbtns #ghdel{border-color:var(--line);background:var(--bg);color:var(--mut)}
.ghstat{font-size:11.5px;color:var(--mut)}
.ghstat.err{color:var(--sell)} .ghstat.ok{color:var(--buy)}
.ghnote{margin-top:9px;font-size:10.5px;color:var(--mut);line-height:1.7}

/* --- app.js 追加分（クラス追加のみ・既存は不変） --- */
.star{margin-left:8px;background:none;border:none;font-size:18px;line-height:1;
  cursor:pointer;color:var(--mut);padding:0 2px}
.star.on{color:var(--shu)}
.rm{margin-left:6px;background:none;border:1px solid var(--line);color:var(--mut);
  border-radius:7px;font-size:13px;line-height:1;padding:2px 7px;cursor:pointer}
.ez.hit{background:rgba(29,122,80,.16);border-color:rgba(29,122,80,.55);color:var(--fg)}
.ez.hit b{color:var(--buy)}
#hitcount{color:var(--mut);font-size:12px;margin:2px 2px 8px}
.refresh{margin-left:6px;background:none;border:1px solid var(--line);color:var(--fg);
  border-radius:8px;padding:2px 9px;cursor:pointer;font-size:12px;font-weight:700}
.refresh:disabled{opacity:.5}
.tb-card{border-color:rgba(168,128,47,.28)}
.tb-score{margin-left:auto;font-family:var(--mono);font-size:20px;font-weight:600;color:var(--gold)}
.tb-score i{font-size:11px;color:var(--mut);font-style:normal;margin-left:1px}
.tb-meta{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px;font-family:var(--mono);font-size:11px;color:var(--mut)}
.tb-meta .tb-mcap{color:var(--ink)}
.tb-bar{position:relative;height:7px;border-radius:99px;background:rgba(27,42,74,.06);margin-top:9px;overflow:hidden}
.tb-bar span{position:absolute;left:0;top:0;bottom:0;background:linear-gradient(90deg,var(--gold-d),var(--gold));border-radius:99px}
.tb-tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px}
.tb-tag{font-family:var(--mono);font-size:10.5px;padding:3px 8px;border-radius:99px;border:1px solid var(--line)}
.tb-tag.t100{color:var(--gold);border-color:rgba(168,128,47,.5);background:rgba(168,128,47,.08)}
.tb-tag.t10{color:var(--ink);border-color:rgba(168,128,47,.35)}
.tb-tag.tbuy{color:var(--buy);border-color:rgba(29,122,80,.4);background:rgba(29,122,80,.08)}
.tb-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.tb-chips .tb-chip{font-family:var(--mono);font-size:10px;color:var(--mut);padding:2px 7px;border:1px solid var(--line);border-radius:99px}
.tb-foot{margin-top:12px;font-size:10.5px;line-height:1.7;color:var(--mut)}
.tb-foot .tb-note2{color:var(--hold)}
"""

APP_JS = r"""
/* 株オラクル app.js — 遅延読込検索 / ウォッチリスト / ライブ価格 / 市場時間ポーリング
   すべて素のJS(ES2018)・iOS Safari動作。生成日時でキャッシュ更新。 */
(function () {
  'use strict';

  var TOTAL = parseInt((document.body && document.body.getAttribute('data-total')) || '0', 10) || 0;
  var WATCH_KEY = 'kabu_watch';
  var STOCKS = null;      // stocks.json（遅延読込）
  var loading = false;
  var loadTries = 0;

  var q = document.getElementById('q');
  var results = document.getElementById('results');
  var hint = document.getElementById('hint');
  var searchSec = document.getElementById('search-sec');

  /* ---- 正規化：NFKC → 小文字 → ひらがな→カタカナ ---- */
  function norm(s) {
    s = (s == null ? '' : String(s));
    try { s = s.normalize('NFKC'); } catch (e) {}
    s = s.toLowerCase();
    var out = '';
    for (var i = 0; i < s.length; i++) {
      var ch = s.charCodeAt(i);
      if (ch >= 0x3041 && ch <= 0x3096) out += String.fromCharCode(ch + 0x60); // かな→カナ
      else out += s.charAt(i);
    }
    return out;
  }

  /* ---- ウォッチリスト（localStorage） ---- */
  function getWatch() {
    try { return JSON.parse(localStorage.getItem(WATCH_KEY) || '[]') || []; }
    catch (e) { return []; }
  }
  function setWatch(arr) {
    try { localStorage.setItem(WATCH_KEY, JSON.stringify(arr)); } catch (e) { console.warn('watch save失敗', e); }
  }
  function inWatch(c) { return getWatch().indexOf(c) >= 0; }
  function toggleWatch(c) {
    var w = getWatch(); var i = w.indexOf(c);
    if (i >= 0) w.splice(i, 1); else w.push(c);
    setWatch(w);
  }

  /* ---- カード描画（検索結果・ウォッチ用） ---- */
  function badge(g) {
    var m = { BUY: ['買', 'buy'], SELL: ['売', 'sell'], HOLD: ['待', 'hold'] };
    var x = m[g] || m.HOLD;
    return '<span class="badge ' + x[1] + '">' + x[0] + '</span>';
  }
  function segTag(mk) {
    var x = { prime: ['P', 'p'], standard: ['S', 's'], growth: ['G', 'g'] }[mk];
    return x ? '<span class="seg ' + x[1] + '">' + x[0] + '</span>' : '';
  }
  function bar(sc) {
    var p = Math.max(-100, Math.min(100, sc)) / 100;
    if (p >= 0) return '<span class="bar"><span class="bar-pos" style="width:' + (p * 50) + '%"></span></span>';
    return '<span class="bar"><span class="bar-neg" style="width:' + (Math.abs(p) * 50) + '%;margin-left:' + (50 - Math.abs(p) * 50) + '%"></span></span>';
  }
  function starBtn(c) {
    var on = inWatch(c);
    return '<button class="star' + (on ? ' on' : '') + '" data-star="' + c + '" aria-label="ウォッチ">' + (on ? '★' : '☆') + '</button>';
  }
  function card(s, mode) {
    var scls = s.sc >= 0 ? 'pos' : 'neg';
    var levels = '';
    if (s.t && s.st) {
      levels = '<div class="levels"><span class="lv tgt">利確 ¥' + s.t.toLocaleString() +
        '</span><span class="lv stp">損切 ¥' + s.st.toLocaleString() + '</span>' +
        (s.rr ? '<span class="lv rr">RR ' + s.rr + '</span>' : '') + '</div>';
    }
    var reasons = '';
    if (s.r && s.r.length) {
      reasons = '<div class="reasons">' + s.r.map(function (r) { return '<span class="chip">' + r + '</span>'; }).join('') + '</div>';
    }
    var rm = (mode === 'watch') ? '<button class="rm" data-rm="' + s.c + '">×</button>' : '';
    return '<div class="card">' +
      '<div class="row1"><span class="rank">' + s.rk + '</span>' +
      '<div class="title"><span class="code">' + s.c + '</span><span class="name">' + s.n + '</span>' + segTag(s.m) + '</div>' +
      badge(s.g) + starBtn(s.c) + rm + '</div>' +
      '<div class="row2"><span class="price" data-px="' + s.c + '">¥' + s.p.toLocaleString() + '</span>' +
      '<span class="score ' + scls + '">' + (s.sc >= 0 ? '+' : '') + s.sc + '</span>' + bar(s.sc) + '</div>' +
      levels + reasons +
      '<div class="rankline">スコア順 総合 ' + s.rk + ' 位 / ' + TOTAL + ' 銘柄中</div>' +
      '</div>';
  }
  function byCode(code) {
    if (!STOCKS) return null;
    var v = String(code).toLowerCase();
    for (var i = 0; i < STOCKS.length; i++) { if (STOCKS[i].c.toLowerCase() === v) return STOCKS[i]; }
    return null;
  }

  /* ---- stocks.json 遅延読込（初回のみ・失敗時3秒×最大3回） ---- */
  function ensureStocks(cb) {
    if (STOCKS) { if (cb) cb(); return; }
    if (loading) return;
    loading = true;
    if (results && !(q && q.value.trim())) { /* 読込中表示は run() 側で */ }
    (function attempt() {
      fetch('stocks.json?t=' + Date.now())
        .then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
        .then(function (j) {
          STOCKS = j; loading = false; loadTries = 0;
          if (cb) cb();
          renderWatch();
          if (q && q.value.trim()) run();
        })
        .catch(function (e) {
          loadTries++;
          console.warn('[kabu] stocks.json 読込失敗 (' + loadTries + ')', e);
          if (loadTries < 3) { setTimeout(attempt, 3000); }
          else {
            loading = false;
            if (results && q && q.value.trim()) {
              results.innerHTML = '<p class="empty">銘柄データの読込に失敗しました。通信環境を確認して、もう一度お試しください。</p>';
            }
          }
        });
    })();
  }

  /* ---- 検索（150ms debounce・正規化・最大8件・件数表示） ---- */
  function ensureHitEl() {
    var el = document.getElementById('hitcount');
    if (!el && results && results.parentNode) {
      el = document.createElement('p');
      el.id = 'hitcount';
      results.parentNode.insertBefore(el, results);
    }
    return el;
  }
  function run() {
    if (!q || !results) return;
    var raw = q.value.trim();
    var hitEl = ensureHitEl();
    if (!raw) {
      results.innerHTML = '';
      if (hint) hint.style.display = '';
      if (hitEl) hitEl.textContent = '';
      return;
    }
    if (hint) hint.style.display = 'none';
    if (!STOCKS) {
      if (hitEl) hitEl.textContent = '';
      results.innerHTML = '<p class="empty">銘柄データを読込中…</p>';
      ensureStocks();
      return;
    }
    var v = norm(raw);
    var code = raw.toLowerCase();
    var m = STOCKS.filter(function (s) {
      return (s.k && s.k.indexOf(v) >= 0) || s.c.toLowerCase().indexOf(code) === 0;
    }).sort(function (a, b) { return b.sc - a.sc; });
    var shown = m.slice(0, 8);
    if (hitEl) hitEl.textContent = m.length ? (m.length + '件ヒット / 上位' + shown.length + '件表示') : '';
    results.innerHTML = shown.length
      ? shown.map(function (s) { return card(s, 'search'); }).join('')
      : '<p class="empty">該当する銘柄が見つかりません。コードや銘柄名を確認してください。</p>';
  }
  var deb = null;
  function runDebounced() { if (deb) clearTimeout(deb); deb = setTimeout(run, 150); }

  if (q) {
    q.addEventListener('focus', function () { ensureStocks(); });
    q.addEventListener('input', function () { ensureStocks(); runDebounced(); });
  }

  /* ---- ウォッチリストのセクション生成・描画 ---- */
  var watchSec = null, watchResults = null;
  function ensureWatchSec() {
    if (watchSec) return;
    watchSec = document.createElement('details');
    watchSec.id = 'watch-sec';
    watchSec.className = 'sec find';
    watchSec.open = true;
    watchSec.style.display = 'none';
    watchSec.innerHTML =
      '<summary class="sh"><span class="st">ウォッチリスト</span><span class="cnt" id="watch-cnt"></span>' +
      '<em>WATCHLIST</em><span class="chev" aria-hidden="true"></span></summary>' +
      '<div class="sbody"><div id="watch-results" class="cards"></div></div>';
    if (searchSec && searchSec.parentNode) {
      searchSec.parentNode.insertBefore(watchSec, searchSec.nextSibling);
    }
    watchResults = watchSec.querySelector('#watch-results');
  }
  function renderWatch() {
    ensureWatchSec();
    var w = getWatch();
    if (!w.length) { watchSec.style.display = 'none'; if (watchResults) watchResults.innerHTML = ''; return; }
    if (!STOCKS) { ensureStocks(); return; }   // 読込後に再度呼ばれる
    var cards = [];
    for (var i = 0; i < w.length; i++) {
      var s = byCode(w[i]);
      if (s) cards.push(card(s, 'watch'));
    }
    watchSec.style.display = cards.length ? '' : 'none';
    var wc = document.getElementById('watch-cnt');
    if (wc) wc.textContent = cards.length;
    if (watchResults) watchResults.innerHTML = cards.join('');
  }

  /* サーバー生成カード（買い候補・保有）にも☆を後付け */
  function injectStars() {
    var cards = document.querySelectorAll('.card');
    for (var i = 0; i < cards.length; i++) {
      var cd = cards[i];
      if (cd.querySelector('[data-star]')) continue;      // 既に有り
      var px = cd.querySelector('[data-px]'); if (!px) continue;
      var c = px.getAttribute('data-px');
      var r1 = cd.querySelector('.row1'); if (!r1) continue;
      var b = document.createElement('button');
      b.className = 'star' + (inWatch(c) ? ' on' : '');
      b.setAttribute('data-star', c);
      b.textContent = inWatch(c) ? '★' : '☆';
      r1.appendChild(b);
    }
  }
  function syncStars() {
    var btns = document.querySelectorAll('[data-star]');
    for (var i = 0; i < btns.length; i++) {
      var c = btns[i].getAttribute('data-star');
      var on = inWatch(c);
      btns[i].className = 'star' + (on ? ' on' : '');
      btns[i].textContent = on ? '★' : '☆';
    }
  }

  /* クリック委譲：☆トグル / ×解除 */
  document.addEventListener('click', function (ev) {
    var t = ev.target;
    if (!t || !t.getAttribute) return;
    var sc = t.getAttribute('data-star');
    if (sc) { toggleWatch(sc); syncStars(); renderWatch(); return; }
    var rm = t.getAttribute('data-rm');
    if (rm) { toggleWatch(rm); syncStars(); renderWatch(); return; }
    var lt = t.getAttribute('data-lt');
    if (lt) { onLongClick(t, lt); return; }
  });

  /* ---- ライブ価格（data-px の更新＋狙い目行の再計算） ---- */
  function applyPrices(map) {
    document.querySelectorAll('[data-px]').forEach(function (el) {
      var c = el.getAttribute('data-px');
      if (map[c] != null) el.textContent = '¥' + Number(map[c]).toLocaleString();
    });
    // チャートの現値の点を、最新株価の高さへ動かす（範囲の外なら端で止める）
    document.querySelectorAll('[data-now]').forEach(function (el) {
      var v = map[el.getAttribute('data-now')];
      if (v == null) return;
      var lo = parseFloat(el.getAttribute('data-lo')), hi = parseFloat(el.getAttribute('data-hi'));
      if (hi > lo) el.style.top = Math.max(4, Math.min(96, 4 + (hi - v) / (hi - lo) * 92)).toFixed(1) + '%';
    });
    // 🎯狙い目行：現値と乖離%を新価格で再計算
    document.querySelectorAll('.ez[data-ez-c]').forEach(function (el) {
      var c = el.getAttribute('data-ez-c');
      var limit = parseFloat(el.getAttribute('data-ez-limit'));
      if (map[c] == null || !limit) return;
      var pr = Math.round(Number(map[c]));
      var prob = el.getAttribute('data-ez-prob');
      var pn = prob ? ' ・ 約定目安 ' + prob + '%' : '';
      if (pr <= limit) {
        el.className = 'ez hit';
        el.innerHTML = '🎯 指値 ¥' + limit.toLocaleString() +
          ' <b>✅ 指値到達</b>（現値 ¥' + pr.toLocaleString() + '）';
      } else {
        var pct = ((pr - limit) / pr * 100).toFixed(1);
        el.className = 'ez';
        el.innerHTML = '🎯 指値 ¥' + limit.toLocaleString() +
          '<span class="ezn">現値 ¥' + pr.toLocaleString() + '比 -' + pct + '%' + pn + '</span>';
      }
    });
    // 保有銘柄カード：最新株価で損益%と状態（利確圏/損切圏/保有中）を計算し直す
    document.querySelectorAll('[data-hold]').forEach(function (cd) {
      var c = cd.getAttribute('data-hold');
      if (map[c] == null) return;
      var cur = Number(map[c]);
      var buy = parseFloat(cd.getAttribute('data-hold-buy'));
      var tgt = parseFloat(cd.getAttribute('data-hold-tgt'));
      var stp = parseFloat(cd.getAttribute('data-hold-stp'));
      var pl = cd.querySelector('[data-hold-pl]');
      if (pl && buy > 0) {
        var v = (cur - buy) / buy * 100;
        pl.textContent = (v >= 0 ? '+' : '') + v.toFixed(1) + '%';
        pl.className = 'score ' + (v >= 0 ? 'pos' : 'neg');
        // 「見直し」の目印：含み益が基準（既定 +2%）以上に戻ったら隠し、下回ったら出す
        var ts = cd.querySelector('[data-ts-min]');
        if (ts) ts.hidden = v >= parseFloat(ts.getAttribute('data-ts-min'));
      }
      var st = cd.querySelector('[data-hold-st]');
      if (st) {
        var lab = '保有中', cls = 'hold';
        if (tgt && cur >= tgt) { lab = '利確圏'; cls = 'buy'; }
        else if (stp && cur <= stp) { lab = '損切圏'; cls = 'sell'; }
        st.textContent = lab;
        st.className = 'hstat ' + cls;
      }
      // 長期見通しも最新株価を起点に引き直す
      var box = cd.querySelector('[data-ltbox]');
      var g = box ? parseFloat(box.getAttribute('data-lt-g')) : NaN;
      if (box && !isNaN(g)) {
        var rate = 1 + g / 100;
        box.querySelectorAll('[data-lt-n]').forEach(function (chip) {
          var n = parseFloat(chip.getAttribute('data-lt-n'));
          var b = chip.querySelector('b');
          if (b && !isNaN(n)) b.textContent = '¥' + Math.round(cur * Math.pow(rate, n)).toLocaleString();
        });
        var ys = box.querySelector('[data-lt-years]');
        var goal = parseFloat(box.getAttribute('data-lt-target'));
        if (ys && goal > 0) {
          if (goal <= cur) ys.textContent = ' ・ すでに到達';
          else if (rate > 1) ys.textContent = ' ・ 到達目安 約' +
            (Math.log(goal / cur) / Math.log(rate)).toFixed(1) + '年';
          else ys.textContent = '';
        }
      }
    });
    // メモリ上の STOCKS 価格も更新（検索結果に反映）
    if (STOCKS) {
      for (var i = 0; i < STOCKS.length; i++) {
        if (map[STOCKS[i].c] != null) STOCKS[i].p = Math.round(Number(map[STOCKS[i].c]));
      }
    }
  }
  /* 保有カードの利確/損切を最新のラインに合わせる（建値ストップなどで変わった時） */
  function applyLevels(lv) {
    if (!lv) return;
    document.querySelectorAll('[data-hold]').forEach(function (cd) {
      var v = lv[cd.getAttribute('data-hold')];
      if (!v) return;
      var buy = parseFloat(cd.getAttribute('data-hold-buy'));
      [['tgt', '利確', v[0]], ['stp', '損切', v[1]]].forEach(function (x) {
        var el = cd.querySelector('.lv.' + x[0]);
        if (x[2] == null || !el) return;
        cd.setAttribute('data-hold-' + x[0], x[2]);
        var p = buy > 0 ? (x[2] / buy - 1) * 100 : null;
        el.textContent = x[1] + ' ¥' + Math.round(x[2]).toLocaleString() +
          (p == null ? '' : '（' + (p >= 0 ? '+' : '') + p.toFixed(1) + '%）');
      });
      var bt = cd.querySelector('.bt');
      if (v[2] && bt && !cd.querySelector('[data-be]')) {
        var chip = document.createElement('span');
        chip.className = 'btchip win';
        chip.setAttribute('data-be', '');
        chip.textContent = '🔒 建値ストップ（損切＝買値）';
        bt.appendChild(chip);
      }
    });
  }
  /* 自動更新が止まっていないか。止まっていれば知らせる文を返す（nowMs は現在時刻のミリ秒） */
  function staleNote(d, nowMs) {
    if (!d || !d.at || !d.open) return '';
    var MIN = 60000, at = Date.parse(d.at), open = Date.parse(d.open);
    if (isNaN(at) || isNaN(open)) return '';
    var jst = new Date(nowMs + 9 * 60 * MIN), m = jst.getUTCHours() * 60 + jst.getUTCMinutes();
    var sameDay = jst.toISOString().slice(0, 10) === d.at.slice(0, 10);
    var when = d.at.slice(5, 10).replace('-', '/') + ' ' + d.asof;
    // 場中（昼休みの間隔 約50分より長く）止まっている／次の開始予定を45分過ぎても動いていない
    var stop = sameDay ? (open <= at && m >= 590 && m <= 965 && nowMs - at > 75 * MIN)
                       : nowMs > open + 45 * MIN;
    return stop ? '⚠ 自動更新が止まっています（最後の株価 ' + when + '）。保有アラートも届きません。証券会社のアプリで確認を。' : '';
  }
  function refreshPrices() {
    return fetch('prices.json?t=' + Date.now())
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || !d.px) return;
        applyLevels(d.lv);
        applyPrices(d.px);
        applyLong(d.long);
        var lab = document.getElementById('pxasof');
        var jstDay = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
        var day = d.at && d.at.slice(0, 10) !== jstDay ? d.at.slice(5, 10).replace('-', '/') + ' ' : '';
        if (lab && d.asof) lab.textContent = '株価 ' + day + d.asof + ' 時点（約20分遅延）';
        var warn = document.getElementById('stale'), note = staleNote(d, Date.now());
        if (warn) { warn.textContent = note; warn.hidden = !note; }
        if (q && q.value.trim()) run();
        renderWatch();
      })
      .catch(function (e) { console.warn('[kabu] prices取得失敗', e); });
  }

  /* ---- 市場時間ポーリング：JST平日 8:55〜16:10 のみ5分毎 ---- */
  function nowJST() {
    // 日本は常に UTC+9（夏時間なし）。時差の変換機能は起動が重いので足し算で求める
    var n = new Date();
    return new Date(n.getTime() + (540 + n.getTimezoneOffset()) * 60000);
  }
  function isOpen(d) {
    var wd = d.getDay();
    var mins = d.getHours() * 60 + d.getMinutes();
    return (wd >= 1 && wd <= 5) && (mins >= 535 && mins <= 970); // 8:55〜16:10
  }
  function msToNextOpen(d) {
    var t = new Date(d.getTime());
    var mins = d.getHours() * 60 + d.getMinutes();
    var biz = (d.getDay() >= 1 && d.getDay() <= 5);
    if (biz && mins < 535) {
      t.setHours(8, 55, 0, 0);
    } else {
      t.setHours(8, 55, 0, 0);
      do { t.setDate(t.getDate() + 1); } while (!(t.getDay() >= 1 && t.getDay() <= 5));
    }
    return Math.max(1000, t.getTime() - d.getTime());
  }
  function tick() {
    var d = nowJST();
    if (isOpen(d)) {
      refreshPrices();
      console.log('[kabu] 価格ポーリング（開場中）', d.toLocaleTimeString('ja-JP'));
      setTimeout(tick, 5 * 60 * 1000);
    } else {
      var ms = Math.min(msToNextOpen(d), 6 * 3600 * 1000); // 最大6h毎に再判定
      console.log('[kabu] 閉場中：次回開場まで約' + Math.round(ms / 60000) + '分');
      setTimeout(tick, ms);
    }
  }

  /* ---- 長期保有トグル：holdings.txt を GitHub API で書き換える ----
     ONにすると holdings.txt の行に「長期」が付き、GitHub Actions 側の
     利確通知が止まる（損切・売りシグナルは従来どおり通知）。
     トークンはこの端末の localStorage にのみ保存し、送信先は api.github.com のみ。 */
  var GH_KEY = 'kabu_gh';
  var LONG_TOKENS = ['長期', '長期保有', 'long', 'longterm', 'hold'];

  function ghLoad() { try { return JSON.parse(localStorage.getItem(GH_KEY) || 'null'); } catch (e) { return null; } }
  function ghStore(v) { try { localStorage.setItem(GH_KEY, JSON.stringify(v)); return true; } catch (e) { return false; } }
  function ghDrop() { try { localStorage.removeItem(GH_KEY); } catch (e) {} }
  function ghGuess() {
    var owner = '', repo = '';
    var m = String(location.hostname || '').match(/^([^.]+)\.github\.io$/i);
    if (m) owner = m[1];
    var seg = String(location.pathname || '/').split('/').filter(function (x) { return x && x.indexOf('.') < 0; });
    if (seg.length) repo = seg[0];
    return { owner: owner, repo: repo, branch: 'main', path: 'holdings.txt' };
  }
  function b64enc(str) {
    var bytes = new TextEncoder().encode(str), bin = '';
    for (var i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    return btoa(bin);
  }
  function b64dec(b64) {
    var bin = atob(String(b64).replace(/\s/g, ''));
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder('utf-8').decode(bytes);
  }
  function isLongTok(x) { return LONG_TOKENS.indexOf(String(x).trim().toLowerCase()) >= 0; }

  /* holdings.txt の該当行に「長期」を付け外しする。行が無ければ null（config.py と同じ解釈） */
  function rewriteLong(text, code, on) {
    var lines = String(text).split('\n'), found = false;
    for (var i = 0; i < lines.length; i++) {
      var t = lines[i].trim();
      if (!t || t.charAt(0) === '#') continue;
      var parts = t.replace(/，/g, ',').split(',').map(function (x) { return x.trim(); });
      var kept = parts.filter(function (x) { return !isLongTok(x); });
      if (!kept.length || kept[0] !== String(code)) continue;
      found = true;
      while (kept.length > 1 && kept[kept.length - 1] === '') kept.pop();
      if (on) kept.push('長期');
      lines[i] = kept.join(',');
    }
    return found ? lines.join('\n') : null;
  }

  function ghContentsUrl(cfg) {
    return 'https://api.github.com/repos/' + encodeURIComponent(cfg.owner) + '/' +
      encodeURIComponent(cfg.repo) + '/contents/' + (cfg.path || 'holdings.txt');
  }
  function ghApi(cfg, method, url, body) {
    var opt = { method: method, cache: 'no-store', headers: {
      'Authorization': 'Bearer ' + cfg.token,
      'Accept': 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28'
    } };
    if (body) { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
    return fetch(url, opt).then(function (r) {
      return r.text().then(function (txt) {
        var j = null;
        try { j = txt ? JSON.parse(txt) : null; } catch (e) {}
        if (!r.ok) {
          var msg = (j && j.message) || ('HTTP ' + r.status);
          if (r.status === 401) msg = 'トークンが無効です(401)';
          else if (r.status === 403) msg = '権限不足(403) Contents: Read and write を確認';
          else if (r.status === 404) msg = '見つかりません(404) owner/repo/branch を確認';
          else if (r.status === 409) msg = '競合(409) 少し待って再実行してください';
          var err = new Error(msg); err.status = r.status; throw err;
        }
        return j;
      });
    });
  }
  function setLongRemote(cfg, code, on) {
    var url = ghContentsUrl(cfg);
    return ghApi(cfg, 'GET', url + '?ref=' + encodeURIComponent(cfg.branch || 'main') + '&t=' + Date.now())
      .then(function (j) {
        var text = b64dec((j && j.content) || '');
        var next = rewriteLong(text, code, on);
        if (next === null) throw new Error('holdings.txt に ' + code + ' の行がありません');
        if (next === text) return null;   // すでにその状態
        return ghApi(cfg, 'PUT', url, {
          message: (on ? '長期保有ON ' : '長期保有OFF ') + code + ' [skip ci]',
          content: b64enc(next), sha: j.sha, branch: (cfg.branch || 'main')
        });
      });
  }

  /* 自分の操作を prices.json（最大20分遅れ）が追いつくまで優先させる保存領域 */
  var LT_OV_KEY = 'kabu_long_ov';
  function ltOvGet() { try { return JSON.parse(localStorage.getItem(LT_OV_KEY) || '{}') || {}; } catch (e) { return {}; } }
  function ltOvSet(v) { try { localStorage.setItem(LT_OV_KEY, JSON.stringify(v)); } catch (e) {} }
  function ltOvPut(code, on) { var o = ltOvGet(); o[code] = on ? 1 : 0; ltOvSet(o); }

  /* prices.json の long 配列でカードの状態をそろえる（サーバー優先・未反映分だけ上書き） */
  function applyLong(list) {
    if (!list) return;
    var srv = {}, i;
    for (i = 0; i < list.length; i++) srv[list[i]] = 1;
    var ov = ltOvGet(), changed = false;
    Object.keys(ov).forEach(function (c) {
      if (!!srv[c] === !!ov[c]) { delete ov[c]; changed = true; }   // サーバーが追いついた
      else srv[c] = ov[c];
    });
    if (changed) ltOvSet(ov);
    document.querySelectorAll('[data-hold]').forEach(function (cd) {
      setCardLong(cd, !!srv[cd.getAttribute('data-hold')]);
    });
  }

  function setCardLong(card, on) {
    if (!card) return;
    card.setAttribute('data-hold-long', on ? '1' : '0');
    var b = card.querySelector('[data-lt]');
    if (b) {
      b.className = 'ltbtn' + (on ? ' on' : '');
      b.textContent = on ? '🌱 長期保有中' : '☾ 長期保有';
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    var box = card.querySelector('[data-ltbox]');
    if (box) box.hidden = !on;
  }
  function ltMsg(card, text, isErr) {
    var m = card && card.querySelector('[data-ltmsg]');
    if (!m) return;
    m.className = 'ltmsg' + (isErr ? ' err' : '');
    m.textContent = text || '';
  }
  function onLongClick(btn, code) {
    var card = btn.closest ? btn.closest('.card') : null;
    var cfg = ghLoad();
    if (!cfg || !cfg.token) {
      ltMsg(card, 'GitHubトークンの登録が必要です', true);
      openGh('「長期保有」を使うにはトークンの登録が必要です（この端末にのみ保存されます）。');
      return;
    }
    var on = !(card && card.getAttribute('data-hold-long') === '1');
    btn.disabled = true;
    ltMsg(card, on ? '長期保有ONに更新中…' : '長期保有OFFに更新中…');
    setLongRemote(cfg, code, on).then(function () {
      ltOvPut(code, on);
      setCardLong(card, on);
      ltMsg(card, on ? '利確通知OFF（holdings.txt 更新済み）' : 'holdings.txt 更新済み');
    }).catch(function (e) {
      ltMsg(card, '失敗: ' + ((e && e.message) || e), true);
    }).then(function () { btn.disabled = false; });
  }

  /* ---- GitHub 設定パネル（⚙） ---- */
  function gv(id) { var el = document.getElementById(id); return el ? String(el.value || '').trim() : ''; }
  function sv(id, v) { var el = document.getElementById(id); if (el) el.value = v == null ? '' : v; }
  function ghStat(text, cls) {
    var el = document.getElementById('ghstat');
    if (el) { el.className = 'ghstat' + (cls ? ' ' + cls : ''); el.textContent = text || ''; }
  }
  function openGh(note) {
    var panel = document.getElementById('ghpanel');
    if (!panel) return;
    panel.hidden = false;
    var cfg = ghLoad() || {}, g = ghGuess();
    sv('ghtoken', '');
    sv('ghowner', cfg.owner || g.owner);
    sv('ghrepo', cfg.repo || g.repo);
    sv('ghbranch', cfg.branch || g.branch);
    ghStat(note || (cfg.token ? 'トークン登録済み（変更するときだけ入力）' : ''), cfg.token ? 'ok' : '');
    try { panel.scrollIntoView({ block: 'nearest' }); } catch (e) {}
  }
  function wireGh() {
    var gear = document.getElementById('ghgear');
    if (gear) gear.addEventListener('click', function (e) {
      e.preventDefault(); e.stopPropagation();          // 見出し（▼）の開閉はさせない
      var sec = document.getElementById('hold-sec');
      if (sec) sec.open = true;
      var p = document.getElementById('ghpanel');
      if (p && !p.hidden) { p.hidden = true; return; }
      openGh();
    });
    var save = document.getElementById('ghsave');
    if (save) save.addEventListener('click', function () {
      var cur = ghLoad() || {};
      var cfg = { token: gv('ghtoken') || cur.token || '', owner: gv('ghowner'),
                  repo: gv('ghrepo'), branch: gv('ghbranch') || 'main', path: 'holdings.txt' };
      if (!cfg.token) { ghStat('トークンを入力してください', 'err'); return; }
      if (!cfg.owner || !cfg.repo) { ghStat('owner と repo を入力してください', 'err'); return; }
      ghStat('確認中…');
      ghApi(cfg, 'GET', ghContentsUrl(cfg) + '?ref=' + encodeURIComponent(cfg.branch))
        .then(function () {
          if (!ghStore(cfg)) { ghStat('保存できませんでした（プライベートブラウズ？）', 'err'); return; }
          sv('ghtoken', '');
          ghStat('保存しました。カードの「長期保有」を押せます', 'ok');
        })
        .catch(function (e) { ghStat('失敗: ' + ((e && e.message) || e), 'err'); });
    });
    var del = document.getElementById('ghdel');
    if (del) del.addEventListener('click', function () {
      ghDrop(); sv('ghtoken', ''); ghStat('この端末から削除しました');
    });
  }

  /* ---- ヘッダーに手動更新ボタン（⟳） ---- */
  function addRefreshBtn() {
    var meta = document.querySelector('header .meta');
    if (!meta || document.getElementById('pxrefresh')) return;
    var b = document.createElement('button');
    b.id = 'pxrefresh'; b.className = 'refresh'; b.type = 'button';
    b.textContent = '⟳ 更新';
    b.addEventListener('click', function () {
      b.disabled = true;
      refreshPrices().then(function () { setTimeout(function () { b.disabled = false; }, 1500); });
    });
    meta.appendChild(b);
  }

  /* ---- 初期化 ---- */
  function init() {
    addRefreshBtn();
    wireGh();
    injectStars();
    // ウォッチが1件以上あれば stocks.json を自動読込してウォッチ描画
    if (getWatch().length) { ensureStocks(renderWatch); } else { ensureWatchSec(); }
    // 初回の価格反映＋ポーリング開始
    refreshPrices();
    tick();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  /* ---- ジャンプメニュー・すべて閉じる/開く（セクションは <details> で▼開閉） ---- */
  (function wireJump() {
    var nav = document.getElementById('jump');
    if (!nav) return;
    var links = nav.querySelectorAll('a[href^="#"]');
    for (var i = 0; i < links.length; i++) {
      (function (a) {
        var t = document.getElementById(a.getAttribute('href').slice(1));
        if (!t) { a.style.display = 'none'; return; }
        a.addEventListener('click', function (e) {
          e.preventDefault();
          t.open = true;
          try { t.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (x) { t.scrollIntoView(); }
        });
      })(links[i]);
    }
    var btn = document.getElementById('foldall');
    function secs() { return document.querySelectorAll('details.sec'); }
    function sync() {
      var any = false, ss = secs();
      for (var i = 0; i < ss.length; i++) if (ss[i].open && ss[i].style.display !== 'none') any = true;
      if (btn) btn.textContent = any ? '全て閉じる' : '全て開く';
    }
    if (btn) btn.addEventListener('click', function () {
      var ss = secs(), any = false;
      for (var i = 0; i < ss.length; i++) if (ss[i].open && ss[i].style.display !== 'none') any = true;
      for (var j = 0; j < ss.length; j++) ss[j].open = !any;
      sync();
    });
    document.addEventListener('toggle', sync, true);
    sync();
    // 上端に貼り付いた時だけ、メニューの帯をすりガラスにする（それまでは札だけを空に浮かべる）
    var ticking = false;
    function stick() {
      ticking = false;
      var top = parseFloat(getComputedStyle(nav).top) || 0;
      nav.classList.toggle('stuck', nav.getBoundingClientRect().top <= top + 0.5);
    }
    var sky = document.querySelector('.sky');
    if (sky && 'IntersectionObserver' in window) {     // 見えない時は歯車を止めて電池を節約
      new IntersectionObserver(function (es) { sky.classList.toggle('rest', !es[0].isIntersecting); }).observe(sky);
    }
    window.addEventListener('scroll', function () {
      if (!ticking) { ticking = true; requestAnimationFrame(stick); }
    }, { passive: true });
    // 最初の1回は、画面の配置が決まった後に呼ばれる仕組みに任せる（起動中に配置の計算を割り込ませない）
    if ('IntersectionObserver' in window) {
      new IntersectionObserver(function (es, o) { o.disconnect(); stick(); }).observe(nav);
    } else { stick(); }
  })();
})();
"""


# 日米連動パネル（株オラクル ⇄ GLOBE ORACLE 共通。両リポジトリに同じものを置く）
XLINK_CSS = r"""
/* ── 日米連動パネル（両アプリ共通。各アプリの色変数をそのまま使う） ── */
.xapp{display:inline-flex;align-items:center;gap:4px;margin-top:10px;padding:6px 12px;border-radius:999px;font-size:12px;font-weight:700;
  color:var(--gold);border:1px solid var(--line2);background:rgba(255,255,255,.04);text-decoration:none;-webkit-tap-highlight-color:transparent}
.xapp:active{transform:scale(.97)}
.xl{display:flex;flex-direction:column;gap:10px;color:var(--fg)}
.xl-up{color:var(--buy)!important}.xl-dn{color:var(--sell)!important}
.xl-mut{margin:0;font-size:12px;color:var(--mut)}
.xl-verdict{border:1px solid var(--line2);border-radius:16px;padding:12px 14px;background:var(--card)}
.xl-verdict.lv4,.xl-verdict.lv3{border-color:rgba(76,208,125,.45);background:linear-gradient(135deg,rgba(76,208,125,.13),var(--card) 70%)}
.xl-verdict.lv0,.xl-verdict.lv1{border-color:rgba(255,107,134,.45);background:linear-gradient(135deg,rgba(255,107,134,.13),var(--card) 70%)}
.xl-vh{display:flex;align-items:center;gap:10px}
.xl-ic{font-size:28px;line-height:1}
.xl-vt{flex:1;min-width:0;display:flex;flex-direction:column}
.xl-vt small{font-size:10.5px;color:var(--mut);letter-spacing:.02em}
.xl-vt b{font-size:19px;font-weight:800;letter-spacing:.02em}
.xl-gauge{display:flex;gap:3px}
.xl-gauge span{width:9px;height:18px;border-radius:3px;background:rgba(255,255,255,.08)}
.xl-gauge span.on.neg{background:var(--sell)}.xl-gauge span.on.pos{background:var(--buy)}.xl-gauge span.on.mid{background:var(--gold)}
.xl-desc{margin:8px 0 0;font-size:13px;line-height:1.6}
.xl-ax{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:12px;color:var(--mut)}
.xl-ax b{color:var(--fg);font-variant-numeric:tabular-nums}
.xl-notes{margin:8px 0 0;padding-left:18px;font-size:12px;line-height:1.6;color:var(--fg)}
.xl-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px}
.xl-i{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 10px;min-width:0}
.xl-n{font-size:10px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.xl-v{font-size:14px;font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.xl-c{font-size:11.5px;font-weight:700;color:var(--mut);font-variant-numeric:tabular-nums}
.xl-meta{margin:0;font-size:11.5px;color:var(--mut);line-height:1.6}
.xl-sep{opacity:.5;margin:0 4px}
.xl-h3{margin:6px 0 0;font-size:14px;font-weight:800}
.xl-sum{font-size:12px;color:var(--mut);line-height:1.7}
.xl-sum b{font-variant-numeric:tabular-nums}
.xl-hl{display:flex;flex-direction:column;gap:6px}
.xl-h{display:grid;grid-template-columns:auto minmax(0,1fr) auto auto;grid-template-areas:"mk n p st" "mk n d d";align-items:center;gap:2px 8px;
  background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 10px}
.xl-mk{grid-area:mk;font-size:11px;font-weight:800;width:22px;height:22px;border-radius:7px;display:grid;place-items:center}
.xl-mk.jp{background:rgba(255,107,134,.16);color:#ff9fb1}.xl-mk.us{background:rgba(111,168,255,.16);color:#9cc2ff}
.xl-hn{grid-area:n;min-width:0;display:flex;flex-direction:column}
.xl-hn b{font-size:13px}.xl-hn small{font-size:11px;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.xl-hp{grid-area:p;text-align:right;font-size:13px;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.xl-hp small{margin-left:6px;font-size:12px}
.xl-hd{grid-area:d;display:flex;justify-content:flex-end;gap:10px;font-size:10.5px;color:var(--mut);font-variant-numeric:tabular-nums;white-space:nowrap}
.xl-st{grid-area:st;font-size:10.5px;font-weight:800;padding:2px 8px;border-radius:999px;background:rgba(255,255,255,.07);color:var(--mut);white-space:nowrap}
.xl-st.sell{background:rgba(255,107,134,.18);color:var(--sell)}.xl-st.buy{background:rgba(76,208,125,.18);color:var(--buy)}
.xl-st.warn{background:rgba(240,190,90,.2);color:var(--gold)}
.xl-src{margin:2px 0 0;font-size:10.5px;color:var(--mut);line-height:1.6}
.xl-src a{color:var(--gold);font-weight:700;text-decoration:none}
@media (max-width:360px){.xl-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""

# 和モダン配色への上書き（XLINK_CSS と xmarket.js は他アプリと共通なので触らず、ここで合わせる）
THEME_X_CSS = """
.xl-verdict,.xl-i,.xl-h{background:var(--paper)!important}
.xl-gauge span{background:rgba(27,42,74,.1)}
.xl-mk.jp{background:rgba(207,69,39,.12);color:var(--shu-d)}.xl-mk.us{background:rgba(58,84,136,.12);color:var(--ai-l)}
.xl-st{background:rgba(27,42,74,.07)}
.xl-verdict.lv4,.xl-verdict.lv3{border-color:rgba(29,122,80,.4);background:linear-gradient(135deg,rgba(29,122,80,.1),var(--paper) 70%)!important}
.xl-verdict.lv0,.xl-verdict.lv1{border-color:rgba(182,42,61,.4);background:linear-gradient(135deg,rgba(182,42,61,.09),var(--paper) 70%)!important}
.xl-st.sell{background:var(--sell-t)}.xl-st.buy{background:var(--buy-t)}.xl-st.warn{background:rgba(217,181,106,.2);color:var(--gold-d)}
#xmarket .xm{--xl:rgba(27,42,74,.13);--xl2:rgba(27,42,74,.22);--xc:var(--paper);--xg:var(--gold)}
#xmarket .xm-ga span{background:rgba(27,42,74,.1)}
#xmarket .xm-tr{background:linear-gradient(90deg,rgba(182,42,61,.4),rgba(27,42,74,.1) 45%,rgba(27,42,74,.1) 55%,rgba(29,122,80,.4))}
#xmarket .xm-tr i{box-shadow:0 0 0 2px rgba(255,252,246,.9)}
#xmarket .xm-adv{background:rgba(27,42,74,.05)}
#xmarket .xm-ch i{background:rgba(27,42,74,.2)}
#xmarket .xm-v.p{border-color:rgba(29,122,80,.4);background:linear-gradient(135deg,rgba(29,122,80,.1),var(--paper) 70%)}
#xmarket .xm-v.n{border-color:rgba(182,42,61,.4);background:linear-gradient(135deg,rgba(182,42,61,.09),var(--paper) 70%)}
#xmarket .xm-v.w{border-color:rgba(168,128,47,.45);background:linear-gradient(135deg,rgba(217,181,106,.16),var(--paper) 70%)}
"""


XLINK_JS = r"""
/* ── 日米連動（株オラクル ⇄ GLOBE ORACLE） ──
   両アプリは同じ GitHub Pages（kohei-omura.github.io）に公開しているので、相手の公開JSONを読むだけで連携する。
   端末の保存領域・トークン・既存の処理には一切触らない（読み取り専用）。
   判定は「米国株(①指数)×為替(②ドル円)」のクイックチェックに、③米金利・④日本固有の地合いを添える。 */
(function () {
  'use strict';
  var SELF = '__SELF__';
  var box = document.getElementById('xlink');
  if (!box || !window.fetch) return;
  var ROOT = /^(localhost|127\.0\.0\.1)$/.test(location.hostname) ? location.origin : 'https://kohei-omura.github.io';
  var K = ROOT + '/kabu-oracle/', G = ROOT + '/GLOBE-ORACLE/';

  function get(u) {
    return fetch(u + '?t=' + Date.now()).then(function (r) { return r.ok ? r.json() : null; })
      .catch(function () { return null; });
  }
  function esc(x) {
    return String(x == null ? '' : x).replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function num(v) { if (v === null || v === undefined || v === '') return null; v = Number(v); return isFinite(v) ? v : null; }
  function sg(v, d) { return (v > 0 ? '+' : v < 0 ? '−' : '±') + Math.abs(v).toFixed(d == null ? 1 : d); }
  function pc(v, d) { return v == null ? '—' : sg(v, d) + '%'; }
  function ud(v) { return v == null ? '' : v > 0 ? ' xl-up' : v < 0 ? ' xl-dn' : ''; }
  function chgOf(idx, k) { var d = idx && idx[k]; return d ? num(d.chg) : null; }
  function pxOf(idx, k) { var d = idx && idx[k]; return d ? num(d.price) : null; }

  /* 米国株の総合値（%）：S&P500 と NASDAQ を重く、ダウを軽く。取れた指数だけで平均する */
  function usMove(idx) {
    var w = { SP500: 0.4, NASDAQ: 0.4, DOW: 0.2 }, s = 0, t = 0;
    for (var k in w) { var c = chgOf(idx, k); if (c != null) { s += c * w[k]; t += w[k]; } }
    return t ? s / t : null;
  }
  var US_TH = 0.3, FX_TH = 0.2, FX_SHARP = 0.8, SOX_TH = 1.5;

  /* クイックチェック（むらちゃんの判断軸まとめ「3. 投資判断のクイックチェック」をそのまま実装） */
  function judge(idx, rg) {
    var us = usMove(idx), fx = chgOf(idx, 'USDJPY');
    if (us == null) return null;
    var u = us >= US_TH ? 1 : us <= -US_TH ? -1 : 0;
    var f = fx == null ? 0 : fx >= FX_TH ? 1 : fx <= -FX_TH ? -1 : 0;   /* +1 = 円安, −1 = 円高 */
    var sharp = fx != null && fx <= -FX_SHARP;
    var r;
    if (u > 0 && f > 0) r = [2, '強気', '☀', '米国株高＋円安：日本株にとって最強の上昇要因。特に輸出・ハイテク株に追い風'];
    else if (u > 0 && f < 0) r = sharp
      ? [0, '上がりにくい', '🌤', '米国株高でも急な円高：輸出企業の業績悪化が意識され、日本株は上がりにくい（連動が弱まる）']
      : [0, '方向感に迷う', '🌤', '米国株高＋円高：方向感に迷いやすい。輸出株より内需株が相対的に優位'];
    else if (u > 0) r = [1, 'やや強気', '🌤', '米国株高：翌朝の日本株は買い先行（ギャップアップ）で始まりやすい'];
    else if (u < 0 && f < 0) r = [-2, '弱気・リスクオフ', '☔', '米国株安＋円高：リスクオフ。全面安に警戒（新規買いは慎重に）'];
    else if (u < 0 && f > 0) r = [-1, '下落は限定的', '☁', '米国株安＋円安：円安が下支えとなり、日本株の下落は限定的になりやすい'];
    else if (u < 0) r = [-1, 'やや弱気', '☁', '米国株安：翌朝の日本株は売り先行で始まりやすい'];
    else if (f > 0) r = [1, '小動き・円安', '⛅', '米国は小動き。円安が輸出株の支えになりやすい'];
    else if (f < 0) r = [-1, '小動き・円高', '⛅', '米国は小動き。円高が輸出株の重荷になりやすい'];
    else r = [0, '中立', '⛅', '米国・為替とも小動き。日本固有の材料（決算・自社株買い等）で動きやすい'];
    var o = { lv: r[0], label: r[1], icon: r[2], desc: r[3], us: us, fx: fx, u: u, f: f, notes: [] };

    /* ① 半導体（SOX）は日本の関連銘柄に直結 */
    var sox = chgOf(idx, 'SOX');
    if (sox != null && sox >= SOX_TH) o.notes.push('半導体指数SOXが' + pc(sox) + '：日本の半導体関連（東京エレクトロン・アドバンテスト等）に追い風');
    else if (sox != null && sox <= -SOX_TH) o.notes.push('半導体指数SOXが' + pc(sox) + '：日本の半導体関連に逆風');
    /* ③ 金利差：米金利の上げ下げは日米金利差→ドル円を通じて効く */
    var tn = pxOf(idx, 'US10Y'), tc = chgOf(idx, 'US10Y');
    if (tn != null && tc != null) {
      var bp = tn - tn / (1 + tc / 100);              /* 前日比（%ポイント） */
      if (bp >= 0.05) o.notes.push('米10年金利が上昇（' + tn.toFixed(2) + '%）：日米金利差の拡大は円安・日本株高の方向');
      else if (bp <= -0.05) o.notes.push('米10年金利が低下（' + tn.toFixed(2) + '%）：金利差の縮小は円高・日本株の重荷の方向');
    }
    /* ④ 日本固有の地合い（デカップリング） */
    if (rg && rg.label) {
      if (u < 0 && rg.label === '上昇基調') o.notes.push('日経は上昇基調：米国安でも日本独自の強さ（業績・株主還元）で底堅い可能性');
      else if (u > 0 && rg.label === '下落基調') o.notes.push('日経は下落基調：米国高でも戻り売りが出やすい。推奨株数は半分のまま');
      else if (rg.label === '下落基調') o.notes.push('日経は下落基調：株オラクルの推奨株数は地合いに合わせて半分');
    }
    return o;
  }

  function idxTile(name, d, yen) {
    var p = d ? num(d.price) : null, c = d ? num(d.chg) : null;
    return '<div class="xl-i"><div class="xl-n">' + esc(name) + '</div><div class="xl-v">' +
      (p == null ? '—' : (yen ? '¥' : '') + p.toLocaleString(undefined, { maximumFractionDigits: 2 })) +
      '</div><div class="xl-c' + ud(c) + '">' + pc(c, 2) + '</div></div>';
  }
  function gauge(lv) {
    var h = '';
    for (var i = -2; i <= 2; i++) h += '<span class="' + (i === lv ? 'on ' : '') + (i < 0 ? 'neg' : i > 0 ? 'pos' : 'mid') + '"></span>';
    return '<div class="xl-gauge" aria-hidden="true">' + h + '</div>';
  }

  /* 保有：日米どちらの画面でも同じ一覧（自分の市場も含めて1つの表にする） */
  function rowsOf(hj, pj, mk) {
    var out = [], px = (pj && pj.px) || {};
    ((hj && hj.items) || []).forEach(function (h) {
      var cur = num(px[h.c]); if (cur == null) cur = num(h.p);
      out.push({ mk: mk, c: h.c, n: h.n || '', px: cur, buy: num(h.buy), tgt: num(h.tgt), stp: num(h.stp),
                 qty: num(h.qty) || 0, long: !!h.long });
    });
    return out;
  }
  function money(mk, v) {
    if (v == null) return '—';
    return mk === 'US' ? '$' + v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
                       : '¥' + Math.round(v).toLocaleString();
  }
  function holdTable(rows, rate) {
    if (!rows.length) return '<p class="xl-mut">保有銘柄はありません。</p>';
    rows.forEach(function (r) {
      r.pl = (r.px != null && r.buy) ? (r.px / r.buy - 1) * 100 : null;
      r.toS = (r.px && r.stp) ? (r.stp / r.px - 1) * 100 : null;
      r.toT = (r.px && r.tgt) ? (r.tgt / r.px - 1) * 100 : null;
      if (r.px != null && r.stp && r.px <= r.stp) { r.st = '損切圏'; r.sc = 'sell'; r.o = 0; }
      else if (r.px != null && r.tgt && r.px >= r.tgt && !r.long) { r.st = '利確圏'; r.sc = 'buy'; r.o = 1; }
      else if (r.toS != null && r.toS > -3) { r.st = '損切接近'; r.sc = 'warn'; r.o = 2; }
      else { r.st = r.long ? '長期' : '保有中'; r.sc = 'hold'; r.o = 3; }
    });
    rows.sort(function (a, b) { return a.o - b.o || (a.pl == null) - (b.pl == null) || (a.pl || 0) - (b.pl || 0); });
    var h = '<div class="xl-hl">';
    rows.forEach(function (r) {
      h += '<div class="xl-h">' +
        '<span class="xl-mk ' + (r.mk === 'US' ? 'us' : 'jp') + '">' + (r.mk === 'US' ? '米' : '日') + '</span>' +
        '<span class="xl-hn"><b>' + esc(r.c) + '</b><small>' + esc(r.n) + '</small></span>' +
        '<span class="xl-hp">' + money(r.mk, r.px) + '<small class="' + ud(r.pl).trim() + '">' + pc(r.pl) + '</small></span>' +
        '<span class="xl-hd"><small>損切まで ' + (r.toS == null ? '—' : pc(r.toS)) + '</small><small>' +
        (r.long ? '利確通知OFF' : '利確まで ' + (r.toT == null ? '—' : pc(r.toT))) + '</small></span>' +
        '<span class="xl-st ' + r.sc + '">' + r.st + '</span></div>';
    });
    h += '</div>';
    /* 合計：株数がある銘柄だけ実額（ドルは円換算して合算） */
    var yen = 0, have = 0, miss = 0;
    rows.forEach(function (r) {
      if (r.qty && r.px != null && r.buy) { yen += (r.px - r.buy) * r.qty * (r.mk === 'US' ? (rate || 0) : 1); have++; }
      else miss++;
    });
    var jp = rows.filter(function (r) { return r.mk === 'JP' && r.pl != null; });
    var us = rows.filter(function (r) { return r.mk === 'US' && r.pl != null; });
    function avg(a) { return a.length ? a.reduce(function (s, r) { return s + r.pl; }, 0) / a.length : null; }
    var s = [];
    if (jp.length) s.push('🇯🇵 ' + jp.length + '銘柄 平均 <b class="' + ud(avg(jp)).trim() + '">' + pc(avg(jp)) + '</b>');
    if (us.length) s.push('🇺🇸 ' + us.length + '銘柄 平均 <b class="' + ud(avg(us)).trim() + '">' + pc(avg(us)) + '</b>');
    if (have && rate) s.push('株数のある' + have + '銘柄の評価損益 <b class="' + ud(yen).trim() + '">' + (yen >= 0 ? '+' : '−') + '¥' + Math.round(Math.abs(yen)).toLocaleString() + '</b>');
    return '<div class="xl-sum">' + s.join('<span class="xl-sep">／</span>') + '</div>' + h +
      (miss ? '<p class="xl-mut">※株数が未登録の銘柄は損益率のみ（holdings.txt に株数を書くと実額で合算）</p>' : '');
  }

  function render(gp, kd, gh, kh, kp) {
    var idx = (gp && gp.idx) || {}, rg = kd && kd.regime, j = judge(idx, rg);
    var rate = pxOf(idx, 'USDJPY');
    var live = gp && gp.mkt && gp.mkt.open_ms && gp.mkt.close_ms && Date.now() >= gp.mkt.open_ms && Date.now() < gp.mkt.close_ms;
    var h = '';
    if (j) {
      h += '<div class="xl-verdict lv' + (j.lv + 2) + '"><div class="xl-vh"><span class="xl-ic">' + j.icon + '</span>' +
        '<span class="xl-vt"><small>' + (live ? '米国市場 取引中の途中経過から見た 次の東京市場' : '前夜の米国市場から見た 次の東京市場') + '</small>' +
        '<b>日本株：' + esc(j.label) + '</b></span>' + gauge(j.lv) + '</div>' +
        '<p class="xl-desc">' + esc(j.desc) + '</p>' +
        '<div class="xl-ax"><span>①米国株 <b class="' + ud(j.us).trim() + '">' + pc(j.us, 2) + '</b></span>' +
        '<span>②ドル円 <b>' + (j.fx == null ? '—' : (j.f > 0 ? '円安 ' : j.f < 0 ? '円高 ' : '横ばい ') + pc(j.fx, 2)) + '</b></span></div>' +
        (j.notes.length ? '<ul class="xl-notes">' + j.notes.map(function (n) { return '<li>' + esc(n) + '</li>'; }).join('') + '</ul>' : '') +
        '</div>';
    } else {
      h += '<p class="xl-mut">米国市場のデータを読み込めませんでした（GLOBE ORACLE の更新待ち）。</p>';
    }
    h += '<div class="xl-grid">' + idxTile('S&P 500', idx.SP500) + idxTile('NASDAQ', idx.NASDAQ) + idxTile('NYダウ', idx.DOW) +
      idxTile('SOX 半導体', idx.SOX) + idxTile('ドル円', idx.USDJPY, true) +
      (rg ? '<div class="xl-i"><div class="xl-n">日経平均</div><div class="xl-v">' + (num(rg.price) == null ? '—' : num(rg.price).toLocaleString()) +
        '</div><div class="xl-c' + ud(num(rg.chg1)) + '">' + (num(rg.chg1) == null ? '' : '前日 ' + pc(num(rg.chg1), 2)) + '</div></div>' : '') +
      '</div>';
    var meta = [];
    if (rg) meta.push('④ 日本の地合い ' + esc((rg.icon || '') + ' ' + rg.label) + '（日経20日 ' + pc(num(rg.chg20)) + '）');
    if (pxOf(idx, 'US10Y') != null) meta.push('③ 米10年金利 ' + pxOf(idx, 'US10Y').toFixed(2) + '%');
    if (meta.length) h += '<p class="xl-meta">' + meta.join('<span class="xl-sep">／</span>') + '</p>';
    h += '<h3 class="xl-h3">日米の保有まとめ</h3>' +
      holdTable(rowsOf(kh, kp, 'JP').concat(rowsOf(gh, gp, 'US')), rate);
    var src = [];
    if (gp && gp.asof) src.push('米国 ' + esc(gp.asof) + ' JST');
    if (kd && kd.generated) src.push('日本 ' + esc(kd.generated));
    h += '<p class="xl-src">' + src.join('・') + ' 時点 ／ ' +
      (SELF === 'kabu' ? '<a href="' + G + '">🌎 GLOBE ORACLE で米国株を見る ›</a>' : '<a href="' + K + '">🇯🇵 株オラクルで日本株を見る ›</a>') +
      '<br>判定は「米国株×ドル円」の目安です。日銀・FRBの会合や日本の決算発表がある日は、そちらが優先されることがあります。</p>';
    box.innerHTML = h;
    var cnt = document.getElementById('xlcnt');
    if (cnt && j) cnt.textContent = j.icon + ' ' + j.label;
  }

  function load() {
    return Promise.all([get(G + 'prices.json'), get(K + 'data.json'), get(G + 'holdings.json'),
                        get(K + 'holdings.json'), get(K + 'prices.json')])
      .then(function (a) { render(a[0], a[1], a[2], a[3], a[4]); })
      .catch(function (e) { console.warn('[xlink] 失敗', e); });
  }
  load();
  setInterval(function () { if (!document.hidden) load(); }, 10 * 60 * 1000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) load(); });
})();
"""


# ─────────────────────────────────────────────────────────────
#  🚀 テンバガー候補レーダー（近似設計）
#  ※ J-Quants無料枠(/fins/summary)は 売上高・営業利益・発行済株式数・業種 を返さない。
#    そのため取得可能な 純利益(FNP/NP)・EPS・純資産(Eq) で指示書の意図を近似する:
#      ・時価総額 ≈ 株価 × (純利益 / EPS)   … 発行済株式数=純利益/EPSで近似
#      ・売上高成長率 → 純利益成長率（2期）で代替
#      ・営業利益率 → ROE(純利益/純資産)で代替
#      ・増収継続 → 増益継続で代替 ・ 流動性 → 20日平均売買代金（日足から算出）
#      ・17業種ボーナスは業種データが無いため対象外（脚注に明記）
# ─────────────────────────────────────────────────────────────
def _tb_turnover20(df) -> float | None:
    """日足から直近20日平均売買代金（円）＝ Close×Volume の平均。"""
    try:
        if df is None or "Close" not in df or "Volume" not in df:
            return None
        c = df["Close"].astype(float)
        v = df["Volume"].astype(float)
        tv = (c * v).dropna().tail(20)
        if tv.empty:
            return None
        return float(tv.mean())
    except Exception:
        return None


def _growth(new, old):
    return ((new - old) / abs(old) * 100.0) if (new is not None and old not in (None, 0)) else None


def _tb_score(price: float, raw: dict, turnover20: float | None):
    """テンバガーの共通特徴への適合度(100点満点)。対象外は None。

    J-Quants の決算短信サマリーにある 売上高・営業利益・発行済株式数 を使う。
    それらが無い会社だけ、純利益成長・ROE・純利益/EPS で近似する（basis で区別）。
    返り値: dict(score, mcap_oku, parts, growth, margin, basis)
    """
    if not raw or price is None or price <= 0:
        return None
    eps = raw.get("eps_fore") or raw.get("eps_fy")
    profit = raw.get("profit_fore")
    if profit is None:
        profit = raw.get("profit_fy")

    # 時価総額：発行済株式数（自己株式を除く）× 株価。無ければ 純利益/EPS で近似
    shares = raw.get("shares")
    if not shares or shares <= 0:
        if not eps or eps <= 0 or profit is None or profit / eps <= 0:
            return None
        shares = profit / eps
    mcap_oku = price * shares / 1e8  # 億円

    # ① 時価総額(30点)：300億超は候補除外。100億未満=30／100〜300億=反比例で15〜25
    if mcap_oku > 300:
        return None
    s_mcap = 30.0 if mcap_oku < 100 else 25.0 - (mcap_oku - 100.0) / 200.0 * 10.0

    # ② 成長率(30点)：売上高（今期予想 vs 前期 ／ 前期 vs 前々期）。無ければ純利益で代替
    sales_based = raw.get("sales_fy") not in (None, 0) and raw.get("sales_fore") is not None
    if sales_based:
        g1 = _growth(raw.get("sales_fore"), raw.get("sales_fy"))
        g2 = _growth(raw.get("sales_fy"), raw.get("prev_sales_fy"))
    else:
        g1 = _growth(raw.get("profit_fore"), raw.get("profit_fy"))
        g2 = _growth(raw.get("profit_fy"), raw.get("prev_profit_fy"))
    if g1 is None:
        return None  # 成長不明は対象外
    if g1 >= 20 and (g2 is not None and g2 >= 20):
        s_growth = 30.0  # 2期連続+20%以上
    elif g1 >= 20:
        s_growth = 20.0
    elif g1 >= 10:
        s_growth = 10.0
    else:
        return None  # 直近+10%未満は候補除外

    # ③ 収益性(20点)：営業利益率（今期予想、無ければ前期実績）。無ければ ROE で代替
    #    15%↑=20／8〜15%=12／黒字〜8%=6／赤字は高成長(+30%超)なら6・他は除外
    margin, margin_based = None, False
    for op, sl in ((raw.get("op_fore"), raw.get("sales_fore")), (raw.get("op_fy"), raw.get("sales_fy"))):
        if op is not None and sl and sl > 0:
            margin, margin_based = op / sl * 100.0, True
            break
    if margin is None:
        eq = raw.get("equity")
        margin = (profit / eq * 100.0) if (eq and eq > 0 and profit is not None) else None
    if margin is None:
        s_prof = 6.0 if (profit or 0) > 0 or g1 > 30 else None
    elif margin >= 15:
        s_prof = 20.0
    elif margin >= 8:
        s_prof = 12.0
    elif margin > 0:
        s_prof = 6.0
    else:
        s_prof = 6.0 if g1 > 30 else None
    if s_prof is None:
        return None

    # ④ 成長の継続(10点)：連続して伸びた期数×3（上限10）
    streak = (1 if g2 is not None and g2 > 0 else 0) + (1 if g1 > 0 else 0)
    s_cont = min(10.0, streak * 3.0)

    # ⑤ 流動性(10点)：20日平均売買代金 3,000万〜30億=10／低すぎ・大きすぎ=各5／不明=5
    s_liq = 10.0 if (turnover20 is not None and 3.0e7 <= turnover20 <= 3.0e9) else 5.0

    # ※ 17業種ボーナス(+5)は業種データが無いため対象外
    total = min(100.0, s_mcap + s_growth + s_prof + s_cont + s_liq)
    return {
        "score": round(total),
        "mcap_oku": round(mcap_oku),
        "growth": round(g1, 1),
        "margin": round(margin, 1) if margin is not None else None,
        "basis": {"sales": sales_based, "margin": margin_based},
        "parts": {"mcap": round(s_mcap), "growth": round(s_growth),
                  "prof": round(s_prof), "cont": round(s_cont), "liq": round(s_liq)},
    }


def build_tenbagger(analyses: list, cfg: dict, buy_codes: set,
                    frames: dict | None = None, store=None) -> tuple[str, list]:
    """テンバガー候補レーダー TOP10 を生成。返り値: (section_html, index_rows)。

    財務は FundStore（data/fund_cache.json）を使う。今回の実行で新たに取るのは
    まだ財務の無い「小型で売買が成立している」銘柄から最大 fetch_cap 件だけ
    （場中の空き時間にも少しずつ補充されるので、日を追うごとに対象が広がる）。
    """
    tcfg = (cfg.get("tenbagger") or {})
    if not tcfg.get("enabled", True):
        return "", []
    from .fundstore import FundStore
    from . import jquants as JQ
    store = store or FundStore()
    cache_days = int(tcfg.get("cache_days", 14))
    amap = {a.code: a for a in analyses}
    # 売買代金が小さめ（≒小型）で最低限の流動性がある銘柄を優先して財務を埋める
    lo, hi = 3.0e7, 3.0e9
    pri = sorted((a for a in analyses if lo <= (a.turnover or 0) <= hi),
                 key=lambda a: a.turnover)
    need = [a.code for a in pri if not store.is_fresh(a.code, cache_days)]
    store.ensure(need, JQ.get_api_key(), max_age_days=cache_days,
                 cap=int(tcfg.get("fetch_cap", 12)))
    fresh = {c: store.get(c) for c in amap if store.get(c) is not None}

    frames = frames or {}
    prelim = [c for c in fresh if c in amap]
    turns = {c: (amap[c].turnover or _tb_turnover20(frames.get(c))) for c in prelim}

    scored = []
    for c in prelim:
        a = amap.get(c)
        if a is None:
            continue
        sc = _tb_score(a.price, fresh.get(c), turns.get(c))
        if sc is None:
            continue
        scored.append((a, sc))
    scored.sort(key=lambda x: x[1]["score"], reverse=True)
    top = scored[:10]

    print(f"[tenbagger] 財務キャッシュ {len(fresh)} ・ 候補 {len(scored)} ・ 表示 {len(top)}")

    if not top:
        return "", []

    cards = "".join(_tb_card(i, a, sc, (a.code in buy_codes)) for i, (a, sc) in enumerate(top, 1))
    foot = (
        '<p class="tb-foot">※テンバガーの共通特徴への適合度であり、株価上昇の予想・保証ではありません。'
        '超小型株は流動性が低く、値動きが極端になりやすいハイリスク領域です。'
        '株主構成・事業内容は必ずご自身でご確認ください。投資判断は自己責任です。'
        '<br><span class="tb-note2">（売上高・営業利益・発行済株式数は J-Quants の決算短信サマリーから算出。'
        '項目が無い会社だけ 純利益成長・ROE・純利益/EPS で近似し「≈」を付けています。'
        '17業種ボーナス・株主構成は対象外です。）</span></p>'
    )
    section = _section("🚀 テンバガー候補", "TENBAGGER RADAR", cards, "find",
                       sid="tb-sec", count=len(top), open_=False, foot=foot)
    index_rows = []
    for a, sc in top:
        index_rows.append({
            "c": _esc(a.code), "n": _esc(a.name), "g": a.signal,
            "sc": round(a.score), "p": round(a.price),
            "t": round(a.target) if a.target else None,
            "st": round(a.stop) if a.stop else None,
            "rr": a.rr, "r": [_esc(x) for x in (a.reasons or [])[:3]],
            "rk": 0, "m": "", "k": _search_key(a.name, a.code),
        })
    return section, index_rows


def _tb_card(rank: int, a, sc: dict, is_buy: bool) -> str:
    p = sc["parts"]
    tag = ""
    if sc["score"] >= 85:
        tag = '<span class="tb-tag t100">💎 100倍級の特徴</span>'
    elif sc["score"] >= 70:
        tag = '<span class="tb-tag t10">🚀 10倍級の特徴</span>'
    buy_badge = '<span class="tb-tag tbuy">⭐ テクニカルも買い</span>' if is_buy else ""
    chips = (
        f'<span class="tb-chip">時価総額 {p["mcap"]}</span>'
        f'<span class="tb-chip">成長 {p["growth"]}</span>'
        f'<span class="tb-chip">利益性 {p["prof"]}</span>'
        f'<span class="tb-chip">継続 {p["cont"]}</span>'
        f'<span class="tb-chip">流動性 {p["liq"]}</span>'
    )
    pct = max(0, min(100, sc["score"]))
    return (
        f'<div class="card tb-card" style="animation-delay:{rank*0.05:.2f}s">'
        f'<div class="row1"><span class="rank">{rank}</span>'
        f'<div class="title"><span class="code">{_esc(a.code)}</span>'
        f'<span class="name">{_esc(a.name)}</span>{_seg("")}</div>'
        f'<span class="tb-score">{sc["score"]}<i>点</i></span></div>'
        f'<div class="tb-meta"><span class="tb-mcap">時価総額 ~{sc["mcap_oku"]}億円</span>'
        f'<span class="tb-gr">{"売上成長" if sc["basis"]["sales"] else "売上(≈利益)成長"} {sc["growth"]:+.0f}%</span>'
        + (f'<span class="tb-roe">{"営業利益率" if sc["basis"]["margin"] else "営業利益率(≈ROE)"} {sc["margin"]:.1f}%</span>'
           if sc.get("margin") is not None else "")
        + '</div>'
        f'<div class="tb-bar"><span style="width:{pct}%"></span></div>'
        f'<div class="tb-tags">{tag}{buy_badge}</div>'
        f'<div class="tb-chips">{chips}</div></div>'
    )


def _holdings_export(holds: list, hold_as: list, cfg: dict, st: dict) -> dict | None:
    """保有銘柄を holdings.json 用に整える（利確・損切は保有カードと同じ固定値）。失敗しても画面は止めない。"""
    try:
        items = []
        for h, a in zip(holds, hold_as):
            tgt = stp = None
            if a is not None:
                tgt, stp = _holding_levels(h, a, cfg, st)
            else:
                lv = (st.get("levels") or {}).get(h["code"]) or {}
                tgt, stp = h.get("target") or lv.get("target"), h.get("stop") or lv.get("stop")
            items.append({"c": h["code"], "n": a.name if a is not None else "", "buy": h.get("buy"),
                          "tgt": tgt, "stp": stp, "long": bool(h.get("long")),
                          "p": round(a.price) if a is not None else None})
        return {"asof": M.now_jst().strftime("%Y-%m-%d %H:%M"), "ccy": "JPY", "items": items}
    except Exception as e:  # noqa
        print(f"[holdings.json] 失敗: {e}")
        return None


def build_html(cfg: dict, scan=None, store=None, st=None, track: bool = False) -> tuple[str, dict]:
    """ダッシュボードの HTML と data.json 用データを作る。scan を渡せば株価を取り直さない。"""
    from .fundstore import FundStore
    now = M.now_jst()
    date_str = now.strftime("%Y.%m.%d %H:%M")
    top = int(cfg.get("dashboard_top", 10))

    from . import state as ST
    holds = load_holdings()
    st = st if st is not None else ST.load()
    ST.prune_levels(st, [h["code"] for h in holds])
    scan = scan or R.scan_universe(cfg, extra_codes=[h["code"] for h in holds])
    store = store or FundStore()
    analyses = scan.analyses                     # テクニカルスコア順（検索の「総合順位」もこの順）
    total = scan.total
    hold_as = [scan.get(h["code"]) for h in holds]
    ranked = R.apply_fundamentals(R.liquid(analyses, cfg), cfg,
                                  extra=[x for x in hold_as if x is not None], store=store)
    buys = ranked[:top]
    R.attach_barrier_stats(buys, cfg, scan.frames, scan.regime)

    # 📈 買い候補の実績（大引け後だけ記録・採点。昼などは保存済みの結果を表示）
    from . import tracker as TR
    try:
        perf = TR.update(buys, scan.frames, now.date().isoformat(), add=track, bench=scan.bench)
        perf_recs = TR.load()
    except Exception as e:  # noqa  実績の失敗でダッシュボードを止めない
        print(f"[picks] 失敗: {e}")
        perf, perf_recs = {"n": 0, "open": 0}, []
    perf_section = _perf_section(perf, perf_recs)

    # 🚀 テンバガー候補レーダー（買い候補TOP10の下）
    buy_codes = {b.code for b in buys}
    tenbagger_section, _tb_index = build_tenbagger(analyses, cfg, buy_codes,
                                                   frames=scan.frames, store=store)
    store.save()

    mk = market_map(cfg)
    buy_sub = "TECH × FUNDAMENTAL" if any(b.combined is not None for b in buys) else "BUY SIGNALS"
    buy_cards = "".join(_card(i, a, True, mk.get(a.code, ""), V.chart(
        scan.frames.get(a.code), _esc(a.code),
        [("利確", a.target, "tgt"), ("指値", (a.ez or {}).get("dip"), "lim"), ("損切", a.stop, "stp")]))
        for i, a in enumerate(buys, 1))

    hold_section = ""
    if holds:
        # 保有株の「利確勝率・想定保有日数」を日足から試算（取得済みの日足を使う）
        for h, a in zip(holds, hold_as):
            if a is None:
                continue
            tgt, stp = _holding_levels(h, a, cfg, st)
            if tgt is not None and stp is not None:
                a.bt = R.S.barrier_stats(scan.frames.get(h["code"]), a.price, tgt, stp)
        hc = "".join(_holding_card(h, a, cfg, st, scan.frames.get(h["code"])) for h, a in zip(holds, hold_as))
        hold_section = _section("保有銘柄", "MY HOLDINGS", hc, "watch",
                                extra=GH_GEAR, head_extra=GH_PANEL, sid="hold-sec",
                                count=len(holds))

    index = []
    for rank, a in enumerate(analyses, 1):
        index.append({
            "c": _esc(a.code), "n": _esc(a.name), "g": a.signal,
            "sc": round(a.score), "p": round(a.price),
            "t": round(a.target) if a.target else None,
            "st": round(a.stop) if a.stop else None,
            "rr": a.rr, "r": [_esc(x) for x in (a.reasons or [])[:3]],
            "rk": rank, "m": mk.get(a.code, ""),
            "k": _search_key(a.name, a.code),
        })
    data = {
        "generated": date_str, "total": total,
        "regime": scan.regime,
        "buys": [vars(a) for a in buys],
        "perf": perf,
        "stocks": index,
    }
    regime_html = (f'<span class="regime">{_esc(R.regime_text(scan.regime))}</span>'
                   if scan.regime else "")

    head = (
        '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        '<title>株オラクル — Kabu Oracle</title>'
        + _font_preload() +
        '<link rel="manifest" href="manifest.json">'
        '<meta name="theme-color" content="#0d1730">'
        '<meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
        '<meta name="apple-mobile-web-app-title" content="株オラクル">'
        '<link rel="apple-touch-icon" href="apple-touch-icon.png?v=2">'
        '<style>' + _font_css() + CSS + XLINK_CSS + THEME_X_CSS + '</style></head>'
    )

    body = f'''<body data-total="{total}"><div class="sky" aria-hidden="true"><span class="wave"></span><span class="kasumi"></span><div class="in"><div class="hbox"><div class="hb2">{V.hero_gears()}<svg class="hart" viewBox="0 0 400 260" preserveAspectRatio="xMaxYMax meet" aria-hidden="true">
      <defs><linearGradient id="rz" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#e8b86a" stop-opacity="0"/><stop offset=".35" stop-color="#e2593a" stop-opacity=".85"/><stop offset="1" stop-color="#ff7a4d"/></linearGradient>
      <filter id="gl" x="-20%" y="-50%" width="140%" height="200%"><feGaussianBlur stdDeviation="3.2"/></filter></defs>
      <g fill="none" stroke="#d9b56a">
        <g opacity=".3" stroke-width="1.1"><path d="M236 18H270L284 32H300"/><path d="M392 120V150L378 164H330"/><path d="M226 158H252L264 146"/>
        <circle cx="236" cy="18" r="2.6"/><circle cx="330" cy="164" r="2.6"/><circle cx="226" cy="158" r="2.6"/></g>
      </g>
      <polyline points="0,244 52,226 92,234 140,200 182,210 228,168 268,178 318,122 380,78" fill="none" stroke="#ff6a3d" stroke-width="7" stroke-linecap="round" stroke-linejoin="round" opacity=".3" filter="url(#gl)"/>
      <polyline class="rise" points="0,244 52,226 92,234 140,200 182,210 228,168 268,178 318,122 380,78" fill="none" stroke="url(#rz)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
      <g fill="#0d1730" stroke="#f0d796" stroke-width="1.6"><circle cx="228" cy="168" r="3.2"/><circle cx="318" cy="122" r="3.6"/></g>
      <path d="M371 72L390 70L381 87Z" fill="#ff7a4d"/>
    </svg></div></div></div></div><div class="wrap">
  <header>
    
    <div class="brand"><span class="logo" aria-hidden="true">株</span><h1>株オラクル</h1><span class="en">Kabu Oracle</span></div>
    <div class="meta"><span>更新 <b>{date_str}</b></span><span>分析 <b>{total:,}</b> 銘柄</span><span id="pxasof"></span></div>
    <p class="stale" id="stale" role="status" hidden></p>
    {regime_html}
    <a class="xapp" href="https://kohei-omura.github.io/GLOBE-ORACLE/">🌎 米国株は GLOBE ORACLE ›</a>
  </header>
  <nav class="jump" id="jump">
    {'<a href="#hold-sec">保有</a>' if hold_section else ''}<a href="#xm-sec">日米</a><a href="#fx-sec">株×FX</a><a href="#buy-sec">買い候補</a><a href="#perf-sec">実績</a><a href="#tb-sec">テンバガー</a><a href="#search-sec">サーチ</a>
    <button type="button" id="foldall" aria-label="すべて折り畳む">全て閉じる</button>
  </nav>

  <details class="sec find" id="search-sec">
    <summary class="sh"><span class="st">銘柄サーチ</span><em>CODE SEARCH</em><span class="chev" aria-hidden="true"></span></summary>
    <div class="sbody">
    <input id="q" type="search" inputmode="text" autocomplete="off"
           placeholder="証券コード や 銘柄名（例: 7203 / トヨタ）">
    <div id="results" class="cards"></div>
    <p id="hint" class="empty">コードや銘柄名を入れると買い/売り判定・利確/損切・総合順位を表示します（上位8件）。</p>
    </div>
  </details>

  {hold_section}

  <details class="sec watch" id="xm-sec" open>
    <summary class="sh"><span class="st">日米連動</span><span class="cnt" id="xlcnt"></span><em>US → JP</em><span class="chev" aria-hidden="true"></span></summary>
    <div class="sbody"><div id="xlink" class="xl"><p class="xl-mut">米国市場（GLOBE ORACLE）を読み込み中…</p></div></div>
  </details>

  <details class="sec watch" id="fx-sec" open>
    <summary class="sh"><span class="st">株×FX連動</span><span class="cnt" id="xmcnt"></span><em>STOCK × FX</em><span class="chev" aria-hidden="true"></span></summary>
    <div class="sbody"><div id="xmarket" data-app="kabu"><p class="xl-mut">為替（FX Navi・Carry Navi）を読み込み中…</p></div></div>
  </details>

  {_section("買い候補", buy_sub, buy_cards, "buy", sid="buy-sec", count=len(buys))}

  {perf_section}

  {tenbagger_section}

  <footer>
    <b>免責</b>：本ページは自分用の分析補助であり投資助言ではありません。
    株価は約15〜20分遅延（yfinance）。シグナルは確率的で利益を保証しません。
    投資判断はご自身の責任で行ってください。<br>Generated by Kabu Oracle on GitHub Actions.
  </footer>
</div>'''

    ver = now.strftime("%Y%m%d%H%M")
    script = (f'<script src="app.js?v={ver}" defer></script>'
              f'<script src="xmarket.js?v={ver}" defer></script>')     # 株×FX連動（4アプリ共通）
    page = head + body + script + "</body></html>"
    data["_buys"] = buys          # write_dashboard が取り出して返す（JSON には書かない）
    data["_holds"] = _holdings_export(holds, hold_as, cfg, st)
    return page, data


def xmarket_note() -> str:
    """ランキング通知に足す「株×FX地合い」の2行（FX Navi・Carry Navi・GLOBE ORACLE の公開ファイルを読む）。
    補助情報で、ランキングの判定・推奨株数には使わない。読めなければ空文字（通知は従来どおり）。"""
    try:
        from . import xmarket
        own = None
        try:                       # 自分の地合いは、いま書き出した data.json を使う
            own = {"kabu": json.loads((DOCS / "data.json").read_text(encoding="utf-8"))}
        except Exception:  # noqa
            pass
        return xmarket.notify_line("kabu", own=own)
    except Exception as e:  # noqa
        print(f"[xmarket] 注記を作れませんでした: {e}")
        return ""


def write_dashboard(cfg: dict, scan=None, store=None, st=None, track: bool = False) -> list:
    """docs/ にダッシュボード一式を書き出し、買い候補 TOP（通知に使うのと同じ並び）を返す。"""
    DOCS.mkdir(exist_ok=True)
    from . import state as ST
    own_state = st is None
    st = ST.load() if own_state else st
    page, data = build_html(cfg, scan=scan, store=store, st=st, track=track)
    if own_state:
        ST.save(st)
    buys = data.pop("_buys", [])
    holds_out = data.pop("_holds", None)
    stocks = data.pop("stocks", [])
    (DOCS / "index.html").write_text(page, encoding="utf-8")
    (DOCS / "stocks.json").write_text(
        json.dumps(stocks, ensure_ascii=False, default=str, separators=(",", ":")), encoding="utf-8")
    (DOCS / "app.js").write_text(APP_JS + XLINK_JS.replace("__SELF__", "kabu"), encoding="utf-8")
    (DOCS / "data.json").write_text(
        json.dumps(data, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")
    (DOCS / "fonts").mkdir(exist_ok=True)
    for f in [FONTS / f"{n}.woff2" for *_, n in FONT_FACES] + [FONTS / "LICENSE.txt"]:   # 書体（kabu/assets/fonts が元）
        (DOCS / "fonts" / f.name).write_bytes(f.read_bytes())
    for name in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):   # アプリのアイコン（kabu/assets が元）
        try:
            (DOCS / name).write_bytes((ASSETS / name).read_bytes())
        except Exception as e:  # noqa
            print(f"[icon] {name} 失敗: {e}")
    try:                           # 株×FX連動（4アプリ共通の kabu/xmarket.js をそのまま公開する）
        (DOCS / "xmarket.js").write_text(XMARKET_JS.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception as e:  # noqa
        print(f"[xmarket.js] 失敗: {e}")
    if holds_out is not None:      # GLOBE ORACLE の「日米の保有まとめ」が読む
        (DOCS / "holdings.json").write_text(json.dumps(holds_out, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "name": "株オラクル", "short_name": "株オラクル",
        "start_url": "./", "scope": "./", "display": "standalone",
        "background_color": "#f4efe4", "theme_color": "#1b2a4a",
        "icons": [
            {"src": "icon-192.png?v=2", "sizes": "192x192", "type": "image/png"},
            {"src": "icon-512.png?v=2", "sizes": "512x512", "type": "image/png"},
        ],
    }
    (DOCS / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"ダッシュボード生成: {DOCS/'index.html'}", flush=True)
    return buys


def _live_levels(holds: list, prices: dict, cfg: dict, st: dict | None) -> dict:
    """保有銘柄の今の利確/損切 {code: [利確, 損切, 建値ストップか]}。

    カードの金額は昼と大引けの作り直しまで変わらないので、建値ストップで損切が上がった時などに
    通知と画面が食い違わないよう、株価と一緒に届ける。
    """
    out = {}
    if st is None:
        return out
    for h in holds:
        c = str(h["code"])
        if prices.get(c) is None or c not in (st.get("levels") or {}):
            continue
        t, s = fixed_levels(h, 0.0, float(prices[c]), cfg, st)
        out[c] = [t, s, bool(st["levels"][c].get("be") and h.get("stop") is None)]
    return out


def write_prices(cfg: dict, st: dict | None = None) -> dict:
    """表示中の買い/売りTOP・保有銘柄・監視銘柄の最新株価を docs/prices.json に書く。

    at＝書いた日時、open＝次に自動更新が始まる予定の時刻（休場日を飛ばした取引日の 9:05）。
    画面はこの2つで「更新が止まっている」ことに気づける。
    """
    from .session import next_open
    from . import data as D
    DOCS.mkdir(exist_ok=True)
    codes: set[str] = {str(c).strip() for c in (cfg.get("watchlist") or [])}
    # 保有銘柄はダッシュボードに常時表示されるので必ず対象に含める
    # （data.json の買い候補に入らない銘柄は、ここで足さないと価格が更新されない）
    holds = load_holdings()
    codes.update(str(h["code"]).strip() for h in holds if h.get("code"))
    # 長期保有マークも載せる。ダッシュボード生成(1日4回)を待たずに
    # ボタンの状態が holdings.txt と合うようにするため。
    longs = [str(h["code"]).strip() for h in holds if h.get("long")]
    dj = DOCS / "data.json"
    if dj.exists():
        try:
            d = json.loads(dj.read_text(encoding="utf-8"))
            for key in ("buys", "sells"):
                for a in d.get(key, []):
                    if a.get("code"):
                        codes.add(str(a["code"]))
        except Exception:
            pass
    prices = D.fetch_last_prices(sorted(codes))
    if codes and not prices:
        # 1件も取れない時に書くと「今の時刻・中身は空」になり、画面が新しく見えてしまう
        print("価格更新: 1件も取れなかったため、前の株価を残します")
        return {}
    at = M.now_jst()
    now = at.strftime("%H:%M")
    out = {"asof": now, "at": at.isoformat(timespec="seconds"),
           "open": next_open(at).isoformat(timespec="seconds"),
           "px": {k: round(v) for k, v in prices.items()}, "long": longs,
           "lv": _live_levels(holds, prices, cfg, st)}
    (DOCS / "prices.json").write_text(
        json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"価格更新: {len(prices)} 件 @ {now} JST")
    return out


def check_holdings(cfg: dict, st: dict | None = None) -> list[str]:
    """holdings.txt の各銘柄を監視し、利確/損切ラインに到達したらLINE/メール通知。

    同じ到達は1日1回だけ通知（data/state.json で管理）。約15〜20分遅延。
    st を渡されたら保存は呼び出し側に任せる（場中ループ用）。送った通知文のリストを返す。
    """
    from . import data as D
    from . import signals as S
    from . import notify as N
    from . import state as ST
    from .config import load_holdings, load_universe

    holds = load_holdings()
    if not holds:
        print("保有銘柄なし（holdings.txt）")
        return []

    codes = [h["code"] for h in holds]
    px = D.fetch_last_prices(codes)            # 現在値（日中足・約20分遅延）
    frames = D.fetch_many(codes)               # ATR・シグナル用の日足
    bench_df = D.fetch_one(cfg.get("benchmark", "^N225"))
    bench = bench_df["Close"] if bench_df is not None else None
    namemap = {c: n for c, n in load_universe(
        {"universe_file": cfg.get("universe_file", "data/universe_all.csv"), "markets": "all"})}

    own_state = st is None
    st = ST.load() if own_state else st
    ST.prune_levels(st, codes)
    today = M.now_jst().strftime("%Y-%m-%d")

    tp, sl, sg, be, ts = [], [], [], [], []
    marks, told = [], []        # 通知が届いてから「通知済み」にするもの
    rc = cfg.get("risk") or {}
    ts_days = int(rc.get("time_stop_days") or 0)
    ts_min = float(rc.get("time_stop_min_pct", 2))
    for h in holds:
        c = h["code"]
        buy = h.get("buy")
        name = namemap.get(c, "")
        df = frames.get(c)
        cur = px.get(c)
        if cur is None and df is not None and len(df):
            cur = float(df["Close"].iloc[-1])      # 日中足が取れない時は日足の最新値で見張る
            print(f"  {c}: 日中足が取れないため日足の最新値 ¥{cur:,.0f} で判定")
        if cur is None:
            print(f"  {c}: 株価が取れず判定できません（次の回で再試行）")
            continue
        atr = float(S.ind.atr(df, 14).iloc[-1]) if (df is not None and len(df) > 20) else 0.0
        tgt, stp = fixed_levels(h, atr, cur, cfg, st)     # 買値基準で固定したライン
        lv = (st.get("levels") or {}).get(c) or {}
        # ATR が出せない（日足の取得失敗など）場合は自動ラインを作らない。
        # 作ると 利確=損切=買値 になり、到達アラートが誤発報するため。
        pl = ((cur - buy) / buy * 100) if buy else 0.0
        # 長期保有マークが付いている銘柄は利確通知を出さない（損切・売りシグナルは出す）
        long_hold = bool(h.get("long"))
        if tgt and not long_hold and cur >= tgt and not ST.already(st, f"{c}:tp", today):
            tp.append(f"  {c} {name}  現在¥{cur:,.0f} / 買値¥{(buy or 0):,.0f} ({pl:+.1f}%)  利確¥{tgt:,.0f}")
            marks.append(f"{c}:tp")
        if stp and cur <= stp and not ST.already(st, f"{c}:sl", today):
            sl.append(f"  {c} {name}  現在¥{cur:,.0f} / 買値¥{(buy or 0):,.0f} ({pl:+.1f}%)  損切¥{stp:,.0f}")
            marks.append(f"{c}:sl")
        # 建値ストップに切り替わった（含み益が出たので、損切を買値に引き上げた）
        if lv.get("be") and lv.get("be_told") is False and h.get("stop") is None:
            told.append(lv)
            be.append(f"  {c} {name}  現在¥{cur:,.0f} ({pl:+.1f}%)  損切→買値¥{(buy or 0):,.0f}")
        # 時間切れ：買ってから time_stop_days 経っても伸びない（長期保有は除く）。1回だけ知らせる
        days = held_days(st, c)
        key = f"{c}:ts:{lv.get('since')}"
        if (ts_days and days is not None and days >= ts_days and not long_hold
                and pl < ts_min and key not in st.get("alerts", {})):
            ts.append(f"  {c} {name}  {days}日保有 ({pl:+.1f}%)  資金を寝かせず見直しを")
            marks.append(key)
        # テクニカルの売りシグナル転換（価格ラインとは別の早期サイン）
        if df is not None and len(df) > 80:
            an = S.analyze(df, c, name, bench=bench, cfg=cfg)
            if an.error is None and an.signal == "SELL" and not ST.already(st, f"{c}:sg", today):
                reason = an.reasons[0] if an.reasons else "下降サイン"
                sg.append(f"  {c} {name}  現在¥{cur:,.0f} ({pl:+.1f}%)  {reason}")
                marks.append(f"{c}:sg")

    sent = []
    if tp or sl or sg or be or ts:
        now = M.now_jst().strftime("%H:%M")
        parts = [f"🔔 株オラクル｜保有アラート（{now} JST・約20分遅延）"]
        if tp:
            parts.append("✅ 利確の目安に到達")
            parts += tp
        if sl:
            parts.append("🛑 損切の目安に到達")
            parts += sl
        if sg:
            parts.append("⚠ 売りシグナルに転換（テクニカル）")
            parts += sg
        if be:
            parts.append("🔒 建値ストップ：損切を買値に引き上げ（逆指値の変更を）")
            parts += be
        if ts:
            parts.append("⏳ 時間切れ：伸びない銘柄の見直し")
            parts += ts
        parts.append("※自分用の目安です。最終判断はご自身で。")
        msg = "\n".join(parts)
        print(msg)
        if N.notify_all(cfg, "【株オラクル】保有アラート", msg):
            for k in marks:
                ST.mark(st, k, today)
            for x in told:
                x["be_told"] = True
        else:
            print("通知が届かなかったため、次の回でもう一度知らせます")
        sent.append(msg)
    else:
        print("到達アラートなし")

    if own_state:
        ST.save(st)
    return sent
