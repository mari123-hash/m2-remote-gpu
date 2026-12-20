# M2 Remote GPU 設計書（Phase 0, 2026-12-19）

## 目的と制約
Windows 旧型PC（Win10, B75M-DGS, Xeon E3-1225 v2, DDR3 6GB, Quadro 600）
でゲームを実行し、GPU 処理を MacBook Air M2 16GB に担当させる。
リモートデスクトップ/ストリーミングは達成としない。予算0円、
セキュリティ無効化なし、実験的カーネルドライバなし、アンチチート回避なし。

## 調査で判明した前提の修正（仮説からの変更点）
1. **通信は GbE/LAN の IP 通信が本線。** USB 3.0 直結（apple-ncm）は
   Win11 専用＋テスト署名ドライバで制約に抵触し不成立。
   Thunderbolt/USB4 は Windows 側にポートなし。
   → トランスポート抽象化は維持し、将来 USB-NCM が使える環境では
   「ただの IP リンク」として差し替え可能にする。
2. **Mac 側 Vulkan は KosmicKrisp 第一候補、MoltenVK 比較対象。**
   Khronos が MoltenVK を deprecated とし Apple Silicon では
   KosmicKrisp を推奨。両者の vulkaninfo 実測が Phase 0 の残課題。
3. **Windows 側は仮想 ICD。** Quadro 600 は DXVK/VKD3D のドライバ要件を
   満たさないため実 GPU 経由は不可。DXVK の下に「命令を Mac へ送る
   自作 Vulkan ICD」を置き、Mac 側が実際に提供できる機能だけを申告する。
4. **表示はまず Mac 側。** 無圧縮フレーム返送は GbE 帯域を超える。
   Windows 側返送は圧縮前提の将来課題。
5. **DX12/Cyberpunk 2077 は現構成では無理に近い**（cyberpunk-verdict.md）。
   当面の対象は Vulkan ネイティブ自作ベンチ → DX9/DX11（DXVK 経由）。

## アーキテクチャ
```
Windows ゲーム
  → DXVK DLL（d3d9/d3d11/dxgi、ゲーム隣に配置）
  → 自作 仮想 Vulkan ICD（捕捉・シリアライズ・リソース追跡）
  → トランスポート（TCP: 信頼性チャネル / 将来 UDP: 遅延優先）
  → Mac 側サーバ（受信・検証）
  → KosmicKrisp / MoltenVK → Metal → M2 GPU → Mac 画面表示
```
- 通信と描画は分離: プロトコル層（src/m2rg/protocol.py）は
  トランスポート非依存。USB-NCM/GbE は IP リンクとして同等に扱う。
- シェーダは SPIR-V バイナリを転送し Mac 側でキャッシュ
  （DXBC→SPIR-V は DXVK、SPIR-V→MSL は Mac 側実装）。
- リソース（バッファ/テクスチャ）はハンドル＋差分アップロード。
  host-visible メモリ/フェンス/読み戻しのネットワーク越しモデルが
  研究核（Venus でも仕様違反の実装依存とされる部分）。
- 同期: フレーム単位バッチ送信、PRESENT ack、フェンスは
  非同期完了通知を基本とし、同期往復を最小化する。

## 既存部品と自作範囲
- 使う: DXVK (zlib), KosmicKrisp/MoltenVK (Apache-2.0), SPIRV-Cross。
  設計参照: Venus/gfxstream（VM・共有メモリ前提のため直接流用不可）。
- 使わない: LiveRender（ライセンスなし・DX9/Win同士）、GPTK/D3DMetal
  （再配布不可とされ COM 再現も重い。M2 性能上限の参考のみ）、
  RenderDoc 再生（リアルタイム性・ポリシー）、Parsec/Sunshine（逆方向）。
- 自作: 仮想 ICD、プロトコル、Mac 側サーバ、リソース/同期モデル、
  ベンチ・テスト。

## フェーズ計画（改訂）
- Phase 0: 調査（完了）＋ Mac vulkaninfo 実測＋ GbE iperf3 実測（実機待ち）
- Phase 1: 通信ベンチ（骨格完了: tools/bench.py。実機 LAN で実測）
- Phase 2: 三角形描画コマンドを Mac GPU で実行（PoC プロトコル完了、
  NullRenderer の先に KosmicKrisp/MoltenVK 実行部を実装）
- Phase 3: テクスチャ/3D/シェーダ/カメラ
- Phase 4: 仮想 ICD として DXVK と接続
- Phase 5: DX9/DX11 ゲーム検証（Garry's Mod, Assetto Corsa）
- Phase 6: DX12 は KosmicKrisp 実測が必須条件を満たした場合のみ再判定

## 実機で悠雅にやってもらう手順（Phase 0 残り）
1. Mac: macOS バージョン確認。Vulkan SDK（KosmicKrisp 同梱版）を入れ
   `vulkaninfo` 出力を保存して共有。特に descriptor indexing 上限、
   transform feedback、geometry shader、push constant 上限。
2. Mac–Windows 間: USB-C–Ethernet アダプタの手持ち有無を確認。
   あれば直結、なければ既存 LAN 経由で iperf3 往復実測
   （Windows 側有線 LAN 速度の不審点の切り分け）。
3. Windows: 何もインストールしない（現段階では不要）。
   セキュリティ設定変更・ドライバ導入は一切しない。
