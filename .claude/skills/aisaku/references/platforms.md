# 組み込み先ごとの置き方

| 種類 | 必要なサイズ | 置き方 |
|---|---|---|
| PWA（iPhone Safari のホーム画面） | 180（apple-touch-icon）, 192, 512 | `<link rel="apple-touch-icon" href="apple-touch-icon.png?v=N">`、manifest.json の icons に 192/512（`?v=N` を付ける）。`purpose: "any maskable"` を付けるなら大事なものを中央 80% に |
| ブラウザのタブ | 32（favicon） | `<link rel="icon" href="favicon-32.png?v=N" sizes="32x32">` |
| GitHub Pages で生成している場合 | 同上 | 生成フォルダ（docs/ など）を直接編集しないルールなら、元画像をソース側（例: `パッケージ/assets/`）に置き、生成処理でコピーする |
| Xcode（SwiftUI の iOS / Mac 共通） | 1024 | `Assets.xcassets/AppIcon.appiconset/` に `icon-1024.png` を置き、`Contents.json` の images に `{"filename":"icon-1024.png","idiom":"universal","platform":"ios","size":"1024x1024"}`。Mac 用が別枠なら 16〜1024 の各サイズを `--sizes 16,32,64,128,256,512,1024` で書き出して割り当てる |
| Android | 48〜192（mipmap）, 512（ストア） | `res/mipmap-*` に各サイズ。アダプティブアイコンなら前景（印）と背景（地）を分けて書き出す |

## 反映の確かめ方
- PWA: 公開後に `apple-touch-icon.png` の URL を開いて新しい画像か見る。iPhone はホーム画面から一度削除して追加し直す
- 生成処理を通す場合: 手元で生成を 1 回動かし、出力フォルダの画像が元画像と同じか `cmp` で確かめてから push
- Xcode: Clean Build 後に再インストール。古いアイコンが残る時はシミュレーター／端末からアプリを削除してから
