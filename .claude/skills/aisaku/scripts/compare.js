// 複数のアイコン案（1024px の HTML）を並べて比べる一覧画像を作る。
// 使い方: NODE_PATH=$(npm root -g) node compare.js <出力png> <案A.html> <案B.html> [...] [--neighbors 他1.png,他2.png]
// --neighbors を付けると、各案を同じ作者のほかのアプリと並べたホーム画面の列も描く。
// 各案をホーム画面と同じ角丸で 180 / 60 / 40px、明るい背景と暗い背景に並べる。
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const args = process.argv.slice(2);
  const ni = args.indexOf('--neighbors');
  const neighbors = ni >= 0 ? args.splice(ni, 2)[1].split(',').filter(Boolean) : [];
  const [out, ...srcs] = args;
  if (!out || !srcs.length) { console.error('使い方: node compare.js <出力png> <案A.html> ...'); process.exit(1); }
  const b = await chromium.launch();
  const shots = [];
  for (const s of srcs) {
    const p = await b.newPage({ viewport: { width: 720, height: 720 } });
    await p.goto('file://' + path.resolve(s), { waitUntil: 'networkidle' });
    await p.evaluate(() => document.fonts && document.fonts.ready);
    await p.addStyleTag({ content: '.ic{transform:scale(.703125);transform-origin:0 0}' });
    await p.waitForTimeout(300);
    shots.push({ name: path.basename(s, '.html'), data: (await p.screenshot({ clip: { x: 0, y: 0, width: 720, height: 720 } })).toString('base64') });
    await p.close();
  }
  const img = (d, s) => `<img src="data:image/png;base64,${d}" style="width:${s}px;height:${s}px;border-radius:${s * .2237}px;box-shadow:0 2px 8px rgba(0,0,0,.25)">`;
  const col = (x) => `<div style="display:flex;flex-direction:column;align-items:center;gap:10px;font:600 13px sans-serif">
    <div style="display:flex;gap:16px;align-items:end;padding:18px;background:#f2f2f7;border-radius:12px">${img(x.data, 180)}${img(x.data, 60)}${img(x.data, 40)}</div>
    <div style="display:flex;gap:16px;align-items:end;padding:18px;background:#1c1c1e;border-radius:12px">${img(x.data, 60)}${img(x.data, 40)}</div>
    ${nb.length ? `<div style="display:flex;gap:14px;padding:14px;background:linear-gradient(160deg,#4a6fa5,#2b3f63);border-radius:12px">${[x.data, ...nb].map(d => img(d, 60)).join('')}</div>` : ''}
    <div>${x.name}</div></div>`;
  const nb = neighbors.map(f => require('fs').readFileSync(f).toString('base64'));
  const p = await b.newPage({ viewport: { width: 380 * shots.length + 40, height: 100 }, deviceScaleFactor: 2 });
  await p.setContent(`<body style="margin:0;padding:20px;display:flex;gap:20px;background:#fff;width:max-content">${shots.map(col).join('')}</body>`);
  await p.screenshot({ path: out, fullPage: true });
  await b.close();
  console.log('比較:', out);
})();
