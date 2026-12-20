# M2 Remote GPU グラフィックススタック調査

調査日: 2026-12-19 / 対象: Windows 10 旧型PC（Quadro 600）でゲーム実行、GPU処理を MacBook Air M2 16GB が担当
仮説: DX → DXVK / VKD3D-Proton → Vulkan命令シリアライズ → USB/LAN → Mac → MoltenVK（または後継）/ Metal → M2 GPU

凡例: **[事実]** = 出典で確認、**[推測]** = 設計上の推論、**[未検証]** = 実機・一次資料で未確認（Phase 0 で要測定）。

---

## 0. 結論サマリ

| API | 成立見込み | 根拠の要点 |
|---|---|---|
| Vulkan（ネイティブ） | **高** | 翻訳不要。自作ICD/レイヤーで命令を横取りしシリアライズするだけ。Mac側のVulkan実装の機能範囲内ならそのまま動く |
| DX9 | **中〜高** | DXVK が D3D8/9/10/11 対応 [事実]。ただし現行DXVK必須拡張 `VK_EXT_transform_feedback` が MoltenVK に無いため、無改造では Mac 側で弾かれる可能性が高い。パッチ or KosmicKrisp 検証が前提 |
| DX10 | **中** | DXVK 経由（d3d10core+d3d11+dxgi）。DX11と同じ制約を受ける |
| DX11 | **中** | DXVK は FL12_1 まで対応 [事実]。stream-output（transform feedback）、geometry shader 等の欠落が壁。対象ゲームを絞れば現実的 |
| DX12 | **低（無改造では不可に近い）** | VKD3D-Proton は descriptor indexing で「UpdateAfterBind 100万個」等を硬い必須条件とする [事実]。Metal/MoltenVK の argument buffer 上限では満たせない見込み [推測・要実測]。DXR・mesh shader も Mac 側に無い |
| OpenGL | **中** | Zink（OpenGL→Vulkan, Mesa）経由で同じ経路に乗せられる見込み [推測]。Windows用Mesaビルドの入手・機能範囲は [未検証] |

最重要の発見（2026年時点の変化）: **Khronos は MoltenVK を deprecated とし、Apple Silicon Mac では KosmicKrisp（Mesa系ドライバ、macOS Vulkan SDK 同梱）を推奨**している [事実: MoltenVK README冒頭]。本プロジェクトは MoltenVK 固定ではなく、**KosmicKrisp を第一候補、MoltenVK を比較対象**として両方の `vulkaninfo` 実測から始めるべきである。KosmicKrisp が transform feedback / descriptor indexing 上限等でどこまで行けるかは [未検証] で、これが DX11/DX12 の成否を分ける。

---

## 1. DXVK を Windows 上で使う可否

出典: https://github.com/doitsujin/dxvk 、 https://github.com/doitsujin/dxvk/wiki/Windows 、 https://github.com/doitsujin/dxvk/wiki/Driver-support 、 https://github.com/doitsujin/dxvk/wiki/Feature-support

- [事実] DXVK は D3D8/9/10/11 の Vulkan ベース翻訳レイヤー。DLL 依存関係: d3d8→`d3d8.dll`+`d3d9.dll`、d3d9→`d3d9.dll`、d3d10→`d3d10core.dll`+`d3d11.dll`+`dxgi.dll`、d3d11→`d3d11.dll`+`dxgi.dll`。
- [事実] Windows 上でも「概ね動く」が公式サポート外。ゲーム実行ファイルの隣に DLL を置く方式（System32 置換は厳禁）。一部ゲームは System32 からしか DLL を読まず失敗する／アンチチート系は拒否する。オーバーレイ・NVAPI/AMDAGS 統合ゲームで干渉・クラッシュしうる。マルチプレイでの DLL 操作は BAN リスクあり（プロジェクト方針上も対象外）。
- [事実] DXVK 3.x のドライバ要件: **Vulkan 1.4** 相当 + 必須拡張 `VK_EXT_depth_clip_enable`、`VK_KHR_maintenance5`、`VK_KHR_maintenance6`、`VK_KHR_load_store_op_none`、`VK_EXT_robustness2`、`VK_EXT_transform_feedback`。加えて push constant 256バイト以上、descriptor indexing、8/16/64bit 整数型、`scalarBlockLayout` が必須。Linux ドライバ最低版は RADV 25.0 / NVIDIA 575.51.02 / NVK 25.1 / ANV 25.1。
- [事実] 旧版 DXVK 1.10.3 は Vulkan 1.1 ドライバで動作（NVIDIA 470.82〜）。機能要件を緩める代償として互換性・性能は旧世代になる。
- [事実] D3D11 は Feature Level 12_1 まで。tiled resources Tier3、conservative rasterization Tier3、ROV 等は Vulkan ドライバ側の対応次第。predication 無効、video API ほぼ無し、shared resources は Windows では動作しない。

### 本プロジェクトへの含意

- [推測] Windows 側では DXVK DLL をゲーム隣に置き、その下の Vulkan ローダー（`vulkan-1.dll`）が呼ぶ先を「実GPUドライバ」ではなく**自作の仮想ICD**（シリアライザ）に差し替える。DXVK は Vulkan デバイスが実在するかを知らないため、Quadro 600 が Vulkan 非対応でも原理上は問題にならない（下記 §3）。ICD 登録（レジストリ/JSON）か、ゲーム隣への `vulkan-1.dll` 配置か、DXVK のデバイスフィルタ（`DXVK_FILTER_DEVICE_NAME/UUID` [事実: README]）併用かは実装時に選ぶ。セキュリティ無効化は不要な範囲に留めること。
- [推測] ただし DXVK は起動時に必須拡張・機能をチェックして弾く。つまり **仮想ICDは「Mac側（MoltenVK/KosmicKrisp）が実際に提供できる機能」だけを正直に申告**しなければならず、申告を盛ると後段で落ちる。逆に Mac 側に無い必須拡張（transform feedback 等）があると DXVK 自体が起動しない。→ §4 のギャップ対策（DXVK フォークで必須条件を緩和し、stream-output を使わないゲームでは通す等）がほぼ必須になる見込み。

## 2. VKD3D-Proton を Windows 上で使う可否

出典: https://github.com/HansKristian-Work/vkd3d-proton

- [事実] VKD3D-Proton は D3D12 を Vulkan 上に実装する Proton 向けフォーク。`d3d12.dll` + `d3d12core.dll` の drop-in 置換として Wine でも **Windows でも使用可能**。DXGI は自前で持たず DXVK 2.1+ と共有する（DX12 ゲームでも DXVK の dxgi.dll が要る場合がある）。
- [事実] Windows ネイティブ利用は主に開発者テスト想定。Windows 10 でないとゲームが d3d12.dll を読みに来ない点も明記（本件は Win10 なので該当せず）。
- [事実] **硬いドライバ必須条件**: Vulkan 1.3、descriptor indexing（UniformBuffer 以外の全タイプで UpdateAfterBind **100万個以上**、`VkPhysicalDeviceDescriptorIndexingFeatures` のほぼ全機能）、`samplerMirrorClampToEdge`、`shaderDrawParameters`、`VK_EXT_robustness2`、`VK_KHR_push_descriptor`。推奨（将来必須化の可能性）: `VK_EXT_image_view_min_lod`、`VK_EXT_mutable_descriptor_type`、`VK_EXT_descriptor_buffer`。旧ドライバ互換は捨てる方針が明言されている。
- [事実] DXR は自動有効化（`VKD3D_CONFIG=nodxr` で無効化可）。descriptor heap が近年の既定方向。

### 本プロジェクトへの含意

- [推測] DLL 差し替え自体は DXVK と同じ方式で可能。壁は Mac 側の descriptor indexing 上限（§4）。100万 UAB を申告だけ盛って実体をエミュレーションする（descriptor を自前テーブルで管理し Metal argument buffer へ都度詰め替え）設計は原理上あり得るが、それは「Vulkanシリアライズ」ではなく「descriptor モデルの再実装」に近く工数が跳ね上がる。DX12 は後回し／対象外が妥当。
- [推測] DX12 ゲームの多くは DX11 フォールバックや設定で DX11 実行できる場合があり、実用上はそちらで拾う方が早い。

## 3. Quadro 600 の Vulkan 対応と依存回避

- [事実・間接] Quadro 600 は Fermi 世代。DXVK の最低ドライバ要件（現行 NVIDIA 575系、旧DXVKでも 470系）は Fermi 世代の最終ドライバを大きく上回るため、**Quadro 600 の実ドライバでは DXVK/VKD3D は起動しない**。NVIDIA の Vulkan 対応が Kepler 以降である点は一次資料で再確認できていないため [未検証] だが、結論（実ドライバ経由は不可）はドライバ版数要件だけでも成立する。
- [推測] 回避策は「ソフトウェア Vulkan」ではなく**仮想ICD**である。DXVK/VKD3D が要求する Vulkan デバイスを、実GPUではなく「命令を Mac へ送る自作ICD」として提供する。描画は一切ローカルで行わないので、Quadro 600 は表示出力（フレーム受信後の表示）専用に回せる。表示経路（受信フレームを D3D11/OpenGL/素のビットマップで出すか）は別途設計。
- [推測] 既製のソフトウェア Vulkan（Mesa Lavapipe、SwiftShader 等）を Windows 側に置く案は、描画をローカルCPUでやってしまうため本プロジェクトの目的（M2に任せる）に反する。ただし「DXVK が仮想ICD相手に起動するか」の切り分けテスト用リファレンスとしては有用な場合がある。Windows 向けビルドの入手性・必須拡張充足は [未検証]。
- [推測] 注意: ゲームが DXGI アダプタ列挙で Quadro 600（VRAM 1GB級、FL11_0）を見て画質・解像度を制限したり、NVAPI 経由で実GPUを掴みにいく場合がある。DXVK の dxgi は Vulkan デバイス情報を基にアダプタを偽装する方向だが、ゲーム側の判定を完全には制御できない [未検証・ゲーム依存]。

## 4. MoltenVK（と KosmicKrisp）が M2 で提供するもの・制限

出典: https://github.com/KhronosGroup/MoltenVK 、 https://github.com/KhronosGroup/MoltenVK/blob/main/Docs/MoltenVK_Runtime_UserGuide.md

- [事実] MoltenVK は **Vulkan 1.4 の「ほぼ完全なサブセット」**を Metal 上に実装。完全準拠ではなく `VK_KHR_portability_subset` を申告する。SPIR-V→MSL 変換は SPIRV-Cross 経由で自動。ランタイム要件 macOS 12.0+。private API 不使用が既定（App Store 配布可）。
- [事実] **Khronos は MoltenVK を deprecated とし、Apple Silicon では KosmicKrisp（macOS Vulkan SDK / Mesa から入手）を推奨**。MoltenVK は Intel Mac と iOS 向けに残る位置づけ。コミュニティ best-effort 保守。
- [事実] MoltenVK 対応拡張（User Guide 一覧より本件関連分）:
  - 有り: `VK_KHR_maintenance1〜9`、`VK_KHR_load_store_op_none`、`VK_KHR_robustness2`、`VK_EXT_robustness2`、`VK_EXT_depth_clip_enable`、`VK_EXT_descriptor_indexing`（ただし初期は Metal Tier1 制約 96/128 textures・16 samplers 等の注記あり。M2 の argument buffers Tier2 でどこまで緩むかは [未検証]）、`VK_KHR_push_descriptor`、`VK_KHR_sampler_mirror_clamp_to_edge`（Mac GPU / Apple family 7+ 必須 → M2 は該当見込み [推測]）、`VK_KHR_shader_draw_parameters`、`VK_KHR_buffer_device_address`（Tier2 argument buffers 必須）、`VK_KHR_dynamic_rendering`、`VK_EXT_fragment_shader_interlock`、`VK_EXT_shader_stencil_export`、`VK_KHR_timeline_semaphore`、`VK_EXT_scalar_block_layout`、`VK_KHR_spirv_1_4` 等。
  - 一覧に**無い**（=未対応と判断）: `VK_EXT_transform_feedback`、`VK_KHR_ray_tracing_pipeline` / `VK_KHR_acceleration_structure`（DXR相当）、`VK_EXT_mesh_shader`、`VK_EXT_mutable_descriptor_type`、`VK_EXT_descriptor_buffer`、`VK_EXT_conservative_rasterization`、`VK_KHR_fragment_shading_rate`。
- 機能（core features）レベルの見立て:
  - geometry shader: Metal に GS ステージが無いため MoltenVK では無効と見られる [推測・要実測]。D3D11 の GS 使用ゲーム／エフェクトは落ちるか欠落する。
  - tessellation: Metal には tessellation（compute+vertex 方式）があり、MoltenVK で有効な見込み [推測・要実測]。D3D11 hull/domain shader の変換可否は DXVK+SPIRV-Cross 経由で個別確認。
  - transform feedback / stream-output: 拡張自体が無い [事実: 一覧に不在]。D3D11 SO、D3D9 の一部用途が不可。**かつ現行 DXVK の必須拡張**なので無改造 DXVK 3.x はここで詰まる見込み [推測]。
  - sparse binding / tiled resources: 対応は限定的と見られる [未検証]。DXVK の tiled resources Tier3 は Vulkan 側 sparse 対応が前提 [事実: Feature-support] のため、Mac 側では低 Tier 申告になる。
  - descriptor indexing: 拡張は有るが上限（maxUpdateAfterBindDescriptors 等）が VKD3D-Proton の100万要求に届くかは [未検証]。Metal argument buffer の制約から届かない可能性が高い [推測]。
  - ray tracing: Vulkan RT 拡張が無い [事実: 一覧に不在]。M2 はハードウェアRT世代（M3以降）でもないため、DXR は対象外が妥当。
  - 64bit 整数・16bit storage 等: 拡張一覧に `VK_KHR_16bit_storage` / `8bit_storage` / `shader_atomic_int64` 有り [事実]。DXVK 必須の int8/16/64 + scalarBlockLayout は概ね満たす見込み [推測]。
  - push constant 256バイト: Metal 側制約で上限が小さい可能性 [未検証・要実測]。DXVK 必須条件の一つなので Phase 0 で必ず測る。

### KosmicKrisp について

- [事実] Khronos 推奨、Apple Silicon 向け、Vulkan SDK 同梱 or Mesa ビルド（MoltenVK README）。
- [未検証] transform feedback、descriptor indexing 上限、geometry shader、push constant 上限、sparse、RT 等の実機能。Mesa 系の本格ドライバである分 MoltenVK より広い可能性があるが、Metal の物理的制約（GS 無し、SO 無し等）をエミュレーションでどこまで埋めているかは実測するまで分からない。**Phase 0 の最優先測定項目**。

## 5. DX12 必須機能と Mac 側のギャップ（まとめ）

| VKD3D-Proton 必須 [事実] | MoltenVK | 判定 |
|---|---|---|
| Vulkan 1.3 | 1.4 サブセット申告 | ○（サブセット申告の扱いに注意） |
| descriptor indexing UAB 100万+・ほぼ全機能 | 拡張有り・上限未検証 | **×見込み** |
| samplerMirrorClampToEdge | 有り（条件付き） | ○見込み |
| shaderDrawParameters | 有り | ○ |
| VK_EXT_robustness2 | 有り | ○ |
| VK_KHR_push_descriptor | 有り | ○ |
| （推奨）mutable_descriptor_type / descriptor_buffer | 無し | △ 性能・将来必須化リスク |
| DXR（任意だが現代DX12の目玉） | RT拡張無し | × |
| mesh shader 等の新機能 | 無し | ×（該当ゲームは不可） |

[推測] 結論: DX12 は「VKD3D-Proton の必須条件緩和フォーク + descriptor エミュレーション」をやらない限り成立しない。やる場合も性能は未知数。優先度は最下位。

## 6. Apple Game Porting Toolkit / D3DMetal

- [事実・概要] GPTK は Apple が開発者向けに配布する移植支援キットで、D3DMetal が DirectX 11/12 を Metal へ変換する（Wine + Rosetta 2 と組み合わせて Windows ゲームを Mac 上で評価実行する用途）。CrossOver 等が同系統の技術を利用していることは広く知られる。
- [未検証] 本調査では Apple 公式ページ・ライセンス条文の一次確認に至らなかった（検索結果が二次情報中心だったため）。以下は一般に知られる理解であり、**採用前に Apple Developer の配布ページと同梱ライセンスで必ず再確認**すること:
  - GPTK/D3DMetal は Apple Developer 経由の配布で、**再配布は許可されていない**（各ユーザーが自分でダウンロードする前提。Whisky 等のツールが「ユーザーが GPTK を用意する」方式を取ったのはこのためとされる）。
  - 位置づけは「移植評価用」であり、製品への組み込み・商用配布の基盤にはできない。
- [推測] 本プロジェクトへの含意: 個人利用で「ユーザーが自分の Mac に入れた GPTK を使う」形なら検討余地はあるが、(a) D3DMetal は Mac 上の Wine プロセス内で動く x86_64 Windows DLL 群であり、「Windows 側でシリアライズした D3D 命令を Mac 側 D3DMetal に食わせる」には COM オブジェクトモデルの再現が必要で、Vulkan シリアライズより重い。(b) 再配布不可のためプロジェクト成果物に同梱できない。→ **本線は Vulkan 経路、GPTK は比較・参考**が妥当。ただし「Mac 単体でそのゲームが GPTK/CrossOver で動くか」は、M2 GPU 性能の上限目安として有用なベンチマークになる。

## 7. Metal 直変換の現実性

- [推測] D3D11→Metal の自作翻訳層は、DXVK が何年もかけて積み上げた互換性（ゲーム別ワークアラウンド含む）を再発明することになり非現実的。
- [推測] DXVK のフロントエンド（D3D→内部IR/シェーダ変換）を流用し Vulkan バックエンドを Metal に差し替える案も、DXVK 内部が Vulkan 前提に深く結合しているため大手術。zlib ライセンス的には可能だが工数対効果が悪い。
- [推測] 現実解は「Vulkan を中間表現としてシリアライズし、Mac 側は KosmicKrisp/MoltenVK に任せる」+「足りない機能は DXVK 側フォークで必須条件緩和・エミュレーション（SO→compute 等）を最小限入れる」。Metal 直叩きは、フレーム表示や Mac 側合成など周辺部に限定するのが妥当。

## 8. シェーダ変換経路

- DX9/10/11: [事実・概要] DXVK が DXBC（D3D9 は SM3 以前含む）を SPIR-V へ変換する（dxbc-spirv 系）。Mac 側で MoltenVK/KosmicKrisp が SPIR-V→MSL 変換（MoltenVK は SPIRV-Cross 使用 [事実: User Guide]）。
- DX12: [事実・概要] VKD3D-Proton が DXIL→SPIR-V 変換（dxil-spirv）。以降は同じく SPIR-V→MSL。
- [推測] シリアライズ対象は「SPIR-V バイナリそのもの」を送るのが自然（シェーダモジュール作成時に転送しキャッシュ）。初回コンパイル遅延（SPIR-V→MSL→Metal ライブラリ）はパイプラインキャッシュで緩和可能 [事実: MoltenVK は pipeline cache に MSL 形式で保存し再変換を回避]。ただしキャッシュの互換性・保存場所は Mac 側ローカルで完結させる設計がよい。
- [推測] geometry shader / stream-output / tessellation の扱いはシェーダ変換段階でも壁になる（MSL に GS が無い等）。対象ゲームのシェーダプロファイル調査を早期にやる価値がある。

## 9. OpenGL 経路

- [推測] Mesa Zink（OpenGL→Vulkan）を Windows 側 `opengl32.dll` として置けば、以降は Vulkan シリアライズ経路に合流できる。Zink は OpenGL 4.6 相当を狙う実装として知られるが、Windows 向けビルドの入手性（自前ビルド可否含む）・必須 Vulkan 機能・WGL 互換は [未検証]。
- [推測] Quadro 600 実ドライバの OpenGL でそのまま動く旧ゲームは、そもそもリモート化不要な場合がある。リモート化の価値が出るのは「Quadro 600 の GL 機能/性能で足りないタイトル」に限られる。
- ANGLE（OpenGL ES→D3D/Vulkan/Metal）も候補だが、デスクトップ OpenGL ゲームの受け皿としては Zink の方が筋がよい [推測]。

## 10. ライセンス一覧

| コンポーネント | ライセンス | 出典・備考 |
|---|---|---|
| DXVK | zlib | [事実] GitHub リポジトリ表示。フォーク・改変・再配布可（著作権表示保持） |
| VKD3D-Proton | LGPL-2.1 | [事実] GitHub リポジトリ表示。DLL としての利用・改変時は LGPL 条件（改変部ソース公開等）に注意 |
| MoltenVK | Apache-2.0 | [事実] README Licensing 節 |
| SPIRV-Cross | Apache-2.0 系（要確認） | [未検証] MoltenVK 経由で間接利用する分には問題になりにくい |
| KosmicKrisp / Mesa / Zink / Lavapipe | MIT 系（Mesa 本体） | [未検証] 採用時に Mesa のライセンスファイルで確認 |
| Apple GPTK / D3DMetal | Apple 独自（再配布不可とされる） | [未検証・要一次確認] §6 参照。同梱・再配布はしない前提で設計 |
| Vulkan ローダー/ヘッダ | Apache-2.0 | [推測・一般知識] 自作ICD開発時に確認 |

## 11. Phase 0 で実測すべき項目（提案）

1. Mac（M2）で Vulkan SDK の KosmicKrisp と MoltenVK 双方の `vulkaninfo` を取得し、以下を表にする: apiVersion、geometryShader / tessellationShader / sparseBinding 等 core features、push constant 上限、descriptor indexing 各上限（maxUpdateAfterBindDescriptors*）、transform_feedback / mutable_descriptor / descriptor_buffer / RT 系拡張の有無、メモリヒープ構成（統合メモリの申告方法）。
2. Windows 側で「DXVK + ダミー仮想ICD（機能申告のみ）」が起動チェックをどこまで通るか確認（transform feedback 必須チェックの有無・回避パッチ規模の見積もり）。
3. 対象ゲーム候補（まず三角形/ベンチ→軽量タイトル）の API・シェーダプロファイル・SO/GS 使用有無を棚卸し。
4. GPTK ライセンス一次確認（Apple Developer 配布ページ）— 採用しない場合も「なぜ採用しないか」の記録として。

---

## 出典

- DXVK: https://github.com/doitsujin/dxvk
- DXVK Wiki（Windows）: https://github.com/doitsujin/dxvk/wiki/Windows
- DXVK Wiki（Driver support）: https://github.com/doitsujin/dxvk/wiki/Driver-support
- DXVK Wiki（Feature support）: https://github.com/doitsujin/dxvk/wiki/Feature-support
- VKD3D-Proton: https://github.com/HansKristian-Work/vkd3d-proton
- MoltenVK: https://github.com/KhronosGroup/MoltenVK
- MoltenVK Runtime User Guide: https://github.com/KhronosGroup/MoltenVK/blob/main/Docs/MoltenVK_Runtime_UserGuide.md

注: GPTK ライセンス、Quadro 600 の Vulkan 非対応の一次資料、KosmicKrisp の詳細機能、Zink/Lavapipe の Windows 事情は本調査で一次確認に至らず [未検証] と明記した。検索エンジン結果が二次情報（SNS等）中心で信頼できる出典を特定できなかったためである。
