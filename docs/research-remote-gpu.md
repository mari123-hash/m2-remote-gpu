# 既存 Remote GPU / API Remoting 技術 広域調査

調査日: 2026-12-19
対象: Windows 旧型 PC でゲームを実行し、GPU 処理を MacBook Air M2 に担当させる「M2 Remote GPU」

> 表記ルール: ****= 公式ドキュメント/リポジトリで確認、****= 計算・一般論からの見積もり、****= 実機・一次資料で確認できていないもの。検索エンジン結果が SNS 偏重だったため、可能な限り公式ページを直接取得して確認した。取得に失敗した項目はその旨明記する。

## 結論サマリ

- 「Vulkan コマンドをシリアライズして別マシン/別プロセスの GPU で実行する」成熟した OSS 実装は存在する。代表は **Venus（Mesa + virglrenderer）** と **gfxstream（Google）**。ただし両者とも主用途は **VM ゲスト→ホスト**（同一マシン内、共有メモリ前提）であり、「Windows 実機 → ネットワーク → macOS/Metal」という本プロジェクトの形そのものではない。
- macOS 側で Vulkan を受ける口はある。**MoltenVK**（Vulkan→Metal、Apache-2.0。ただし 2026 年時点で Khronos は非推奨とし、Apple Silicon では **KosmicKrisp**（Mesa、Metal 4 上、macOS 26+）を推奨）。つまり「Mac 側サーバは Vulkan API で受けて Metal に落とす」構成は既存部品で組める見込み。
- 自作が必須なのは主に **Windows 側クライアント**（ゲームの D3D/OpenGL/Vulkan 呼び出しを捕捉して送る層。DXVK 等の変換を挟むか否か含む）、**ネットワーク越し前提の同期・メモリモデル**（Venus/gfxstream は共有メモリ/同一ホスト前提の部分が大きく、そのままでは使えない）、**フレームバッファ返送と表示**（Windows 側モニタに出す場合）。
- 「vkovernet」という名前の GitHub リポジトリは検索で 0 件だった（2026-12-19 時点）。同名の著名プロジェクトは確認できず、存在しないか、別名/非公開の可能性が高い。
- 帯域は、コマンド転送は通常数十〜数百 Mbit/s 級で GbE/USB3 直結に収まる見込みだが、**無圧縮フレームバッファ返送（1280×1024 RGBA8 60fps = 約 2.52 Gbit/s）が支配的**で、GbE では足りない。圧縮（動画コーデック/差分/色空間変換）か、Mac 側表示、USB 3.x 直結のいずれかが必須。

---

## 1. gfxstream（Google）

- Graphics Streaming Kit（旧称 Vulkan Cereal）。「描画 API をある場所から別の場所へストリーミングするコードジェネレータとライブラリ群」で、用途として VM ゲスト→ホスト、プロセス間 IPC、**ネットワークソケット経由で別コンピュータへ**、の 3 つを公式 README が明記している。Apache-2.0。
- 出典: https://github.com/google/gfxstream
- Android Emulator / Cuttlefish / Goldfish の仮想 GPU 基盤として長年実運用されており、GLES と Vulkan の両方のコード生成（apigen / Vulkan codegen）を持つ。成熟度は本調査対象中で最高クラス。
- 本プロジェクトへの適合: コードジェネレータとシリアライズ形式は参考・流用価値が高いが、ゲスト側は Android/Linux 前提、ホスト側は Linux/Windows ビルドが中心で、macOS ホスト + Windows 実機クライアントという形は想定外。丸ごと採用より「設計と生成コードの参照」が現実的。macOS でのビルド可否は今回未確認。

## 2. Venus / VirGL（virglrenderer、Mesa）

- Venus は Virtio-GPU 上の **Vulkan コマンドシリアライゼーション用プロトコル**。プロトコル定義とコード生成は venus-protocol、レンダラ（vkr）は virglrenderer にある。ゲスト側ドライバは Mesa の Venus ドライバ。
- 出典: https://docs.mesa3d.org/drivers/venus.html
- レンダラ要件は Linux/Android プラットフォーム + Vulkan 1.1 + `VK_KHR_external_memory_fd` 等。`vkMapMemory`（host-visible メモリ）については仕様違反の実装依存挙動に頼っており、全ドライバで動く保証はないと公式が明記。テスト済みは ANV/RADV/NVIDIA プロプライエタリ 570.86+/Turnip/PanVK/Lavapipe 等。
- vtest サーバを使えば VM なしでソケット越しに Venus を試せる（`virgl_test_server --venus` + `VN_DEBUG=vtest`）。これは「ネットワーク越し Vulkan 転送」の最小実験として直接使える。
- VirGL（OpenGL/Gallium 系）は QEMU VM 内の仮想 3D GPU で、ホスト側は OpenGL で実装。Windows ゲスト/Direct3D ドライバは将来スコープ扱いのまま。
- 出典: https://docs.mesa3d.org/drivers/virgl.html
- 本プロジェクトへの適合: Venus のプロトコル/コード生成は「Vulkan を線の向こうへ送る」問題の最も完成された公開解だが、(a) ゲストは Linux + virtio-gpu 前提、(b) host-visible メモリは共有メモリ（dma-buf/KVM）前提で、真のネットワーク越しではメモリマッピングが成立しない、(c) レンダラは Linux/Android 前提で macOS/Metal 非対応。したがって「プロトコル設計の参照 + vtest での概念実証」には最適だが、そのまま Windows→Mac にはならない。ライセンスは Mesa/virglrenderer とも MIT 系（個別ファイル確認は未実施、採用時に要確認）。

## 3. ANGLE

- OpenGL ES 2.0/3.0/3.1（3.2 は Vulkan バックエンドで complete）を Vulkan / デスクトップ GL / D3D9 / D3D11 / **Metal** に変換する実装。macOS では Metal バックエンドが complete（macOS 10.14+）、Chrome/Firefox の WebGL 基盤として実運用されている。
- 出典: https://github.com/google/angle
- 本プロジェクトへの適合: API リモーティングそのものではないが、「Mac 側で GLES を Metal で受ける」部品として、また Windows 側で OpenGL ゲームを Vulkan 化する前段として使える。リモート化の核（シリアライズ/同期）は自作のまま。ライセンスは BSD 系（GitHub 上は NOASSERTION 表示のため採用時に LICENSE 実物確認が必要）。

## 4. Vulkan API forwarding 系・個人開発プロジェクト

- 「vkovernet」は GitHub リポジトリ検索で 0 件（2026-12-19）。
- 出典: https://github.com/search?q=vkovernet&type=repositories
- GitHub 検索では個人規模の Vulkan リモーティング試作が複数見つかる。例: 「Vulkan API remoting from a GPU-less cloud box to an iPad (Venus over the network → vkr on Metal)」「Run Vulkan remotely by forwarding the API to a GPU-equipped machine」「Intercept and forward Vulkan API call sequences for remote rendering」。ただし検索結果ページからリポジトリ名を特定できず、個別の成熟度・ライセンスは。
- 出典: https://github.com/search?q=vulkan+api+remoting&type=repositories
- 出典: https://github.com/search?q=remote+vulkan&type=repositories
- 総じて個人プロジェクトは「Venus をネットワークに載せる」「Vulkan レイヤで横取りして転送する」実験段階で、ゲーム互換性・同期・メモリモデルの完成度は Venus/gfxstream に遠く及ばない。先行事例としてのアイデア参照価値はあるが、基盤として依存するのは危険。
- Vulkan レイヤ（implicit layer）で API を横取りする方式自体は、Windows 側クライアントの実装手段として妥当。ただし D3D ゲームが大半である以上、DXVK（D3D8/9/10/11→Vulkan、zlib ライセンス、成熟度高）や VKD3D-Proton（D3D12→Vulkan）を前段に置く構成が現実的。
- 出典（DXVK）: https://github.com/doitsujin/dxvk
- DXVK はオンライン対戦ゲームではチート判定・アカウント BAN の可能性を公式に警告している。本プロジェクトはローカル単独プレイ前提とし、対戦ゲームへの適用は避けるべき。

## 5. RenderDoc 的キャプチャ再生の可否

- RenderDoc はフレームキャプチャ型グラフィックスデバッガで、Vulkan/D3D11/D3D12/OpenGL/OpenGL ES 対応、MIT ライセンス。公式に「自分のプログラムのデバッグ専用」と明記し、自作でない商用ゲームのキャプチャ議論を禁止している。
- 出典: https://github.com/baldurk/renderdoc
- 除外判断: 技術的には「1 フレーム分の API 列を記録して別 GPU で再生」は可能だが、(a) リアルタイム性がない（キャプチャは停止・保存・再生前提）、(b) リソースの初期状態スナップショットを毎フレーム送る必要があり帯域効率が悪い、(c) 公式ポリシー上、商用ゲームへの適用は想定外。よって本プロジェクトの基盤としては**除外**。ただし自作プログラム（三角形/ベンチマーク）のデバッグ・検証手段としては有用。

## 6. rCUDA / GPU-over-IP 系（商用・研究）

- rCUDA は CUDA API をネットワーク越しにリモート GPU へ転送する商用/研究系ミドルウェアとして知られるが、今回公式サイトへの取得に失敗し、現行の提供形態・ライセンス・対応 OS を一次資料で確認できなかった。CUDA 専用であり、グラフィックス（D3D/Vulkan 描画）用途ではない点は一般に知られている。
- Juice（GPU-over-IP を標榜し CUDA/Vulkan/DirectX 12 呼び出しを TCP/IP でリモート GPU へ送るとされる商用製品）も公式ページ取得に失敗し、詳細は未確認。仮に主張通りでも商用・クローズドで、macOS/Metal サーバ対応は不明。本プロジェクトの「予算 0 円・自作研究」という前提とは合わない可能性が高い。
- 学術系の API リモーティングとして gVirtuS（CUDA/OpenCL の API リモーティングによる GPU 仮想化、研究プロジェクト、GitHub 公開）がある。描画ではなく GPGPU 対象。
- 出典: https://github.com/gvirtus/GVirtuS （検索結果経由で確認: https://github.com/search?q=gVirtuS&type=repositories ）
- 学術論文の傾向（一般論）: GPU 仮想化は (1) デバイスパススルー、(2) API リモーティング、(3) 完全仮想化、に分類され、API リモーティングは「同期呼び出しの往復遅延」と「host-visible メモリの扱い」が性能の支配要因として繰り返し指摘される。本プロジェクトでもこの 2 点が設計の核になる見込み。具体的な論文の書誌情報は今回一次確認できていないため、引用は保留する。

## 7. Looking Glass（映像返送の参考）

- KVM で VGA PCI パススルーした VM の画面を、物理モニタなしでホスト側に表示する OSS。IVSHMEM（共有メモリ）経由でフレームを渡す。
- 出典: https://looking-glass.io/docs/
- 本プロジェクトへの適合: 同一マシン内共有メモリ前提のため直接は使えないが、「無圧縮フレームを低遅延で渡す」設計（ダブルバッファ、フレーム同期、入力返送）の参考になる。ネットワーク越しでは共有メモリが使えず、後述の帯域計算がそのまま効いてくる。

## 8. Parsec / Sunshine 等ストリーミングが目的外な理由

- Sunshine は Moonlight 向けのセルフホスト型ゲームストリームホストで、AMD/Intel/NVIDIA GPU のハードウェアエンコード（NVENC 等）で映像を圧縮送信する。GPL-3.0。
- 出典: https://github.com/LizardByte/Sunshine
- Parsec はリモートデスクトップ/ゲームストリーミング製品で、ホスト側で描画済み映像をエンコードして送る方式。
- 出典: https://parsec.app/
- 目的外の理由: これらは「描画する GPU がホスト側にある」前提で、映像（ピクセル）を送る技術。本プロジェクトは逆に「描画 API を送って Mac の GPU に描かせる」ことが目的であり、旧型 PC 側にはまともなエンコーダも GPU もない。ただし**フレームバッファ返送段だけ**を見れば、動画コーデック圧縮の知見（低遅延エンコード設定等）は流用価値がある。Mac 側は VideoToolbox のハードウェアエンコードが使える見込み。

## 9. macOS / Metal 側の受け口

- MoltenVK は Vulkan 1.4 のほぼ完全なサブセットを Metal 上に実装し、SPIR-V→MSL 変換を内蔵。Apache-2.0。ただし Khronos は MoltenVK を非推奨とし、Apple Silicon Mac では KosmicKrisp を推奨、MoltenVK は Intel Mac / iOS 向けに位置づけが変わっている（2026-12-19 取得時点の README）。
- 出典: https://github.com/KhronosGroup/MoltenVK
- KosmicKrisp は Mesa の Vulkan 準拠ドライバで、Apple Silicon 向け、Metal 4 上に実装、macOS 26 以上が必要。M1/M2 が最優先テスト対象と明記されている。
- 出典: https://docs.mesa3d.org/drivers/kosmickrisp.html
- M2 + macOS のバージョン次第で選択が変わる。macOS 26 未満なら MoltenVK、26 以上なら KosmicKrisp も候補。いずれも「Mac 側サーバは Vulkan で受ければよい」ため、Venus/gfxstream 系プロトコルの終端として接続しやすい。SPIR-V→MSL 変換単体でも SPIRV-Cross（Apache-2.0）が使える。
- 出典: https://github.com/KhronosGroup/SPIRV-Cross

## 10. 帯域見積もり

### 10.1 フレームバッファ返送（1280×1024、計算値）

画素数 = 1280 × 1024 = 1,310,720 px。

| 形式 | bytes/px | MB/frame | 30fps | 60fps |
|---|---|---|---|---|
| RGBA8 無圧縮 | 4.0 | 5.24 | 1.26 Gbit/s | **2.52 Gbit/s** |
| RGB565 / YUV422 | 2.0 | 2.62 | 0.63 Gbit/s | 1.26 Gbit/s |
| YUV420 無圧縮 | 1.5 | 1.97 | 0.47 Gbit/s | 0.94 Gbit/s |

- GbE（実効 ~0.9 Gbit/s 程度）では無圧縮返送は 30fps YUV420 が限界。60fps には動画圧縮（H.264/HEVC 低遅延設定で同解像度なら概ね 10〜40 Mbit/s 級が目安）、差分転送、または USB 3.x 直結（5 Gbit/s 級）が必要。Mac 側モニタ表示にすれば返送自体が不要になるが、それは「旧型 PC のモニタで遊ぶ」体験とは別物になる。

### 10.2 描画コマンド転送（モデル見積もり）

ドローコール 1 件のシリアライズ量を 64〜256 B と仮定した単純モデル:

| ドロー数/frame | 64 B/件 | 256 B/件 | 60fps 換算（256 B） |
|---|---|---|---|
| 500 | 31 KiB/frame | 125 KiB/frame | 約 61 Mbit/s |
| 2,000 | 125 KiB/frame | 500 KiB/frame | 約 246 Mbit/s |
| 5,000 | 312 KiB/frame | 1,250 KiB/frame | 約 614 Mbit/s |

- 実際はステート変更・ディスクリプタ更新・プッシュ定数・動的頂点/ユニフォーム更新が上乗せされる。逆に、コマンドバッファをまとめて送る設計（Venus/gfxstream 方式）では往復回数を減らせる。典型的な旧作ゲーム（ドロー数百〜2,000 級）なら GbE でもコマンド転送は収まる見込みだが、**同期呼び出し（フェンス待ち、クエリ読み戻し、マップしたメモリの読み取り）が往復遅延を生む**点が帯域より支配的になりやすい。

### 10.3 テクスチャ / リソース転送

- 初期ロード時はテクスチャ・ジオメトリ総量（旧作で数百 MB〜数 GB）が一括で流れる。GbE 実効 100 MB/s 換算で 1 GB ≈ 10 秒級。キャッシュ（Mac 側にリソースを保持し、ハッシュで再利用）が効くかどうかで体感が大きく変わる。
- 定常フレームでの新規アップロードは、ストリーミング型ゲームを除けば小さい（動的バッファ更新で数十 KB〜数 MB/frame 程度）。ただし「host-visible メモリを CPU が直接書く」前提のゲーム/DXVK の挙動をどう翻訳するか（書き込み検出と差分送信）で実転送量は大きく変わる。実タイトルでの計測が必要。

## 11. 使える既存部品 / 自作必須部分

### 使える既存部品（そのまま、または小さな改造で）

- **Mac 側 Vulkan 受け口**: MoltenVK（Apache-2.0）または KosmicKrisp（Mesa、macOS 26+ / M2 対応明記）。
- **シェーダ変換**: SPIRV-Cross（SPIR-V→MSL、Apache-2.0）。MoltenVK/KosmicKrisp 経由なら内蔵変換で足りる可能性が高い。
- **Windows 側 D3D→Vulkan 変換**: DXVK（D3D8〜11、zlib）。D3D12 は VKD3D-Proton。
- **GLES→Metal/Vulkan 変換**: ANGLE（OpenGL 系タイトル向け）。
- **プロトコル設計の参照**: Venus（venus-protocol のコード生成、vtest による最小実験）、gfxstream（コードジェネレータ、ネットワークソケット利用の明記あり）。
- **映像圧縮返送の知見**: Sunshine/Parsec の低遅延エンコード構成（部品そのものではなく設定・設計の参照。Sunshine は GPL-3.0 のためコード流用時はライセンス注意）。

### 自作必須部分

- **Windows 側クライアント**: Vulkan レイヤ等による API 捕捉、シリアライズ、リソース/メモリの追跡。既存 OSS に「Windows 実機 → ネットワーク」の完成品はない。
- **ネットワーク越しメモリモデル**: host-visible メモリ、フェンス/セマフォ、クエリ読み戻しを、共有メモリなしでどう成立させるか（Venus/gfxstream の前提を外す部分が本プロジェクトの研究核）。
- **Mac 側サーバ**: 受信したコマンド列を MoltenVK/KosmicKrisp（または直接 Metal）で実行し、同期・完了通知を返す部分。vkr（virglrenderer）の設計は参照できるが macOS 移植は自作。
- **フレームバッファ返送と表示**: 圧縮方式の選定と実装、Windows 側での低遅延表示、入力との同期。
- **トランスポート**: USB 3.0 直結（NCM 等）/ GbE の選定と、遅延・帯域の実測に基づくチューニング。

## 12. 未確認事項（次に潰すべきもの）

- rCUDA / Juice の現行仕様・ライセンス・macOS 対応（公式ページ取得失敗のため未検証）。
- 個人開発 Vulkan リモーティング各リポジトリの特定と成熟度（検索結果から名前を特定できず）。
- gfxstream / virglrenderer の macOS ビルド可否。
- 学術論文の具体的書誌（API リモーティングの遅延・メモリモデルに関する定量データ）。
- 実タイトルでのコマンド量・アップロード量の計測（帯域モデルの検証）。
