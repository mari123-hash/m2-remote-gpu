# DX11目標ロードマップ（2026-12-19、悠雅決定）

Cyberpunk/DX12 は一旦置き、DX11（Assetto Corsa 等、DXVK経由）を目指す。
各フェーズに「やめ時判定（kill criteria）」を置く。無理なら早く畳む。

## Phase 1: 通信実測（2026-12-19 再測完了、判定保留解除）
- Mac側5Gbpsリンク後の[再測](net-bench-20261219.md)でuploadは
  205.9 → 945.0 Mbit/s。64KiB RTT p95は約410.5 → 2.04ms。
- 実プロトコル込みで200 Mbit/sを明確にクリアし、通信のkill条件には該当しない。
  iperf3は任意とし、未測定のTCP帯域・再送数の確認に使う。
- kill: 実効 200Mbit/s 未満かつ直結でも改善しない → 対象を
  低 draw call の DX9/自作ベンチに縮小するか畳む。

## Phase 2: Mac GPU で三角形（達成 2026-12-19）
- 実測は MoltenVK 1.4.2 / api 1.4.357。DXVK 3.2.1 必須要件の不足は
  5項目のみ（geometryShader / shaderCullDistance /
  robustBufferAccess2 / nullDescriptor / depth_clip_enable）。
  詳細とフォーク緩和方針: docs/vulkaninfo-m2-verdict.md。
- 通信は既存LAN有線前提（Mac/Windowsとも有線接続あり、
  USB-C Ethernetアダプタは無し・購入前提にしない）。
- **実機成功（2026-12-19）**: 悠雅のMacBook Air M2で
  tools/mac_triangle_vulkan.py 実行、non-black pixels=8192 で
  ソフトウェア参照値と完全一致。Apple M2 / MoltenVK でGPU三角形描画
  実証済み（docs/mac-triangle-poc.md）。初回 segfault は ctypes
  argtypes 修正で解消（ad8baa3）。

## Phase 2.5: LAN越し Windows→Mac 三角形＋通信実測（達成 2026-12-19）
目標: WindowsクライアントがLAN越しに送った描画コマンドを、Mac受信
サーバが実Vulkan実行部で描き、PNG/画素数で正しさを確認する。
併せて通信ベンチで実効帯域・RTTを確定する。

実装タスク（Muse側、実機不要な範囲から）:
1. Vulkan実行部の部品化: tools/mac_triangle_vulkan.py の ctypes
   ラッパ（シグネチャ設定済み）を src/m2rg/ 配下のモジュールに切り出し、
   mac_renderer.VulkanRenderer.execute() から呼べる形にする。
   まず現行プロトコルの三角形1枚分（頂点バッファ＋固定シェーダ＋
   Draw＋Present）だけを実GPUで実行し、オフスクリーン→PNG読み戻し。
   頂点データは受信したバッファ内容を使う（固定値埋め込みにしない）。
2. 受信サーバ接続: serve 経路のレンダラを NullRenderer /
   SoftwareRenderer / VulkanRenderer で切替可能にし、Mac側で
   `serve --renderer vulkan` 的に起動できるようにする。Present ack は
   GPU完了（フェンス待ち）後に返す。失敗時は ERROR を返し落とさない。
3. Windowsクライアント: 既存クライアントで三角形フレームを送る
   最小スクリプト（tools/ 配下、標準ライブラリのみ、py で実行可）。
   接続先IPを引数で受け、ack のフレーム数と往復時間を表示する。
4. ローカル検証: Linux VM では SoftwareRenderer 経路とプロトコル
   テストで回帰確認。Vulkan経路はMac実機でのみ検証可能と明記し、
   構造体レイアウト等のテストは維持する。

実装状況（2026-12-19）: 1〜4 実装済み。**実機成功**: Windows
client→LAN→Mac VulkanRenderer 3フレーム ack 198.12/131.17/
129.86ms。ack約130msは通信律速ではなく毎フレーム固定費
（glslang再コンパイル、instance/device/pipeline再生成、PNG保存）
が支配的と分析し、VulkanContext永続化＋PNG初回/close時のみ保存＋
フレーム内訳ms表示を実装。対策後の実測は末尾の「現在地」参照。

実機タスク（悠雅、順に）:
1. 通信ベンチは再測済み。945.0 Mbit/sでPhase 2.5の通信kill条件にも非該当。
2. LAN三角形: Macで受信サーバ（Vulkan実行部）を起動し、
   Windowsからクライアントスクリプトを実行。Mac側に生成された
   PNG（non-black pixels=8192 期待）と両側のログを共有。
- kill: LAN実効が 200Mbit/s 未満で改善せず、かつ三角形往復が
  同期往復律速で Phase 3 の見込みが立たない → 対象縮小か畳む
  （Phase 1 kill criteria と共通）。Vulkan実行部の接続で
  MoltenVK 固有の壁（テクスチャ/シェーダ転送が実用にならない）が
  出たら Metal 直接実装への切替を検討、それも重ければ畳む。

## Phase 3: テクスチャ/3D/シェーダ（プロトコル拡張済み）
Phase 2.5の定常時ack短縮は実機確認済み。
1. テクスチャ実行接続: CreateTexture/UploadTextureDataを実GPUへ
   （image/sampler/descriptor、永続コンテキスト内にリソース表）。
   検証はテクスチャ付き三角形/四角形のPNG画素一致。
2. シェーダ実行接続: CreateShaderModuleのSPIR-Vをそのまま
   vkCreateShaderModuleへ（ハッシュキャッシュ）。固定シェーダ卒業。
   定数バッファ（MVP行列）更新→カメラ移動。
3. 自作3Dベンチ: 複数オブジェクト、毎フレーム定数更新、
   1280x1024相当でfps/ack分布を測る。表示はまだPNG/読み戻し。
4. 表示ウィンドウ: Mac側に実ウィンドウ表示（MoltenVK surface or
   Metal直接）。読み戻しを毎フレームやめるのが本命の高速化。
   ackはフェンス完了で返し、表示は非同期。
- kill: GbE 越しで自作ベンチが 30fps 相当を大きく下回り、
  ボトルネックが同期往復で解消見込みなし → 畳むか対象縮小。
  永続化後もackが50ms級で下がらず内訳でも説明できない場合も
  Phase 3前に立ち止まって切り分ける。

## Phase 4: 仮想ICD + DXVK 接続
- Windows側に最小 Vulkan ICD を実装し、DXVK の下に置く。
  まず自作 DX11 三角形プログラム、次に軽い DX11 タイトル。
- 最大の山: host-visible メモリ意味論と読み戻し。
- kill: DXVK 必須機能を Mac側が満たせず、機能を落とすと DXVK が
  起動しない → DXVK バージョンを下げる（1.10.x系）か畳む。

## Phase 5: DX11 ゲーム検証
- Assetto Corsa（DX11）を第一目標。Garry's Mod（DX9）も並行可。
- 判定は「起動して走れるか」ではなく「遊べる fps と遅延か」。
  1280×1024 最低設定で安定 30fps 以上を合格ラインとする（仮）。

## Phase 6: 最適化 / DX12再判定
- 差分転送、シェーダキャッシュ、フレーム先行数の調整。
- DX12 は KosmicKrisp 実測が VKD3D 必須条件を満たした場合のみ再判定。

## 現在地（2026-12-19）
- Phase 0 完了。プロトコル拡張（テクスチャ/インデックス/フェンス等）実装済み。
- Mac vulkaninfo 実測済み（MoltenVK 1.4.2、不足5項目、フォーク緩和で
  DX11対象限定なら成立見込み。docs/vulkaninfo-m2-verdict.md）。
- 通信: Mac/Windowsとも有線接続あり。既存LAN有線前提で計画する
  （アダプタ購入前提なし）。Mac側5Gbpsリンク時の実効945.0 Mbit/sは
  GbE上限付近。Windows側または経路の1Gbps級の制約を推定（箇所未特定）。
  Mac側アダプターの不調申告があり、リンク安定性は要観察。
  切断・帯域低下・遅延急増の再発時は両端のリンク速度を確認し再測する。
- 仮想ICD申告セット確定済み（icd/icd_capabilities.json、
  docs/icd-declaration.md）。不足5項目は正直申告＋フォーク緩和明示、
  申告と実測の矛盾は icd_caps の検証で防止。
- 三角形PoC: ソフトウェアラスタライザでコマンド→描画→PNG実証済み
  （docs/mac-triangle-poc.md、参照画像あり）。
- **Mac実機GPU三角形 成功（2026-12-19）**: Apple M2 / MoltenVK で
  non-black pixels=8192、参照値と完全一致。Phase 2 達成。
- **Phase 2.5達成（2026-12-19）**: LAN越し三角形実機成功
  （ack 198/131/130ms）。永続化再実測: frame1 182.06ms、
  frame2以降 9.51〜10.16ms、Mac GPU区間約0.7ms/frame。
  詳細ログ抑制と全画素走査の初回限定後、ackはframe1 213.82ms、
  frame2 10.05ms、frame3〜10 1.14〜1.26ms。Mac側計測合計は約0.4ms/frame。
- **Phase 3中核達成（2026-12-19、実機成功）**: `--phase3`
  市松テクスチャ四角形（クライアントSPIR-V + MVP定数バッファ回転）
  がWindows→LAN→Mac M2 GPUで成功。ack frame1 312.64ms、
  frame2以降 0.99〜1.61ms、Mac non-clear pixels=41936、
  frame timings定常約0.5ms/frame。手組みSPIR-V命令番号修正が
  正しかったことが確定。bench3d実機実測済み（cubes=100 frames=60、ack p50=1.108ms p95=2.188ms fps=226.38、316B/frame）。残りは表示ウィンドウ、
  深度テスト、複数drawのバインド切替、1280x1024評価、iperf3（任意）。
  KosmicKrisp実測は当面不要。

## Phase 3 追記（2026-12-19）

三角形の定常 ack は実機で 1.14〜1.26 ms。テクスチャ付き四角形
（--phase3）も修正後に実機成功: ack frame1 312.64 ms、以降
0.99〜1.61 ms、non-clear pixels=41936、定常timings約0.5 ms。

### 自作ベンチ

受信側で `python3 tools/lan_triangle.py serve --renderer software --size 128`、
送信側で `py tools/bench3d.py <Mac-IP> --frames 120 --cubes 9`。
実機再試験時は受信側を `--renderer vulkan` に切り替える。現行 CLI は正方形。
1280×1024 の評価には受信側の幅・高さの個別指定が必要。

- XY+UV 入力に合わせて立方体を CPU で等角投影し、背面を先に並べる。
  1個24頂点・36インデックス、uint16 で最大2730個。複数 draw は検証を通るが
  パス内の uniform 更新は不可で、Vulkan の描画仕様も uniform を共有する。
  全体を1回の DrawIndexed で描き、MVP で画面内回転する。
  深度テスト・独立した3軸回転・多数の draw 呼び出しの負荷は測れない。
- 初期転送を除き初回描画を含む。ack は MVP 送信開始から Present 返信まで、
  p50/p95 は nearest rank、fps はループ全体。bytes/frame は往復プロトコル
  ヘッダ込みで TCP/IP を除く。ソフトウェア時の PNG 保存も次フレームに影響する。

### Mac プレビュー（Tk 白画面対策は実機再確認待ち）

Tk が使える環境で、接続済みの link と新規 VulkanRenderer に対し以下を
メインスレッドで実行する想定。CLI では serve --window で利用できる。
既存の PNG 通知も残す場合は元のコールバックを保存して両方呼ぶ。

```python
from threading import Thread
from m2rg.server import serve
from m2rg.window_presenter import WindowPresenter

preview = WindowPresenter()
renderer.on_present = preview.on_present
worker = Thread(target=serve, args=(link, renderer))
worker.start()
try:
    preview.run()
finally:
    link.close()
    worker.join()
```

serve は ack 送信後に callback(renderer) を呼ぶ。受信スレッドで RGBA を
コピーし、Tk 側で最新1枚だけを表示する。image.get() では Aqua の最終表示を
確認できないため、Mac は既定で put()・等倍を使う。M2RG_TK_SAFE=1 で全OSに
同じ経路を強制し、=0 で従来の PPM＋zoom を選べる。PPM と拡大後の画素検証に
失敗した場合はそれぞれ put()、等倍に切り替える。Xvfb 実測で 256×256 の
put() 経路は約35ms/refresh だが、ack は表示完了を待たない。
1280×1024 なら毎回 5 MiB の
GPU 読み戻しに加えて CPU コピーと RGB 変換が必要。表示 fps は ack と別。
将来は MoltenVK の Metal surface と swapchain へ直接描画し、検証時だけ読み戻す。

## Phase 4 追記

`python3 tools/dxvk_gap_report.py` で仮想 ICD の申告を検証し、不足5項目を表示。
[DXVK フォーク計画](dxvk-fork-plan.md) にビルド、緩和箇所、代替処理、
段階試験と中止条件を整理した。ICD とフォークの実装・実機検証は今後。
