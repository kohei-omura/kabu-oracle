// アイコンの HTML（1024px）を各サイズの PNG と確認用の一覧画像に書き出す。
// 使い方: node render_icons.js <icon.html> <出力フォルダ> [--sizes 1024,512,192,180,32]
// アイコン1案の HTML（assets/canvas.html から描いたもの）を書き出す。
// 出力: icon-1024.png / icon-512.png / icon-192.png / apple-touch-icon.png(180) / favicon-32.png / preview.png
// Playwright はプリインストール版を使う（NODE_PATH=$(npm root -g) を付けて実行）。
const { chromium } = require('playwright');
const path = require('path');
const fs = require('fs');

(async () => {
  const [src, out] = process.argv.slice(2);
  if (!src || !out) { console.error('使い方: node render_icons.js <icon.html> <出力フォルダ>'); process.exit(1); }
  const i = process.argv.indexOf('--sizes');
  const sizes = (i > 0 ? process.argv[i + 1] : '1024,512,192,180,32').split(',').map(Number);
  fs.mkdirSync(out, { recursive: true });
  const names = { 180: 'apple-touch-icon.png', 32: 'favicon-32.png' };
  const url = 'file://' + path.resolve(src);
  const b = await chromium.launch();
  const made = [];
  for (const size of sizes) {
    const p = await b.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
    await p.goto(url, { waitUntil: 'networkidle' });
    await p.evaluate(() => document.fonts && document.fonts.ready);
    await p.addStyleTag({ content: `.ic{transform:scale(${size / 1024});transform-origin:0 0}` });
    await p.waitForTimeout(300);
    const name = names[size] || `icon-${size}.png`;
    await p.screenshot({ path: path.join(out, name), clip: { x: 0, y: 0, width: size, height: size } });
    made.push(name);
    await p.close();
  }
  // 確認用：ホーム画面と同じ角丸で、明るい/暗い背景に大小を並べる（小さくしても読めるかを見る）
  const big = path.join(out, made.includes('icon-512.png') ? 'icon-512.png' : made[0]);
  const data = fs.readFileSync(big).toString('base64');
  const cell = (s) => `<img src="data:image/png;base64,${data}" style="width:${s}px;height:${s}px;border-radius:${s * 0.2237}px;box-shadow:0 2px 8px rgba(0,0,0,.25)">`;
  const row = (bg, fg) => `<div style="display:flex;gap:28px;align-items:end;padding:28px;background:${bg};color:${fg};font:12px sans-serif">${[180, 120, 76, 60, 40].map(s => `<div style="text-align:center">${cell(s)}<div>${s}px</div></div>`).join('')}</div>`;
  // 中央80%の安全範囲（Android の maskable・iOS の角丸で切れない範囲）を重ねた見本
  const safe = `<div style="position:relative;width:180px;height:180px"><img src="data:image/png;base64,${data}" style="width:180px;height:180px"><div style="position:absolute;inset:18px;border:2px dashed #ff2d55;border-radius:50%"></div></div>`;
  const p = await b.newPage({ viewport: { width: 860, height: 100 }, deviceScaleFactor: 2 });
  await p.setContent(`<body style="margin:0;width:max-content"><div style="display:flex"><div>${row('#f2f2f7', '#333')}${row('#1c1c1e', '#ccc')}</div><div style="padding:28px;font:12px sans-serif;text-align:center">${safe}<div>安全範囲</div></div></div></body>`);
  await p.screenshot({ path: path.join(out, 'preview.png'), fullPage: true });
  await b.close();
  console.log('書き出し:', [...made, 'preview.png'].join(', '));
})();
