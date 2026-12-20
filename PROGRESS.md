# Progress

## 2026-12-19

Implemented v1 framing and capability negotiation, triangle command serialization, staged uploads, memory and TCP adapters, a synchronous client, NullRenderer and a benchmark. Exercised the memory path and codec tests on Linux with Python 3.12.3. The sandbox denied socket creation before the TCP test and benchmark could connect. Real loopback and hardware validation remain open.

## 2026-12-19 Phase 0 調査完了・Cyberpunk判定
- 調査3本完了: docs/research-transport.md / research-graphics-stack.md / research-remote-gpu.md
- USB直結(apple-ncm)はWin11専用+テスト署名で制約抵触→GbE/LAN本線に変更。
- Mac側VulkanはKosmicKrisp第一候補（MoltenVK deprecated）。実機vulkaninfo待ち。
- Cyberpunk 2077判定: 現構成では無理に近い（docs/cyberpunk-verdict.md）。
  DX12必須機能ギャップ＋帯域＋ホストCPU/RAM最低要件未満。
- PoC骨格（Codex実装）: プロトコル/コマンド/トランスポート/NullRenderer/
  ベンチ。テスト11件全通過（TCPループバック含む、Muse側で再実行確認）。
  bench TCP: RTT p50 35us(8B), upload 271MiB/s, triangle batch 16,431 frames/s
  ※Linux VMループバック値。実機・GPU実行は未検証。
- 次: Mac vulkaninfo実測、GbE iperf3実測、Phase 2（Mac GPUで三角形）。

## 2026-12-19 DX11目標へ転換（悠雅決定）
- Cyberpunk/DX12は一旦置き、DX11（Assetto Corsa等、DXVK経由）を目指す。
- docs/dxvk-requirements.md: DXVK最新3.2.1。真の必須はgeometryShader
  feature（無いとデバイス拒否）。transform feedbackは任意（SO作成失敗のみ）。
  必須53項目+必須拡張6種を列挙。1.10.3は単純な逃げ道にならない。
- プロトコル拡張実装（Codex、約17kトークン）: テクスチャ/部分更新/
  インデックス描画/ビューポート/フェンス/破棄/機能ネゴシエーション。
  テスト17件全通過（Muse側再実行確認）。GPU実行は未検証。
- docs/protocol-v2-design.md / dx11-roadmap.md（kill criteria付き）/
  real-hardware-checklist.md（悠雅用実機手順）を作成。
- Mac側骨格: src/m2rg/mac_renderer.py（インターフェースのみ、未実装）、
  tools/vulkaninfo_check.py（vulkaninfo JSONをDXVK必須要件と突き合わせ、
  合成JSONで動作確認済み、実機未検証）。
- 実機待ち: Mac vulkaninfo、USB-C Ethernet有無、iperf3実測。

## 2026-12-19 Mac実機vulkaninfo判定
- 悠雅のMac実機プロファイルJSON（Apple M2 / MoltenVK 1.4.2 /
  api 1.4.357、KosmicKrispではない）を判定。
- tools/vulkaninfo_check.py をプロファイル形式対応に修正し、
  DXVK 3.2.1必須要件全項目（feature 50判定+拡張6種）で突き合わせ。
  不足は5項目のみ: geometryShader / shaderCullDistance /
  robustBufferAccess2 / nullDescriptor / VK_EXT_depth_clip_enable。
  tessellationShader=True、descriptor indexing上限も大きい。
- 評価（docs/vulkaninfo-m2-verdict.md）: DXVKフォークでrequire緩和+
  GS不使用タイトル限定ならDX11（Assetto Corsa想定）は成立見込み。
  GS使用タイトルは該当エフェクト欠落/起動不可。computeエミュは
  初期不要。nullDescriptor代替（ダミーバインド）が要調査点。
- 通信: Mac/Windowsとも有線接続あり、USB-C Ethernetアダプタ無し。
  既存LAN有線前提（購入前提なし）。iperf3実測は未実施。
- テスト17件全通過（再実行確認）。GPU実行は未検証。
- 次: 仮想ICD申告セット確定、Mac三角形PoC、iperf3実測。

## 2026-12-19 仮想ICD申告セット確定＋三角形PoC前進
- icd/icd_capabilities.json: M2/MoltenVK 1.4.2実測転記の申告セット確定。
  api 1.4.357、FL11_0（logicOp=Falseで11_1不可）、MSAA最大4x、
  limitsは実測値のみ。不足5項目は正直に「なし」申告し、
  DXVKフォーク緩和項目として fork_action/impact 付きで明示。
  portability_subsetは判定docで未確認のため未申告（要プロファイル確認）。
- 検証: src/m2rg/dxvk_requirements.py（要件の単一情報源化、
  vulkaninfo_checkも参照に変更・挙動同一）+ src/m2rg/vulkaninfo.py
  （パーサ共通化）+ src/m2rg/icd_caps.py。申告を盛る編集は
  validate_manifest が落とす。実機vulkaninfo JSONとの突き合わせ
  （申告True×実測False=エラー）も実装。合成プロファイルで
  vulkaninfo_check が不足5項目だけNGになることを確認。
- 三角形PoC: src/m2rg/software_renderer.py（CPUラスタライザ）+
  src/m2rg/png.py（標準ライブラリPNG）+ tools/triangle_png.py。
  実プロトコル経路（HELLO→upload→setup→frame→PRESENT ack）で
  256x256 PNG生成を実証: 非クリア8192px（面積1/8と一致）、
  赤上・緑左下・青右下を目視確認。参照画像
  docs/triangle-software-reference.png。DrawIndexed/Viewportも動作。
  ※CPU描画でありGPU実行ではない。
- Mac実機用: tools/mac_triangle_vulkan.py（ctypesでMoltenVK直接、
  オフスクリーン描画→読み戻し→PNG、頂点カラー規約はソフト側と同一）。
  構造体レイアウトはVulkan ABIサイズ照合済み（テストで固定）。
  実機未検証。手順と判定基準: docs/mac-triangle-poc.md。
- テスト30件全通過（17→30）。Codex不使用。
- 次: 悠雅のMacで mac_triangle_vulkan.py 実行（--check→本実行）、
  iperf3実測。成功したら受信サーバ先へのVulkan実行部接続へ。

## 2026-12-19 LAN実機ベンチ追加
- tools/net_bench.py: Mac側 serve / Windows側 client で実プロトコル
  経由の RTT・アップロード・三角形フレームレートを測る自前ベンチ
  （iperf3代替/補完、標準ライブラリのみ）。
  Linux VMループバックで動作確認: RTT p50 34us(8B)、
  upload 245.8MiB/s、triangle 11,394 frames/s ※ループバック値。
- docs/real-hardware-checklist.md §3b に実機手順追加。
  docs/mac-triangle-poc.md の前提を Homebrew 軽量導入に更新
  （SDKフルダウンロード不要）。
- テスト30件全通過。実機LAN・GPU実行は未検証。
- 次: 悠雅のMacで mac_triangle_vulkan.py --check→本実行、
  net_bench 実測共有。

## 2026-12-19 Mac実機初回実行 segfault 修正
- 実機結果: --check成功（libvulkan/glslangValidator Homebrew）、
  本実行で segmentation fault。
- 原因: ctypesで argtypes 未設定のまま Python int の
  VkPhysicalDevice ハンドルを渡し、32bitに切り捨てられていた。
  全エントリポイントに明示シグネチャを設定し、ハンドルは
  c_void_p で包むよう修正。各Vulkan呼び出し前後に [m2rg] ログ
  （flush付き）を追加し、次に落ちても箇所が分かるようにした。
- 併せて PhysicalDeviceMemoryProperties のレイアウト誤りを修正
  （ctypesがheaps配列を8byte整列せず sizeof 520、実際は528で
  ドライバが8byteはみ出して書く状態だった。テストの期待値も
  誤っていたので修正）。portability enumeration拡張は有無を
  確認してから有効化。シェーダpCodeのuint32整列、destroy前の
  waitIdle・NULLガードも追加。
- テスト30件全通過。GPU実行は依然未検証、実機再実行待ち。

## 2026-12-19 Mac実機GPU三角形 成功（Phase 2 達成）
- 悠雅のMacBook Air M2で tools/mac_triangle_vulkan.py 再実行成功。
  physical device: Apple M2、全Vulkan呼び出し正常終了、
  non-black pixels=8192 でソフトウェア参照値と完全一致。
  Apple M2 / MoltenVK（Homebrew libvulkan）でGPU三角形描画を実証。
- Phase 2「Mac GPUで三角形」達成。README / docs/mac-triangle-poc.md /
  docs/dx11-roadmap.md / docs/real-hardware-checklist.md を更新。
- 次フェーズ Phase 2.5 を具体化（dx11-roadmap.md）:
  1) Vulkan実行部の部品化（ctypesラッパを src/m2rg/ へ切り出し、
     VulkanRenderer.execute() 接続、受信バッファ内容で描画）
  2) 受信サーバのレンダラ切替（Null/Software/Vulkan）、
     Present ack はフェンス完了後、失敗時は ERROR で落とさない
  3) Windowsクライアント最小スクリプト（三角形フレーム送信、
     ack・往復時間表示）
  4) 悠雅実機: net_bench 通信実測（Mac serve / Windows client、
     Windows側リンク速度確認含む）→ LAN越し三角形の実機確認
- 未検証: LAN越し描画、テクスチャ/シェーダ転送の実機実行、
  ウィンドウ表示、通信実効値。

## 2026-12-19 通信ベンチ実機結果（Windows→Mac LAN）
- tools/net_bench.py 実測: upload 24.54MiB/s（205.9Mbit/s）、
  RTT 8B p50 482.9us / 1024B p50 579.9us /
  65536B p50 4038.9us・p95 410542.8us（大きなスパイク）、
  triangle 1979.96 frames/s。詳細と評価:
  docs/net-bench-20261219.md。
- 100Mbit/s頭打ちではないためリンクはGbEと判断（Windows側
  100Mbpsネゴシエーション疑いはほぼ否定）。ただしGbE実効としては
  低く、ループバック同一コードで245.8MiB/s出るため律速は経路側
  （アダプタ/ハブ/ケーブル/再送等）の可能性が高い。
- kill criteria（実効200Mbit/s未満）は辛うじて上回ったが余裕なし。
  判定保留、iperf3で生上限を確定して再判定する。
- Phase 2.5 LAN三角形は実施可能。次: Vulkan実行部接続＋LAN三角形、
  並行してiperf3実測とスパイク切り分け。

## 2026-12-19 Phase 2.5 LAN三角形 実装（実機未検証）
- ctypesラッパ部品化: tools/mac_triangle_vulkan.py の構造体/署名/
  ライブラリ探索を src/m2rg/vulkan_ctypes.py へ切り出し、
  render_frame(spec) として一般化（受信頂点/インデックスバッファ
  内容・clear色・viewport・Draw/DrawIndexed対応、フェンス待ち後に
  画素返却）。ツールは薄いラッパ化（実機成功時の挙動・出力維持）。
- VulkanRenderer.execute() 接続: 検証済みバッチから frame spec を
  組み立て実GPU実行、PNG保存・non-clear画素数。executor注入で
  テスト可能。テクスチャ/シェーダ実行はPhase 3。
- 受信サーバ: RenderError は ERROR 返却でセッション維持、
  Present ack は GPU完了後。レンダラ切替 null/software/vulkan
  （src/m2rg/renderers.py、net_bench serve --renderer、接続ごとに
  新規レンダラ生成）。
- tools/lan_triangle.py: Mac serve（既定vulkan、PNG+画素数表示）/
  Windows client（三角形送信、ack往復ms表示、標準ライブラリのみ）。
  Client.draw_one() 追加。
- 検証: テスト36件全通過（30→36、偽executorで受信バッファ使用・
  indexed・RenderError生存・loopback LAN三角形 software経路
  8192px）。CLI実地確認も software経路で8192px。Python3.9文法確認。
  Codex不使用。
- 未検証: Vulkan受信経路の実機実行（悠雅のMac/Windowsで
  docs/real-hardware-checklist.md §5）。iperf3実測も引き続き未実施。

## 2026-12-19 Phase 2.5 LAN三角形 実機成功＋永続化最適化
- 実機成功: Windows client→LAN→Mac VulkanRenderer、3フレーム
  ack 198.12 / 131.17 / 129.86ms（setup送信済み、8192px経路）。
  Windows→LAN→Mac GPU実行→ack の全経路が実証された。Phase 2.5達成。
- ack約130msの要因分析: 通信RTTは約0.5ms・三角形バッチ約2000/s
  （net_bench）なので通信律速ではない。毎フレーム払っていた固定費:
  1) glslangValidator subprocess×2（シェーダ再コンパイル）
  2) vkCreateInstance/Device＋拡張列挙
  3) shader module/pipeline/renderpass/framebuffer/command pool生成
  4) image+readback buffer確保
  5) PNG encode+write（execute内、さらにon_presentで二重保存）
  2フレーム目以降もほぼ同額（131/130ms）なのが固定費支配の証拠。
  フェンス待ち自体（三角形1枚のGPU実行）は支配的でない見込み。
- 最適化実装（実機未検証）: VulkanContext永続化
  （instance/device/queue/pool/cmd/fence保持、target/pipeline/
  shader moduleキャッシュ、頂点/インデックスバッファのみ毎フレーム
  生成→破棄）。VulkanRendererがセッション中保持しcloseで解放
  （server終了時にclose）。PNGは初回フレーム＋close時のみ保存、
  on_present二重保存を解消。フレーム毎に内訳ms
  （setup_cache/upload/record/submit_fence/readback）をMac側表示。
- テスト39件全通過（36→39）。Python3.9文法確認。Codex不使用。
- 次: 実機再実行でack短縮確認（目標: 2フレーム目以降10ms未満、
  内訳で残律速特定）。並行してiperf3生上限。Phase 3は
  テクスチャ/シェーダ実行接続→自作3Dベンチ→表示ウィンドウ。

## 2026-12-19 永続化再実測＋残り約9ms対策＋Phase 3実装
- 実機再実測（Windows client --frames 10 → Mac VulkanRenderer）:
  frame1 ack 182.06ms、frame2以降 9.51〜10.16ms（安定）。
  Mac側 frame timings 合計約0.7ms/frame（submit_fence約0.5ms、
  他は各0.1ms未満）。non-clear 8192px全フレーム、frames=10完走。
- 評価: 永続化で定常ack 130ms→約10ms（目標10ms未満にほぼ到達）。
  ただしMac GPU区間合計約0.7msに対しack約10msで、約9msが
  未計測区間に残る。通信RTT約0.5msでは説明できない。
- 切り分け（コード監査）: PNG保存は既に初回+closeのみで主因でない。
  TCP_NODELAYは両端有効。残る容疑:
  1) vk呼び出し毎の `[m2rg]` ログ約50行/frame（flush付きprint）。
     ack送信前の区間（record/submit）にも含まれるが、timings計測
     区間内のprintは区間値に乗るはずで、計測外の
     decode/検証/ack送信前後にも分散する。
  2) on_present の non_clear_pixels() 全画素Python走査（256x256=
     65536px）+printが毎フレーム。ack送信後だが次フレーム処理前に
     実行されるため次ackを押し上げる。数ms級の最有力候補。
  3) TCP遅延ACK/Nagle相互作用: NODELAY有効・往復型で未ACKデータが
     残りにくい形のため主因としては弱いが排除はできない。
  4) Windows側フレーム毎print、スケジューラ粒度。
- 対策実装（実機未検証）: vkログを既定OFF（M2RG_VK_VERBOSE=1で
  従来表示）、on_present検証printは初回フレームのみ、
  TCP_QUICKACKを対応環境で best-effort 有効化（macOS/Windowsの
  Pythonには定数が無く実質no-op。Linux経路のみ）。次回実機で
  ackが約1〜2ms級に落ちるかで1)+2)が主因か確定する。落ちなければ
  遅延ACK/スケジューラ系として区間計測（受信→ack送信のMac側
  タイムスタンプ）を足す。
- Phase 3実装（ソフトウェア経路で検証済み、GPU実行は実機未検証）:
  - プロトコル: CreateGraphicsPipeline（頂点/フラグメント別
    SPIR-V、flags: TEXTURED/UNIFORM_MVP）、BindTexture、
    BindUniformBuffer追加。機能ビット TEXTURED_PIPELINE/
    UNIFORM_BUFFER。検証強化（SPIR-Vマジック、バインド必須、
    uniform 64B以上）。
  - Vulkan実行: テクスチャimage/sampler/descriptor set、
    staging転送+バリア、テクスチャキャッシュ（ハッシュキー）、
    クライアントSPIR-VをvkCreateShaderModuleへ（ハッシュ
    キャッシュ）、MVP定数バッファ（binding0）+テクスチャ
    （binding1）。GLSLフォールバック対も用意。
  - SPIR-Vデモシェーダを手組みアセンブラで生成
    （src/m2rg/spirv_demo.py、Windows側glslang不要）。
  - SoftwareRenderer: テクスチャサンプリング（nearest/clamp、
    BGRA対応）+MVP変換。参照実装として画素検証可能。
  - client: setup_phase3/draw_phase3_one（市松テクスチャ四角形、
    MVP回転=カメラ移動代替、UpdateBufferDataで毎フレーム更新）。
    tools/lan_triangle.py client --phase3。
- 検証: テスト43件全通過（39→43）。Python3.9文法確認。Codex不使用。
- 未検証: Phase 3のMac GPU実行（手組みSPIR-VがMoltenVKを通るか、
  テクスチャ画素、回転）、約9ms対策の効果。次回実機手順は
  docs/real-hardware-checklist.md §6。

## 2026-12-19 LAN三角形のack短縮を実機確認・Phase 3初回失敗と修正
- Windows→LAN→Mac VulkanRenderer。vk詳細ログ抑制＋on_presentの
  全画素走査を初回に限定後、ackはframe1 213.82ms、frame2 10.05ms、
  frame3〜10 **1.14〜1.26ms**。Mac側計測合計は約0.4ms/frame。
  定常時の改善を確認。両対策それぞれの寄与は未分離。
- `--phase3` はMacで `session ended: RuntimeError('vkCreateGraphicsPipelines failed: VkResult=-3')`
  （VK_ERROR_INITIALIZATION_FAILED）。ERROR送信前に終了し、Windows側はEOFError。
- 原因候補（優先順、MoltenVKのSPIR-V→MSL変換失敗を最有力と推定）
  1. 手組み命令番号の誤り。行列×ベクトルが142（VectorTimesScalar）、
     テクスチャ参照が98（ImageRead）になっていた。オペランド型と合わず、
     それぞれ145（MatrixTimesVector）と87（ImageSampleImplicitLod）に修正。
  2. MVPブロックの行列配置指定漏れ。Offset 0にColMajor、MatrixStride 16を追加。
  3. 頂点出力の変換互換性。gl_PerVertexブロックのPositionメンバーに
     AccessChain経由で書き込み、変数・メンバー名も追加。単独出力が原因かは未確定。
- VkResult失敗をVulkanErrorに統一。GPU実行例外をRenderErrorに変換し、
  サーバは描画失敗時にERRORを返して継続。検証済みフレームの計数は維持。
  ProtocolErrorは従来通り切断。ack後のコールバック例外はログに記録。
  CLIは通信・プロトコルエラーを1行で表示し非ゼロ終了。
- 未検証: 修正後のM2でのパイプライン生成、市松模様の色・回転、ack、
  実機失敗時のERROR応答。再実行と詳細ログ採取は docs/real-hardware-checklist.md §6。
## 2026-12-19 Phase 3+ 自作ベンチ・表示部品・DXVK 準備

- 実機報告では LAN 三角形の定常 ack は 1.14〜1.26 ms。Phase 3 四角形は
  GPU パイプライン作成に失敗。別作業での修正後に再測する。
- tools/bench3d.py を追加。立方体を CPU で等角投影し、全体を MVP で
  回転。1 draw、毎フレーム定数更新、ack 分布・fps・往復バイト数を表示。
  64×64 の SoftwareRenderer で4個×3フレームの市松色と画像変化を確認。
  SPIR-V 実行、深度テスト、実機性能は未確認。
- src/m2rg/window_presenter.py に RGBA→PPM 変換と Tk プレビューを追加。
  変換のみテスト済み。Mac GUI と受信サーバの結合は未検証。
  起動例・接続案・読み戻しコストは docs/dx11-roadmap.md に追記。
- tools/dxvk_gap_report.py で申告の不足5項目を確認。
  docs/dxvk-fork-plan.md に限定フォーク計画を追加。ビルド・起動は未実施。
- tests/test_phase3plus.py の新規4件は通過。全47件中45件通過、
  既存の localhost 2件は環境のソケット禁止で1件スキップ・1件エラー。
  新規 Python ファイルは 3.9 文法チェック済み。

## 2026-12-19 Phase 3 実機成功（テクスチャ/SPIR-V/MVP）
- 修正後 `--phase3` を実機再実行し成功: Windows client→LAN→Mac
  VulkanRenderer、市松テクスチャ四角形（クライアントSPIR-V +
  MVP定数バッファ回転、毎フレームUpdateBufferData）。
- ack: frame1 312.64ms（パイプライン/テクスチャ初回生成込み）、
  frame2以降 0.99〜1.61ms。Mac側 non-clear pixels=41936
  （256x256の市松四角形。三角形の8192とは別物で正常）、
  frame timings定常合計約0.5ms/frame（submit_fence約0.35ms、
  upload約0.10ms、他各0.02ms前後）、frames=10完走。
- これで Phase 3 の中核（テクスチャ実行接続、クライアント
  SPIR-V実行、定数バッファ/カメラ代替回転）は実機実証済み。
  手組みSPIR-V命令番号修正（MatrixTimesVector=145、
  ImageSampleImplicitLod=87等）が正しかったことが確定。
- 残り: bench3d実機実測（fps/ack分布）、表示ウィンドウ接続、
  深度テスト、複数drawで異なるバインド切替、リソース破棄の
  GPU側反映、1280x1024相当の評価、iperf3生上限。
- Codex方針: 悠雅指示（2026-12-19）で今はCodexを積極活用する。
  次フェーズを並行レーンで前倒しする。

## 2026-12-19 bench3d実機結果
- `tools/bench3d.py --frames 60 --cubes 100`（市松テクスチャ立方体
  100個、1 DrawIndexed、毎フレームMVP定数更新、256x256）実機:
  ack ms min=0.945 p50=1.108 p95=2.188 max=187.713、
  fps=226.38、protocol bytes/frame~316。
- 評価: maxは初回フレーム（パイプライン/バッファ初回生成）込み。
  定常p50約1.1ms・p95約2.2msで、同期往復律速の懸念はこの規模では
  否定された（60fps予算16.7msに対して大きな余裕）。帯域も
  316B/frame級で問題にならない。残る律速候補は draw call 数増加時
  のコマンド生成/検証、1280x1024化、テクスチャ転送量、表示経路。
- 未検証: 深度テスト（現bench3dはCPU投影+描画順）、複数draw、
  1280x1024、表示ウィンドウ込みのfps。

## 2026-12-19 Codex3レーン前倒し（表示/深度・複数draw/仮想ICD）
悠雅指示でCodex積極活用。3レーン並行（worktree分離）→レビュー→
main統合。テスト51→64件全通過（Muse側再実行確認）。
- 表示ウィンドウ: `serve --window`（Tkメインスレッド、受信は
  ワーカースレッド、PNG保存/初回検証と併存、最新フレームのみ表示、
  256以下は2倍ズーム、ウィンドウを閉じると受信終了）。
  Codex約14.4kトークン。Mac実機未検証。
- 深度+複数draw+リソース管理: PIPELINE_DEPTH（pos3+uv2、
  D32_SFLOAT、LESS、clear 1.0）、draw毎バインド
  （pipeline/頂点/インデックス/テクスチャ/uniform/viewport）、
  descriptor poolをフレーム分確保、テクスチャキャッシュ64件LRU+
  DestroyResourceで明示evict。SoftwareRendererで描画順非依存を
  テスト済み（近赤が両順序で勝つ、期待24576px）。
  `client --depth` 配線済み（順序交互）。Codex約48.7kトークン。
  Vulkan/MoltenVK実機未検証。
- 仮想ICD雛形: icd/m2rg_icd.c/.h（自己完結ABI、列挙/能力照会/
  デバイス生成スタブ、不足5項目は正直に不在申告）、
  tools/icd_manifest.py（ローダーJSON生成+検証）、ctypesプローブ
  テスト（gcc -Wall -Wextra -Werror通過）。Codex約34.2kトークン。
  Windowsビルド/ローダー/DXVKは未検証。
- 次の実機確認: --window表示、--depth（24576px・赤中心）、
  bench3d増量（cubes/frames）、iperf3。手順は
  docs/real-hardware-checklist.md §7。

## 2026-12-19 Mac M2 の Tk 白画面対策
- 実機で serve --renderer vulkan --window のウィンドウが開き、タイトルは
  frame 300まで進み画像サイズも出たが真っ白。ack約1.1ms、PNGとnon-clear pixelsは正常。
- image.get() の照合が通っても Aqua の最終表示は保証できない。原因は未確定。
  darwin は既定で行単位の put()・等倍、root と Label の背景は黒。
  M2RG_TK_SAFE=0 で従来の PPM＋zoom、=1 で他OSでも put()・等倍を強制。
  PPM と拡大後の画素照合は維持し、失敗時はそれぞれ put()、等倍に切り替える。
- Xvfb 実測で 256×256 の put() 経路は約35ms/refresh。ack 送信後に
  フレームを渡し、Tk は最新1枚だけを表示するため、更新時間は ack に影響しない。
- 修正後のMac実機は未検証。通常起動で表示を確認し、失敗時は
  TkVersion、preview、zoom、エラーを含むログを共有する。

## 2026-12-19 Tk見切り・ブラウザ表示を既定化
- put()・等倍・黒背景の修正後もMac実機で真っ白（frame 300、ack約1.1ms、
  system Tk deprecated警告あり）。背景黒すら出ていない可能性があり、
  Tk経路に見切りをつけた。診断ログ（TkVersion/preview）が実機で
  出ていたかは不明。
- 代替はローカルHTTP＋canvas（src/m2rg/browser_presenter.py、標準
  ライブラリのみ、追加インストールなし、127.0.0.1のみbind）。
  最新フレーム1枚だけを保持し、ブラウザが /frame（ヘッダ12B＋RGBA8）を
  約16ms間隔でpollしてImageData描画。ack経路はスナップショット代入のみ。
- serve --window がブラウザ表示（既定、自動でブラウザを開く。開かなければ
  起動時に必ず表示する presenter=browser url=... のURLを手で開く）。
  停止はCtrl+C（タブを閉じても受信は続く）。旧Tkは --window-tk。
- Codex活用（約15.9kトークン）。テスト76件通過（skipは実Tkのみ）。
  Muse側スモーク: software serve --window＋phase3 client 5フレームで
  /frame ヘッダ(5,256,256)、市松3色を確認。Mac実機は未検証。

## 2026-12-19 ブラウザ表示 実機成功
- Mac Chrome（127.0.0.1:47611）に表示確認: 三角形 Frame 10、
  回転市松 Frame 272 / Frame 300。Windows→LAN→Mac GPU描画→
  ブラウザcanvas表示の全経路が実機実証された。表示経路は
  ローカルHTTP＋canvas（TkはMac system Tkで真っ白のため見切り済み）。
- これで Phase 3 残りのうち表示ウィンドウは達成（仮の出口。
  本番はMetalウィンドウ直接描画が本命で、DX11本体とは別部品）。
- 次: 深度テスト実機（--depth、24576px・赤中心）、1280x1024評価、
  仮想ICD拡張（DXVKが呼ぶ関数群）、DXVKフォーク準備、iperf3生上限。

## 2026-12-19 解像度拡大＋仮想ICD拡張（Codex 2レーン並行）
- 解像度: serve --width/--height 個別指定（--size互換維持、指定軸のみ上書き）。
  ブラウザ表示は任意縦横比対応（object-fit: contain）。1280x1024 software経路
  テスト追加（三角形163840px、PNG寸法確認）。実機手順はチェックリスト§8。
  Mac実機1280x1024は未検証。
- 仮想ICD拡張: vkGetDeviceQueue/2、vkDeviceWaitIdle、vkQueueWaitIdle、
  MemoryProperties/2、FormatProperties/2、ImageFormatProperties/2、
  Properties2（descriptor indexing上限2件転記）、QueueFamilyProperties2、
  EnumerateDeviceLayerPropertiesを実装し両ProcAddrに登録。能力表整合:
  4キューファミリ各1キュー、未転記メモリ/形式はゼロ、画像形式は
  VK_ERROR_FORMAT_NOT_SUPPORTED。gcc -Werror通過、直接ABIプローブ通過。
  Windowsビルド/ローダー/DXVK実行は未検証。
- Codex活用: 解像度レーン約22.5kトークン、ICDレーン約25.8kトークン。
  worktree内コミットはgit管理領域read-onlyで不可だったためパッチ適用で統合。
- テスト79件通過（skip 1）。Python 3.9構文確認済み。
- 次の実機: 深度--depth、1280x1024（チェックリスト§8）、ICD Windowsビルド＋
  直接プローブ→VK_DRIVER_FILESローダー確認、iperf3生上限。

## 2026-12-19 深度テスト実機成功＋bench3d再測（1280x1024は未確認）
- 深度テスト（--depth、描画順交互反転）実機成功: ブラウザ表示が
  左青・中心と右が赤・背景黒で、深度が描画順に勝つことを目視確認。
  ack frame1 259.68ms、frame2 11.66ms、frame3〜10 1.13〜1.33ms。
- bench3d再測: cubes=100 frames=60、ack min=0.955 p50=1.060
  p95=1.608 max=193.022（初回生成込み）、fps=224.15、316B/frame。
  ブラウザに立方体100個の表示も確認（Frame 60）。前回（fps226.38、
  p50=1.108）と同水準で再現性あり。
- ただし1280x1024指定が効いていない可能性: Macログの初回
  non-clear=16304（bench立方体の256x256相当の値。1280x1024なら
  桁が違う）、ブラウザ表示も正方形。旧サーバ継続（Ctrl+Cせずに
  旧プロセスがポート保持）か、zip展開漏れで旧コードのまま
  --width/--height が無視された疑い。1280x1024実機評価は未実施扱い。
- 対策: 起動バナーで解像度を大きく表示し、256x256時は警告、
  ブラウザ表示にも解像度を常時表示、PNGログの期待値表記を
  解像度依存に修正（CodexレーンA）。再実機時はバナーの
  1280x1024表示を先に確認してから client を実行する。
- 次フェーズ準備（CodexレーンB）: 仮想ICD Windowsビルド一括
  スクリプト（tools/build_icd.py）、自作DX11テストアプリ雛形
  （dx11_test/）、DXVK入手手順の文書化。Windowsビルド/ローダー/
  DXVK実行は引き続き未検証。
- 追記（同日、1280x1024で再起動後）: depth ack定常1.65〜2.24ms、
  bench3d fps=99.84、ack p50=1.575ms p95=2.122ms。256x256時の
  fps224.15から低下。ack p50自体は1.06→1.575msの増加に留まるため、
  fps低下の主因は毎フレームのreadback（1280x1024x4=約5MiB）と
  ブラウザ表示転送・PNG保存等の表示系と推定（未切り分け）。
  次課題: readback削減。表示用フレームは低頻度化/非同期化し、
  ack経路から外す（本番Metal直接描画ではreadback自体が消える）。
  1280x1024でも60fps予算（16.7ms）には余裕があり、実用上は問題なし。

## 2026-12-19 ICD Windows DLL クロスビルド（実機にコンパイラ無し対応）
- Windows実機で `py tools\build_icd.py` が cl.exe 不在（WinError 2）で失敗。
  こちら側で clang 23 + ld.lld により Windows x64 DLL をクロスコンパイルし
  `build-icd/m2rg_icd.dll`（PE32+ x86-64、14,336 bytes、import DLLなし）と
  `build-icd/m2rg_icd.json`（library_path `.\m2rg_icd.dll`）を生成、zip同梱。
- 方法: `M2RG_FREESTANDING` 定義でCRT依存を排除（固定プール割当＋自前
  memcpy/memset/strcmp/strcpy＋DllMainCRTStartup）。通常ビルドは不変。
  コマンド: `clang --target=x86_64-windows-gnu -std=c11 -O2 -DM2RG_FREESTANDING
  -nostdlib -shared icd/m2rg_icd.c -o build-icd/m2rg_icd.dll -fuse-ld=lld`
- 検証: fileでPE32+確認、objdumpでvk_icd*含むexport確認・import無し確認。
  同じfreestandingコードをLinux .so化して直接ABIプローブ通過。
  テスト86件OK（skip 1）。DLLのWindows実機ロードは未検証。
- バイナリはgit対象外（.gitignoreのbuild-icd/）。zipには含める。
- dx11_test exe化は見送り: windows.h/d3d11.h/d3dcompiler.h/WRLと
  d3d11/d3dcompiler import lib、C++ CRTが必要で、mingwヘッダ無し環境では
  freestanding化が非現実的。実機にMSVC/MinGW導入後 build.bat で。
- 実機手順: zip展開後 `py tests\test_icd_stub.py build-icd\m2rg_icd.dll`
  で直接プローブ。通れば VK_DRIVER_FILES に build-icd\m2rg_icd.json を
  指定してローダー経由列挙（要Vulkanローダー、未検証）。

## 2026-12-19 ICD DLL Windows実機ロード成功
- Windows実機で `py tests\test_icd_stub.py build-icd\m2rg_icd.dll` 実行し
  「ICD direct probe passed」。クロスビルドDLLが実機でロードでき、
  vk_icd* エントリポイント経由の列挙・能力照会が通ることを確認。
- 次段: Vulkanローダー（vulkan-1.dll）経由列挙（VK_DRIVER_FILESで
  仮想ICDを指定）、DXVK接続、ICD→Mac TCP接続。
- DXVK v3.2.1 公式リリース tar.gz（sha256
  18798917339c189a6b310f7f72a52fb85bbffc3b2c947b7934b5d271e522405c）を
  こちらで取得し、x64 d3d11.dll/dxgi.dll＋LICENSE（zlib）を dxvk/ に
  配置してzip同梱（git対象外）。無改変DXVKが仮想ICDをどう扱うか
  （不足5項目で拒否される想定）の実地確認用。フォーク緩和はその後。
- ローダー列挙準備（CodexレーンA、約30.7kトークン）:
  tools/vk_loader_probe.py（vulkan-1.dll探索、VK_DRIVER_FILES設定、
  --plain素列挙、終了コード0/1/2、日本語案内）と
  docs/loader-enumeration.md。Linuxローダー1.3.275で実測し、
  当初ICDが必須entrypoint vkGetPhysicalDeviceSparseImageFormatProperties
  不足で弾かれる（-9）ことを発見。同日sparseスタブ+2版追加・登録、
  vk_icdGetPhysicalDeviceProcAddr実装、インターフェース版5対応を実施し、
  Linuxローダー経由で Apple M2 (M2RG stub) 列挙成功を確認。
  Windows実機のローダー有無・列挙は未検証。ローダー不在時の入手先は
  LunarG SDK同梱VulkanRT（Runtime単体配布は終了）。
- ICD→Mac TCP接続（CodexレーンB）: M2RG_MAC_HOST設定時のみ
  vkCreateInstanceで接続しHELLO/HELLO_ACK検証、失敗しても生成成功。
  Windows freestandingはPEB経由kernel32解決+ws2_32動的ロード。
  実サーバ相手のHELLO_ACK/SHUTDOWNをテストで確認。docs/icd-tcp.md。
  Windows実機でのPEB解決・HELLO_ACKは未検証。
- DXVKフォーク緩和パッチ作成: dxvk-patches/0001（v3.2.1
  83247ae、不足5項目を必須→任意）。下流のnullDescriptor/
  depthClipEnable前提箇所を特定済み。DLLビルドはMinGW無く未実施。
- DLL再クロスビルド済み（25,600 bytes、PE32+、import無し、
  vk_icd* 3件export）。テスト101件OK（skip 1）。
- 次の実機: (1) py tools\vk_loader_probe.py（ローダー有無と列挙）
  (2) Mac受信サーバ起動+set M2RG_MAC_HOST=192.168.1.10 で
  直接プローブしHELLO_ACK行確認。

## 2026-12-19 Windowsローダー列挙 実機成功
- Windows実機で `py tools\vk_loader_probe.py` 実行し成功。
  ローダー: C:\Windows\System32\vulkan-1.dll、バージョン 1.3.204。
  物理デバイス1件: `Apple M2 (M2RG stub)` apiVersion=1.4.357
  driverVersion=0 vendorID=0x0000 deviceID=0x0000 deviceType=other。
  `LOADER ENUMERATION PASSED` 表示。Quadro 600世代でもローダー自体は
  導入済みで、VK_DRIVER_FILES/VK_ICD_FILENAMES指定で仮想ICDが
  ローダー経由で認識されることを実機確認。
- 次段: ICD→Mac HELLO実機確認（M2RG_MAC_HOST設定+Mac受信サーバ）、
  DXVKが仮想ICDに対してデバイス作成まで進むための関数群拡充、
  コマンドバッファ記録の転送設計、readback削減。
- ICD→Mac HELLO実機成功（2026-12-19）: M2RG_MAC_HOST設定+Mac受信
  サーバ起動状態で直接プローブ実行し、stderrに
  `[m2rg-icd] HELLO_ACK host=192.168.1.10:47610 version=1
  max_payload=1048576 features=0x3f`、続けて ICD direct probe passed。
  Windows freestanding DLL（PEB経由kernel32解決+ws2_32動的ロード）から
  LAN経由でMac受信サーバへTCP接続しプロトコルHELLOが通ることを実機確認。
  仮想ICD→Mac転送経路の入口が実機で繋がった。

## 2026-12-19 ICD拡充＋readback削減（Codex2レーン統合）
- レーンA ICD拡充: DXVKデバイス作成〜初期化に必要な関数群を実装
  （メモリ/バッファ/イメージ/記述子/パイプライン/同期/仮想WSI、
  ハンドル固定プール+世代管理、コマンドバッファ記録80 opcode・
  各32KiB、転送設計 docs/cmdbuf-recording.md）。実測limits106項目等
  転記。DLL再クロスビルド 115,200 bytes・294 exports・import無し。
  Linuxローダー経由 device生成・空submit成功。描画は記録のみで
  未実行、Windows実機・DXVK初期化は未検証。
- レーンB readback削減: 表示readbackを60Hz間引き、表示なし時は
  中間readback完全スキップ、ackはGPU完了で返却。ブラウザETag/304。
  最終フレームはclose時flush再レンダリング。実機未検証。
- 統合後テスト120件OK（skip 1、実Tkのみ）。
- 次の実機: (1) 新DLLでローダー列挙+直接プローブ再確認
  (2) 1280x1024 bench3d再測でreadback削減効果確認
  (3) DXVK同梱DLL+仮想ICDで自作DX11アプリ初期化ログ確認。

## 2026-12-19 拡充ICD列挙＋bench3d再測（実機）
- 新DLL（拡充ICD）でもWindowsローダー列挙成功:
  `Apple M2 (M2RG stub)` apiVersion=1.4.357 driverVersion=10402
  vendorID=0x106b deviceID=0x1b020208 deviceType=integrated、
  `LOADER ENUMERATION PASSED`。実測値申告への移行が実機で確認できた。
- bench3d 1280x1024（cubes=100 frames=60）複数回:
  fps92.97〜100.82、ack p50約1.63〜1.66ms、p95約1.96〜2.27ms。
  readback削減前の99.84fpsと同水準で、削減効果は未確認。
  Mac側サーバが旧コード継続だった可能性があり、次回はMac側で
  zip再展開＋サーバ再起動（バナー確認）を明記して再測する。

## 2026-12-19 VK_SUBMIT転送＋実描画接続（Codex2レーン統合）
- レーンA（約75.9kトークン）ICD側: 記録時に19 opcodeをフィールド単位で
  符号化（ポインタ/パディング除外）、シェーダSPIR-V保持（32モジュール×
  1MiB上限）、パイプライン情報（頂点/断片シェーダ、stride、flags=0）、
  バッファ内容をsubmit時にsetup転送（BUFFER_UPLOAD分割＋COMMAND_BATCH）、
  VK_SUBMIT（type12）送信＋PRESENT/ERROR待ち。features提示0x7f。
  DLL再クロスビルド 129,024 bytes・294 exports・import無し。
- レーンB（約37.0kトークン）Mac側: protocol Type.VK_SUBMIT=12、
  VK_COMMANDS=64、vk_commands.py（19 opcode復号・厳密長検証・変換）、
  serverが複数パスを順次実行しPRESENT返却、未対応opcodeはskip+ログ、
  tools/vk_submit_demo.py、記述子不要三角形SPIR-V追加。
- 統合後テスト129件OK（skip1、実Tkのみ）、Python3.9構文確認。
  ICD(.so)→実受信サーバ（software）通し確認: HELLO_ACK features=0x7f、
  VK_SUBMIT bytes=124 PRESENT frame=1、non-clear 8192px。
  これは正式テスト EndToEndTest として追加済み。
- 未検証: Windows実機でのVK_SUBMIT、Mac GPU（vulkan）実行、
  DXVK初期化到達（不足5項目で拒否される想定。フォークDLLは
  MinGW無く未ビルド）、テクスチャ/記述子経由の実描画、
  パイプラインflags導出（textured/uniform/depth）。
- 次の実機: (1) Mac再展開+再起動（§9厳守）後、Windowsから
  vk_submit_demoで三角形表示確認 (2) ICD直接プローブで
  features=0x7f確認 (3) DXVK同梱DLL+仮想ICDで初期化ログ確認。

## 2026-12-19 LAN再測（Windows → Mac）

- Mac側アダプターが5Gbpsでリンク後、[net_bench再測](docs/net-bench-20261219.md)
  でupload 112.66 MiB/s（945.0 Mbit/s）。前回205.9 Mbit/sの約4.6倍。
  64KiB RTT p95は410542.8 → 2036.1µsで前回のスパイクは再現せず。
  triangleは2057.45 frames/s（NullRenderer）。
- Phase 1 / 2.5の通信判定は保留解除。実プロトコル込みで200 Mbit/sを
  明確に超えたため、iperf3によるTCP帯域・再送数の確認は任意（未実施）。
- GbE実効上限付近のためWindows側または経路に1Gbps級の制約を推定。
  律速箇所と前回の不調原因は未特定。ユーザーからMac側アダプターの
  不調申告あり。長期安定性は未検証で、再発時は両端のリンク速度を確認し再測する。

## 2026-12-19 VK_SUBMIT Windows実機成功（Mac GPU実描画）
- Windows実機で `py tools\vk_submit_demo.py 192.168.1.10` 実行し
  `Frame 1 presented in 258.18 ms`。Mac側は受信サーバ
  `--renderer vulkan --width 1280 --height 1024 --window` で、
  ブラウザ表示（Frame 1 1280x1024）にオレンジ三角形を目視確認。
- これで VK_SUBMIT（type12、19 opcodeフィールド単位符号化）経路が
  Windows→LAN→Mac VulkanRenderer（MoltenVK/M2実GPU）→ブラウザ表示
  まで実機で通った。258.18msは初回フレーム（パイプライン生成・
  readback・表示込み）であり定常値ではない。
- 未検証のまま: 仮想ICD DLL経由のVK_SUBMIT実機（プローブはsubmit
  しない）、DXVK初期化到達（不足5項目で拒否される想定。フォーク
  DLLはMinGW無く未ビルド）、テクスチャ/記述子経由の実描画、
  パイプラインflags導出（textured/uniform/depth、現状flags=0）。
- 次フェーズ: (1) DXVKフォークDLLビルド手段の確保（MinGWクロス等）
  と初期化到達 (2) テクスチャ/記述子経由実描画 (3) パイプライン
  flags導出。Codex積極活用（悠雅指示）で並行前倒しする。

## 2026-12-19 テクスチャ/記述子経路＋DXVKフォークDLLビルド成功
- Codex上限到達のため以後Codex使用禁止、Claudeのみで実施
  （agyも不使用）。
- レーンA テクスチャ/記述子＋flags導出: ICDがdescriptor
  layout/pool/set/update、image/view/sampler、renderpass depthを保持。
  flags導出: set0 binding0 uniform→UNIFORM_MVP、binding1
  combined/sampled→TEXTURED、depth attachment→DEPTH（stride不足時は
  該当flagを落として劣化描画）。submit時setup転送: 新opcode
  DefineDescriptorSet(22)/BindUniformBufferRange(23)、
  CopyBufferToImage(wire20)追跡でstaging→テクスチャ転送
  （RGBA8/BGRA8、base mip・先頭layerのみ）。Mac側translateが
  BindDescriptorSets→BindTexture/BindUniformBufferRangeへ変換
  （dynamic offset対応）。ICD .so→software受信サーバ通しで
  テクスチャ三角形の画素確認済み。DLL再クロスビルド
  137,728 bytes・PE32+・import無し・export 294件。
  Windows/Mac実機でのdescriptor経由描画は未検証。
  制限: sampler未転送（nearest/clamp固定）、SRGBはUNORM転送、
  圧縮format/push descriptor未対応、render target再利用テクスチャ
  内容は未追跡。
- レーンB DXVKフォークDLLクロスビルド成功: llvm-mingw 20261215＋
  glslang 16.7.0（公式取得、sha256記録）＋Meson/Ninja（PyPI venv）で
  DXVK v3.2.1（83247ae、submodule込み）に緩和パッチ0001を適用し
  releaseビルド成功（約8分、265ターゲット）。
  dxvk-fork/artifacts/d3d11.dll 8,286,208 bytes /
  dxgi.dll 5,632,000 bytes、PE32+ x86-64、LICENSE同梱、
  無改変公式DLL（dxvk/）と分離。再現スクリプト
  tools/build_dxvk_fork.py（--dry-run確認済み）。
  フォークDLLのWindows実機ロード・デバイス作成到達は未検証。
- テスト136件OK（skip1、実Tkのみ）。Python3.9構文確認。
- 次の実機: (1) 無改変DXVK＋仮想ICDで拒否ログ取得
  (2) フォークDLLに差し替えて同一条件で初期化到達比較
  (3) descriptor使用アプリでテクスチャ描画確認。
  手順は docs/real-hardware-checklist.md §10、
  docs/dxvk-fork-plan.md。zipにはbuild-icd/とdxvk/と
  dxvk-fork/artifacts/を含めること。

## 2026-12-20 仮想ICD網羅拡充（lane-icd、DX11/DX12共通レーンB）
- DXVK 3.2.1 ソース監査（Codex、docs/icd-coverage.md）: 初期化〜swapchain の
  呼び出し順と ENTRY 対応、pNext チェーン、頻出 vkCmd を照合。宣言済み
  maintenance5 の vkGetDeviceImageSubresourceLayoutKHR 欠落を発見し実装。
- pNext 拡充: Features2 単独拡張構造体（descriptor indexing / timeline /
  buffer device address / scalar block / dynamic rendering / synchronization2 等、
  集約値と同一）、Properties2（Vulkan12 driverID=MoltenVK 等実測値・descriptor
  上限、Vulkan13 subgroup32・inline uniform 保守下限・maxBufferSize 8GiB、
  maintenance5/6、descriptor indexing / timeline / inline uniform / subgroup /
  maintenance4 単独構造体、既知ノードはゼロ初期化）。queue timestampValidBits、
  memory budget、format 分類（sRGB storage不可・整数 filter/blend不可・BC・
  depth/stencil、color の filter linear 欠落修正）、ImageFormatProperties の
  usage 検査、surface 形式6種・present mode 4種・storage usage・present系
  caps ゼロ回答。実測申告（icd_capabilities.json）と矛盾なし、未実測値は
  保守値/ゼロで明記。barycentric feature は未実測のため false のまま。
- 入口追加: physical device groups、tool properties、external fence/buffer、
  present rectangles、trim command pool、sampler YCbCr conversion、private data、
  opaque capture address、device group present、swapchain status/release、
  DispatchBase、SetDeviceMask、push descriptor 一式、depth clip enable、
  extended dynamic state 3 setter 群。未宣言の任意拡張関数は意図的に不在。
- wire opcode 20→48: PipelineBarrier2、Copy*2 系、PushConstants2（v1化）、
  ClearAttachments/ClearDepthStencil、Copy/Blit/ResolveImage、indirect 系、
  動的状態汎用記録、query 系、ExecuteCommands 件数、NextSubpass、
  Begin/EndRenderPass2（v1化）等。未知 opcode は全体エラーから skip+ログへ変更
  （切り詰めはエラー維持）。受信側未実行分は skip+件数ログ。
- DLL再クロスビルド 169,472 bytes・PE32+・import無し・export 350名。
  Linuxローダー1.3.275経由で列挙→DXVK形式チェーン照会→device作成→
  記録→空submit→fence待ちを確認。wine無しのためDXVKフォークDLLの
  Linuxロード検証は不可。テスト147件OK（skip1）。
- 未検証: Windows実機でのDXVK初期化（フォークDLLロード・device作成・
  swapchain作成）、descriptor経由描画、実表示。次は実機A/Bログ取得。
## 2026-12-20 レーンC: KosmicKrisp評価＋Mac側レンダラ拡充＋手順書＋zip生成
- KosmicKrisp調査（docs/kosmickrisp-eval.md）: SDK 1.4.370
  （2026-12-15）でgeometry shader対応が明記され、M3 Pro/macOS
  27.2.1実測レポートでは不足5項目（geometryShader/
  shaderCullDistance/robustBufferAccess2/nullDescriptor/
  depth_clip_enable）全てTrue/有り、logicOpもTrue、
  UpdateAfterBind上限1,048,576。ただし前提はApple Silicon+
  macOS 26以上（Metal 4）で、M2/macOS 26での露出は未検証。
  transform feedback/mesh shader/descriptor bufferは無し。
  maxPushConstantsSize=256（DXVK要件ちょうど）。導入はSDKを
  ホーム配下に並置しVK_DRIVER_FILESでICD明示選択、既存Homebrew
  MoltenVKは壊さない手順を文書化。実機測定待ち。
- Mac側レンダラ拡充（docs/mac-renderer-formats.md）:
  texture_formats.py新設（BC1-7/sRGB/R8のformat_code・VkFormat
  対応・uploadサイズ）。softwareはBC1-5デコード、stencil
  （SetStencilState opcode24）、MSAA4（2x2 supersampling+resolve）、
  MRT副アタッチメントclear劣化。VulkanはBC/sRGBパススルー、
  D32S8 stencil、MSAA resolve attachment、MRT renderpass、
  textureCompressionBC等のfeature有効化（申告時のみ）、
  M2RG_VK_DEVICE_INDEX。未知format/mip>1/BC6H・BC7(software)は
  セッションを落とさず劣化+degraded記録に変更。
  Vulkan新規経路は全て実機未検証。
- 手順書: real-hardware-checklist.md §11 DXVK初期化A/B
  （stock vs fork）、§12 DX12（VKD3Dフォーク）初期化テストを
  機械別・シェル明記・絶対パス・成功判定・ログ共有・DLL削除まで
  追加。IPは実測192.168.1.10。
- tools/make_zip.py新設: build-icd/dxvk/dxvk-fork/artifacts/
  vkd3d-fork/artifacts（あれば）同梱、forkソース/build除外、
  内容一覧検証付き。/tmp出力で生成確認済み（実アーティファクト
  込み83ファイル、検証OK、vkd3d artifacts無しはwarning）。
## 2026-12-20 レーンE: nullDescriptor代替＋DX12コマンド経路監査/実装
- nullDescriptor代替: ICD descriptor update（Update/WithTemplate/
  Copy経由）でnull書き込み（pImageInfo/pBufferInfo/pTexelBufferView
  がNULL、imageView/buffer/bufferViewがVK_NULL_HANDLE、解決不能
  ハンドル）を予約ダミー（1x1マゼンタテクスチャ/256Bゼロバッファ、
  commands.py NULL_*_HANDLE）へ差し替え、接続ごとに一度Macへ転送。
  Mac側もresource 0・未バインド参照をマゼンタ/ゼロへ劣化し
  フレームを落とさない（従来はtextured/uniform未バインドで
  ProtocolError）。転送不能descriptor entry（BC等）は
  DefineDescriptorSetから除外して劣化（従来はsubmit全体失敗）。
  拡張表には触れていない（レーンD並行）。
- DX12コマンド経路監査（agy実施、docs/dx12-command-path-audit.md）:
  wire 48 opcodeは記録面ではほぼ揃うが、受信側実行はgraphics
  set0 binding0/1固定レイアウトが上限。compute dispatchは
  全5層断絶で全面不可（ICD compute PSO破棄、setup/translate
  skip、受信側compute/storage/永続GPUリソース無し）。
- 実装追加: 転送実行（CopyBuffer(2)/Fill/Update/ClearColorImage/
  CopyImage(2)/CopyImageToBuffer(2)、パス外バッチ・submit順・
  部分/mip/strideはskip、barrier/eventはno-op明示）、push
  constants 256B（Mac Vulkan layout range常設+vkCmdPushConstants、
  software無視）、instance_count/first_instance・VB/IB offset、
  Draw(Indexed)Indirect(Count)受信側展開（M2 drawIndirectCount=
  False）。commands.py opcode 26-33追加、Draw/Bind系フィールド
  拡張（内部プロトコル、送受信同梱前提）。
- テスト184件OK（skip1、165→184。null描画software＋ICD通し
  マゼンタ/ゼロ確認含む）。DLL再クロスビルド171,520 bytes・
  PE32+・import無し・export 353名（build-icd/、gitignore対象）。
- 未検証: Windows実機VKD3D/DXVK経由のnull書き込み、Mac GPU
  （MoltenVK/KosmicKrisp）でのpush constants・転送・ダミー描画、
  MoltenVK自体のnull書き込み挙動（設計上渡らない）。

## 2026-12-20 DX12まで自律開発（悠雅指示: 今日中にDX12まで、通知なし）
- レーンA: VKD3D-Proton v3.2取得・要件判定・緩和パッチ・フォークDLL
  クロスビルド成功（d3d12.dll/d3d12core.dll、docs/vkd3d-requirements.md）。
  硬い必須不足は4件のみ、UAB上限1,000,000は最低値を満たす。
  申告FLは11_0止まり、FL12必須タイトルは無理（従来判定維持）。
- レーンB: ICD網羅拡充（pNext応答、入口348、wire opcode48）。
- レーンC: KosmicKrisp評価（不足5項目が埋まる見込み、ただし
  macOS26+前提・M2未検証）、Mac側BC/sRGB/stencil/MSAA/MRT、
  手順書§11/§12、tools/make_zip.py。
- レーンD: ICD拡張申告6→127種（実測転記、盛りなし）、入口405。
- レーンE: nullDescriptor代替（ダミーリソース差し替え）実装、
  DX12コマンド経路監査、転送系・push constants・indirect実行。
  compute dispatchは全面不可（構造拡張が必要）と判定。
- 統合後テスト189件OK（skip1）。ICD DLL再クロスビルド
  230,912 bytes PE32+ import無し。
- 未検証: Windows実機でのDXVK/VKD3Dフォーク初期化到達、
  KosmicKrisp M2実測、Mac GPUでの新規経路全般。
  次手は実機A/B（checklist §11 DX11、§12 DX12）。

## 2026-12-20 Assetto Corsa実機DXVKログと修正
- 実機: acs.exe、DXVK 3.2.1フォーク、Enabled instance extensions
  がVK_KHR_win32_surfaceのみでDxvkInstance::createInstance失敗。
  DXVKはローダーが報告した既知拡張だけ有効化する（win32は無条件）
  ため、これはVK_DRIVER_FILESがランチャー経由のacs.exeに届かず
  Quadro 600ドライバへ落ちた形。ICD自体の申告不足ではない。
- 対策1: tools/launch_dxvk_game.bat追加。ランチャーを環境変数
  付きで起動し子プロセスへ継承させる。checklist §11.2に明記。
- 対策2: ICD instance拡張申告を4→12種に拡充（DXVK/VKD3Dが探す
  surface_maintenance1 KHR/EXT、swapchain_colorspace、
  get_physical_device_properties2、external_*_capabilities等）。
  未知のinstance拡張はvkCreateInstanceで落とさず無視する寛容化。
- テスト189件OK（skip1）。DLL再クロスビルド232,448 bytes PE32+。
- 未検証: 実機でICD経由のDXVK初期化到達（次回ログ待ち）。

## 2026-12-20 bat経由でも同じ失敗→真因確定
- 実機: launch_dxvk_game.bat経由でもacs_dxgi.logは
  VK_KHR_win32_surfaceのみでinstance作成失敗（ロード時間だけ
  伸びた）。環境変数の継承問題ではなかった。
- 真因: 実機ローダー1.3.204はVK_DRIVER_FILES未対応
  （対応はローダー1.3.207以降、LunarG LoaderInterfaceArchitecture
  で確認）。bat初版はVK_DRIVER_FILESのみ設定で黙って無視され
  Quadro 600へフォールバック。vk_loader_probe.py成功は旧名
  VK_ICD_FILENAMESも設定していたため。
- 修正: batでVK_DRIVER_FILESとVK_ICD_FILENAMES両方設定、
  VK_LOADER_DEBUG=all、出力はゲームフォルダm2rg_launch.logへ。
  dxvk-fork-plan/dx11_test READMEの手動手順も両設定に統一。
  checklist §11.2に罠を明記。
- 未検証: 修正batでの実機DXVK初期化到達（次回ログ待ち）。

## 2026-12-20 完成形ラウンド（実機未検証）
- ワンクリック: tools/START-Windows.bat（AC自動検出・DLL自動配置/復元・両env・ログ自動収集 m2rg-log.txt）、tools/START-Mac.command（バナー・IP表示・サーバ+ブラウザ）。バージョン付きzip（VERSION.txt/MANIFEST.json、直下ランチャー、二重フォルダ検出）。
- compute dispatch＋複数descriptor set（最大8set）構造拡張、wire opcode 34-39、Mac側MoltenVK実行経路・劣化保証。
- 初期化監査 docs/init-reachability-audit.md、P0修正: DXVKインラインSPIR-V保持、vkGetDeviceImageSparseMemoryRequirementsコア名alias。
- Mac表示: /status、present/display fps分離、切断・停滞表示、再接続。
- テスト215件OK（skip1）。全項目実機未検証。FL11_0止まり、push descriptor未対応、shader_pool32上限等の制限あり。

## 2026-12-20 START-Windows.bat 実機: ICD未到達の切り分け修正
- 症状: 両環境変数設定済みでも acs_dxgi.log は VK_KHR_win32_surface のみ、instance作成失敗、m2rg_launch.log 空、AC は getDisplayModeDesc で crash。probe では列挙成功済みのため、ICD自体より「acs.exe に環境が届いていない/loaderがmanifestを読めていない」が本命。
- 候補: (1) Steamworks が Steam 経由で再起動し環境変数を剥がす (2) manifest の相対 library_path 解決差 (3) GUI子プロセスで loader debug の stderr が継承されず空ログ。
- 対策（実機未検証）: steam_appid.txt(244210) 配置で再起動抑止、ICD DLL+絶対パスmanifestをゲームフォルダへ配置、起動前に同一環境で vk_loader_probe を実行し m2rg_probe.log を同梱。probe成功+acs失敗なら Steam/継承側、probe失敗なら loader/manifest側と即断できる。終了後すべて自動削除。
