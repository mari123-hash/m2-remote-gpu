# 三角形PoC: Mac実機GPU描画 実証済み（2026-12-19）

## 実機成功（2026-12-19、悠雅のMacBook Air M2）

`tools/mac_triangle_vulkan.py triangle-mac.png` を実機実行し成功。
`physical device: Apple M2`、全Vulkan呼び出し（vkCreateInstance〜
vkQueueSubmit〜vkWaitForFences〜読み戻し〜vkDestroyInstance）正常終了、
**non-black pixels=8192** でソフトウェア参照値と完全一致。
Apple M2 / MoltenVK（Homebrew libvulkan）でGPU三角形描画が実証された。
Phase 2 の「Mac GPUで三角形」達成。

経緯: 初回実行は segfault（ctypes argtypes 未設定で64bitハンドルが
32bitに切り捨てられていた＋構造体レイアウト誤り）。修正
（コミット ad8baa3）後の再実行で成功。

未検証のまま残るもの: LAN越しの Windows クライアント→Mac受信サーバ
経由の描画、テクスチャ/シェーダ転送の実機実行、ウィンドウ表示、
通信実測（net_bench）。次フェーズ計画は docs/dx11-roadmap.md 参照。

## 実証済み（Linux VM、CPUのみ・GPU実行ではない）

コマンド→描画→画像のパイプライン全体を通した:

```
PYTHONPATH=src python3 tools/triangle_png.py out.png
```

- 実プロトコル経路（HELLO → 頂点アップロード → セットアップbatch →
  フレームbatch → PRESENT ack）をメモリトランスポートで実行し、
  受信側 `SoftwareRenderer`（CPUラスタライザ、標準ライブラリのみ）が
  256x256 PNGを出力する。
- 結果: 非クリア画素 8192（= 256x256 の 1/8、三角形面積と一致）、
  黒背景に赤（上）・緑（左下）・青（右下）の頂点カラー補間三角形。
  参照画像: `docs/triangle-software-reference.png`
- 頂点カラーはプロトコルに色属性が無いため頂点インデックス由来
  （0=赤,1=緑,2=青）。Mac側シェーダも gl_VertexIndex で同じ規約にし、
  両経路で同じ絵になることを実機確認の判定基準にする。
- DrawIndexed / SetViewport 経路もソフトウェア側で動作確認済み（テスト）。

これは単体では **GPU実行の実証ではない**（CPU描画）。
GPU実行の実証は冒頭の実機成功（2026-12-19）を参照。

## Mac実機手順（2026-12-19 実機成功済み。再現用に残す）

前提: libvulkan + MoltenVK + glslangValidator。セキュリティ設定の
変更は不要。悠雅のMacは vulkaninfo 実測済み（MoltenVK 1.4.2）なので
ローダーは既にあるはず。まず `--check` で見つかるか確認し、
見つからなければ Homebrew で軽量に入れる（SDK フル 883MB は不要）:

```
brew install vulkan-tools molten-vk glslang
```

それでも駄目な場合のみ Vulkan SDK for macOS
（https://vulkan.lunarg.com/sdk/home#mac、予算0円の範囲）。

リポジトリをMacに持ってきて（git clone / コピーどちらでも）、
プロジェクト直下で:

```
python3 tools/mac_triangle_vulkan.py --check
python3 tools/mac_triangle_vulkan.py triangle-mac.png
```

- `--check` は libvulkan / glslangValidator が見つかるかだけ表示する。
- 本実行は ctypes 経由で MoltenVK を直接叩き、オフスクリーン
  256x256 に同じ三角形を描いて読み戻し、PNGを書く。
  成功すれば「physical device: Apple M2」「non-black pixels=8192」
  付近の表示が出て、参照画像と同じ絵（赤上・緑左下・青右下）が
  得られるはず。
- 初回実機実行は segfault したが、ctypes シグネチャ修正後に成功
  （冒頭参照）。各Vulkan呼び出し前後に `[m2rg]` ログが出るので、
  将来落ちても最後の行で箇所が分かる。

判定:
- PNGが参照画像と一致 → Phase 2 の「Mac GPUで三角形」達成。**済み**
  （2026-12-19、non-black pixels=8192）。
  次は受信サーバ（serve）の先にこの実行部を接続し、
  LAN越しに Windows 側クライアントから描かせる
  （docs/dx11-roadmap.md Phase 2.5）。
- libvulkan が見つからない → SDK のインストール場所を教えてもらう
  （`M2RG_VULKAN_LIB` 環境変数で直接指定も可）。
- VkResult エラー → 数値を共有。構造体・拡張まわりを修正する。
