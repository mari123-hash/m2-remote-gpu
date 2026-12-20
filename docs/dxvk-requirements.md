# DXVK が Vulkan ドライバ/ICD に要求する機能

調査日: 2026-12-19 / 対象: DXVK（d3d11/dxgi）を Windows 側で動かし、その下に自作の仮想 Vulkan ICD を置き、Mac 側（KosmicKrisp / MoltenVK）で実行する構成。DX11 目標（Assetto Corsa 等）。

凡例: **[事実]** = 公式 Wiki / 公式ソースで確認、**[推測]** = 設計上の推論、**[未検証]** = 実機・一次資料で未確認。実機（Mac M2 / Windows 実機）での検証は一切行っていない。

> **前提の更新 [事実]**: 依頼時点の想定「最新 2.x 系」は既に古く、2026-12-19 時点の公式リポジトリ `RELEASE` は **3.2.1**、Wiki のドライバ要件も「DXVK 3.x」として書かれている。本書は 3.x（現行）・2.7（2.x 最終系として確認）・1.10.3（旧ドライバ向け）の 3 世代を比較する。

---

## 0. 結論サマリ

1. **[事実] 現行 DXVK 3.x は実質 Vulkan 1.4 世代のドライバを要求する。** Wiki は「Vulkan 1.4 対応ドライバ」と明記。ただしソースの起動チェック（`DxvkVulkanApiVersion`）自体は `VK_API_VERSION_1_3` で、apiVersion 1.3 申告でも即弾かれるわけではない。必須拡張（maintenance5/6 等）が 1.4 世代のものである点が実質要件。
2. **[事実] 最大の壁は transform feedback ではなく geometryShader。** Wiki は `VK_EXT_transform_feedback` を必須拡張に挙げるが、2.7 / 3.2.1 のソースでは transform feedback は**任意**（`require=false`）で、無ければ D3D11 の stream-output 付き geometry shader 作成が失敗するだけ。一方 `geometryShader` feature は**必須**（`require=true`）で、無ければ DXVK がデバイスを拒否する。Metal に geometry shader ステージが無い以上、ここが Mac 側の成否を分ける最重要項目（既存調査 `research-graphics-stack.md` の「transform feedback が壁」という見立ては本調査で修正）。
3. **[事実] tessellationShader はデバイス必須ではない**が、無いと D3D11 Feature Level が 10_1 に落ちる。FL11_0 を要求するゲームは起動できない可能性がある。
4. **[事実] 1.10.3 は Vulkan 1.1 で動く**代わりに、D3D11 側では transform feedback + geometryStreams + tessellation を FL 相応に必須として要求する旧設計。descriptor indexing / dynamic rendering / maintenance5 等の新要件は無い。
5. **[推測] 仮想 ICD の申告は「Mac 側が実際に実行できる機能の部分集合」でなければならない。** 申告を盛ると DXVK のチェックは通っても、描画命令が Mac 側で実行できず落ちる。逆に geometryShader のように Mac 側に無い必須機能は、DXVK フォークでの必須条件緩和か、Mac 側でのエミュレーション（compute 化等）なしには通らない。

---

## 1. バージョン別 必須 Vulkan バージョン

| DXVK | 必須 Vulkan | 根拠 |
|---|---|---|
| 3.x（現行、確認したのは 3.2.1） | Wiki 上 **1.4**。ソースの apiVersion チェックは 1.3 | [事実] Wiki「Driver support」: "A compatible driver should support Vulkan 1.4"。ソース `src/dxvk/dxvk_instance.h`: `DxvkVulkanApiVersion = VK_API_VERSION_1_3`、`checkDeviceCompatibility()` は apiVersion < 1.3 で拒否 |
| 2.7（2.x 系） | **1.3**（ソースチェック） | [事実] タグ v2.7 の `dxvk_instance.h` も `VK_API_VERSION_1_3` |
| 1.10.3（旧ドライバ向け） | **1.1** | [事実] Wiki「DXVK 1.10.3: Legacy versions require a Vulkan 1.1 capable driver」。最低ドライバ: RADV 20.2 / NVIDIA 470.82 / ANV 22.0 |

- [事実] 3.x の最低 Linux ドライバ: RADV 25.0 / NVIDIA 575.51.02 / NVK 25.1 / ANV 25.1（Wiki）。Wine 経由の場合は Wine 10.1+（winevulkan）。
- [事実] 例外注記: Vulkan 1.4 を申告しない古い AMD GCN でも動作継続する旨が Wiki にある（＝apiVersion 申告値そのものより必須拡張・feature の充足が実質条件である傍証）。
- [推測] 仮想 ICD は apiVersion を Mac 側実測値に合わせるのが原則。1.3 申告 + 必須拡張充足で 3.x のチェックは通る見込みだが、DXVK が 1.4 前提の挙動（core 化された機能の無条件使用等）を取る箇所がないかは [未検証]。

### 世代間の主な違い [事実: ソースの必須 feature 表 `getFeatureList()` の require フラグ比較]

| 項目 | 1.10.3 | 2.7 | 3.2.1 |
|---|---|---|---|
| Vulkan | 1.1 | 1.3 | Wiki 1.4 / チェック 1.3 |
| descriptor indexing 一式 | 不要 | **必須** | **必須** |
| dynamicRendering / synchronization2 / maintenance4 | 不要（renderpass 方式） | **必須** | **必須** |
| bufferDeviceAddress | 任意（CUDA interop 用） | **必須** | **必須** |
| timelineSemaphore | 任意 | **必須** | **必須** |
| VK_EXT_robustness2（robustBufferAccess2 + nullDescriptor） | 任意 | **必須** | **必須** |
| VK_KHR_maintenance5 | 無し | **必須** | **必須** |
| VK_KHR_maintenance6 | 無し | 任意 | **必須** |
| VK_KHR_load_store_op_none | 無し | 任意 | **必須** |
| VK_EXT_depth_clip_enable（depthClipEnable） | 任意 | 任意 | **必須** |
| scalarBlockLayout | 不要 | 不要 | **必須** |
| 8/16/64bit 整数（shaderInt8/16/64, storageBuffer8/16BitAccess） | shaderInt64 等は任意 | shaderInt64 のみ必須 | **全部必須** |
| samplerAnisotropy | 任意（あれば有効化） | 任意 | **必須** |
| fragmentStoresAndAtomics | FL11 で必須 | 任意 | **必須** |
| inlineUniformBlock / computeFullSubgroups / subgroupSizeControl | 無し | 無し | **必須** |
| geometryShader | **必須**（D3D11 デバイス作成時） | **必須** | **必須** |
| tessellationShader | FL11_0 で必須 | 任意（無いと FL10_1） | 任意（無いと FL10_1） |
| transform feedback | FL10_0 相当で**必須**（geometryStreams 含む） | 任意 | 任意（Wiki 記載とは食い違う。§2 注記） |
| push constant | （旧方式） | 256B 必須 | 256B 必須（descriptor heap 有効時は免除） |

- [事実] 2.7 で必須だった `VK_KHR_pipeline_library` は 3.2.1 では任意に降格。
- [推測] 本プロジェクトでは、互換性・性能・ゲーム別ワークアラウンドの蓄積から現行 3.x を本線とし、Mac 側が必須条件を満たせない場合のフォールバックとして 2.7（要件が一段緩い）、さらに古い 1.10.3 は「Vulkan 1.1 で済むが transform feedback 必須」という別種の壁があるため単純な逃げ道にはならない。

---

## 2. 必須拡張機能（現行 3.x）

[事実] Wiki「Required Vulkan features」+ ソース `dxvk_device_info.cpp` の require=true 項目。用途はソース内コメントおよび一般的な Vulkan 仕様に基づく。

| 拡張 | 必須 feature | 用途（DXVK 内） | 分類 |
|---|---|---|---|
| `VK_EXT_depth_clip_enable` | depthClipEnable | D3D の深度クリップ意味論（depth clamp では代替不可） | 正確性・必須 |
| `VK_KHR_maintenance5` | maintenance5 | 各所で前提とする小機能群 | 必須 |
| `VK_KHR_maintenance6` | maintenance6 | 同上 | 必須 |
| `VK_KHR_load_store_op_none` | （拡張自体） | LOAD_OP_NONE による不要なロード/ストア回避（タイル GPU 最適化、Vulkan 1.4 core） | 必須（性能寄りだがチェック対象） |
| `VK_EXT_robustness2` | robustBufferAccess2, nullDescriptor（robustImageAccess2 は任意） | 範囲外アクセスの安全化、null descriptor による未バインドリソース表現 | 正確性・必須 |
| `VK_EXT_transform_feedback` | transformFeedback, geometryStreams | D3D11 stream-output | **Wiki は必須と記載、ソースは任意**（下記注記） |
| `VK_KHR_swapchain` | （拡張自体） | プレゼンテーション | 必須 |

> **注記 [事実]**: Wiki の必須拡張リストには `VK_EXT_transform_feedback` が入っているが、v2.7 / 3.2.1 ソースの `getFeatureList()` では `ENABLE_EXT_FEATURE(extTransformFeedback, transformFeedback, false)` と任意扱いで、`checkDeviceCompatibility()` の拒否対象にならない。無い場合の影響は D3D11 側で stream-output 付き geometry shader 作成が `DXGI_ERROR_INVALID_CALL` になること（`d3d11_device.cpp`）。「公式にサポートするドライバ条件」と「起動チェック」の差と解釈するのが妥当 [推測]。仮想 ICD 設計では「無くても DXVK は起動するが SO を使うゲーム/エフェクトは失敗する」と扱う。

加えて拡張名ではなく core feature として必須なもの（descriptor indexing、bufferDeviceAddress、dynamicRendering、synchronization2、timelineSemaphore、scalarBlockLayout 等）は §3 に列挙する。これらは Vulkan 1.2/1.3 core 化済みのため、1.3 申告の ICD では feature フラグで申告する。

### 任意拡張（あれば性能・正確性が上がる）[事実: Wiki「Optional Vulkan features」+ ソース require=false]

| 拡張 | 用途 | 分類 |
|---|---|---|
| `VK_KHR_maintenance8/9/10/11`（+7） | 各種小最適化 | 性能 |
| `VK_KHR_present_wait`（/ present_id, present_wait2, present_id2） | フレームレイテンシ制御 | 性能・正確性 |
| `VK_KHR_unified_image_layout`（ソース名 unifiedImageLayouts） | 不要な同期の削減（GENERAL レイアウト常用） | 性能 |
| `VK_EXT_descriptor_heap` | 効率的なリソースバインディング。push constant 256B 要件の免除条件にもなる | 性能 |
| `VK_EXT_graphics_pipeline_library` | シェーダコンパイルのスタッタ削減（`graphicsPipelineLibraryIndependentInterpolationDecoration` 必須） | 性能 |
| `VK_KHR_swapchain_maintenance1` | 同期の正確性、Vsync 切替の多いゲームの性能 | 正確性・性能 |
| `VK_EXT_memory_budget` | メモリ管理の精度 | 性能 |
| `VK_EXT_shader_module_identifier` | GPL 併用時の改善（特に 32bit） | 性能 |
| `VK_EXT_extended_dynamic_state3` | GPL 併用時のスタッタ削減 | 性能 |
| `VK_EXT_attachment_feedback_loop_layout` | 一部 D3D9 ゲームのアーティファクト回避 | 正確性 |
| `VK_EXT_conservative_rasterization` | D3D11 保守的ラスタライズ Tier3 まで | 機能（FL12_1 相当） |
| `VK_EXT_fragment_shader_interlock` | Rasterizer Ordered Views | 機能（FL12_1 相当） |
| `VK_EXT_shader_stencil_export` | ピクセルシェーダからの stencil ref 出力 | 機能 |
| `VK_EXT_vertex_attribute_divisor` | インスタンス属性の divisor（specVersion 3 以上で有効） | 機能 |
| `VK_EXT_custom_border_color` | レガシー border color | 機能 |
| `VK_EXT_sample_locations` | ForceSampleCount=1 の MSAA 無効化表現 | 機能 |
| `VK_EXT_multi_draw` | 連続 draw のバッチ化 | 性能 |
| `VK_EXT_memory_priority` / `VK_EXT_pageable_device_local_memory` | メモリ管理 | 性能 |
| `VK_EXT_descriptor_buffer` | 旧バインディングモデル（descriptor heap 無い場合） | 性能 |
| `VK_KHR_swapchain_mutable_format` | swapchain の sRGB 切替 | 機能 |
| `VK_EXT_depth_bias_control` / `VK_EXT_border_color_swizzle` / `VK_EXT_non_seamless_cube_map` / `VK_EXT_line_rasterization` | ハードウェア差異の吸収・レガシー機能 | 正確性・機能 |
| `VK_EXT_full_screen_exclusive` / `VK_KHR_external_memory_win32` / `VK_KHR_external_semaphore_win32` / `VK_KHR_win32_keyed_mutex` | Windows / Wine 連携 | 環境依存 |
| `VK_EXT_present_timing`（3.2〜） | フレームペーシング | 性能 |
| AMD/NV/Intel ベンダ拡張各種 | ハングデバッグ、Reflex 等 | 性能・デバッグ |

- [推測] 仮想 ICD では任意拡張は「Mac 側に実在し、シリアライズ経路で意味を保てるものだけ」申告する。特に present 系・swapchain 系は表示が Mac 側である本構成では意味論が変わるため、初期は申告しないのが安全。

---

## 3. 必須 features（現行 3.2.1 ソース require=true 全項目）[事実]

### VkPhysicalDeviceFeatures（core）
depthBiasClamp, depthClamp, dualSrcBlend, fillModeNonSolid, fragmentStoresAndAtomics,
fullDrawIndexUint32, **geometryShader**, imageCubeArray, independentBlend, multiDrawIndirect,
multiViewport, occlusionQueryPrecise, **robustBufferAccess**, sampleRateShading,
**samplerAnisotropy**, shaderClipDistance, shaderCullDistance, shaderImageGatherExtended,
shaderInt16, shaderInt64, shaderSampledImageArrayDynamicIndexing, textureCompressionBC

### Vulkan 1.1 features
shaderDrawParameters, storageBuffer16BitAccess

### Vulkan 1.2 features
bufferDeviceAddress, descriptorIndexing, descriptorBindingSampledImageUpdateAfterBind,
descriptorBindingUpdateUnusedWhilePending, descriptorBindingPartiallyBound,
storageBuffer8BitAccess, hostQueryReset, runtimeDescriptorArray, samplerMirrorClampToEdge,
scalarBlockLayout, shaderInt8, timelineSemaphore, uniformBufferStandardLayout, vulkanMemoryModel

### Vulkan 1.3 features
inlineUniformBlock, computeFullSubgroups, dynamicRendering, maintenance4,
shaderDemoteToHelperInvocation, shaderZeroInitializeWorkgroupMemory, subgroupSizeControl,
synchronization2

### 拡張 features
depthClipEnable（EXT_depth_clip_enable）, robustBufferAccess2 + nullDescriptor（EXT_robustness2）,
maintenance5（KHR_maintenance5）, maintenance6（KHR_maintenance6）,
VK_KHR_load_store_op_none, VK_KHR_swapchain

### その他の必須条件
- **maxPushConstantsSize ≥ 256**（descriptor heap 有効時を除く）[事実: Wiki + ソース `MaxTotalPushDataSize = 256`]
- グラフィックスキュー（GRAPHICS | COMPUTE）が存在すること [事実: ソース]
- [事実] 公式プロファイル `VP_DXVK_requirements.json`（最終更新 2025-03-24、2.6 世代）でも概ね同内容で、加えて multiview、imagelessFramebuffer、separateDepthStencilLayouts、shaderSubgroupExtendedTypes、vulkanMemoryModelDeviceScope、shaderTerminateInvocation、shaderIntegerDotProduct 等と上限値（maxMultiviewViewCount ≥ 6、maxBufferSize ≥ 1GiB、maxInlineUniformBlockSize ≥ 256 等）が挙がっている。プロファイルはソースの起動チェックより広い「公式に想定するドライバ像」であり、仮想 ICD の申告目標として有用 [推測]。

### 必須ではないが D3D11 機能レベルに効くもの [事実: `d3d11_features.cpp` / Feature support Wiki]
- **tessellationShader** + drawIndirectFirstInstance + fragmentStoresAndAtomics + multiDrawIndirect が揃わないと FL10_1 止まり。FL11_1 には logicOp + vertexPipelineStoresAndAtomics、FL12_0 には sparse 系 + samplerFilterMinmax、FL12_1 には conservative rasterization + fragment shader interlock が必要。
- DXVK は D3D11 FL12_1 まで対応。tiled resources Tier3 / 保守的ラスタライズ Tier3 / ROV はドライバ次第。predication 無効、video API ほぼ無し、shared resources は Windows では動作しない [事実: Wiki]。

---

## 4. Windows 上で DXVK を使う条件 [事実: Wiki「Windows」+ README]

- 公式サポート外だが「概ね動く」。ゲーム実行ファイルの隣に DLL を置く方式。D3D11 なら `d3d11.dll` + `dxgi.dll`（D3D10 は `d3d10core.dll` 追加、D3D9 は `d3d9.dll`、D3D8 は `d3d8.dll`+`d3d9.dll`）。**System32 / SysWOW64 の置換は厳禁**（Windows が壊れる）。
- 32bit ゲームには 32bit DLL。アーキテクチャ不一致 DLL は読み込まれない。
- 一部ゲームは System32 からしか DLL を読まず失敗する（dxgi だけ native、d3d11 だけ DXVK のような混在でクラッシュ）。回避策の DevOverride（レジストリ）は開発者向けでリスクあり。本プロジェクトの方針（セキュリティ無効化なし）では使わない前提 [推測]。
- アンチチート系は DLL 差し替えを拒否・BAN リスク（マルチプレイ全般）。プロジェクト方針上も対象外。
- オーバーレイ（Steam/Epic、GeForce Experience、RTSS、OBS、Bandicam 等）や NVAPI / AMDAGS 統合ゲームと干渉しうる。RTSS は Vulkan レイヤーとして常駐する点に注意。
- フルスクリーン排他は既定で無効化される（`dxvk.allowFse` で有効化可）。VRR / HDR / レイテンシに影響しうる。Borderless Fullscreen 推奨。
- Windows ドライバは AMD/Intel では公式テスト対象外。Windows Update 経由ドライバは Vulkan 非搭載の場合がある。Microsoft の Dozen（Vulkan→D3D12 変換、Compatibility Pack）は DXVK を実行できず、実ドライバと競合しうる。
- D3D11 と D3D12 の両方を作るゲームでは、D3D12 側に vkd3d-proton が無いと失敗する。
- ログは Windows ではゲームの作業ディレクトリに生成。デバイス選択は `DXVK_FILTER_DEVICE_NAME` / `DXVK_FILTER_DEVICE_UUID` で固定可能（vulkaninfo の deviceName / deviceUUID と照合）。
- [推測] 本構成では DXVK の下の Vulkan ローダー（vulkan-1.dll）が自作仮想 ICD を呼ぶ形になる。ICD 登録（レジストリ + JSON マニフェスト）か、ゲーム隣へのローダー配置かは実装時に選ぶ。Quadro 600 の実ドライバは DXVK 要件を満たさないため、DXVK が実 GPU を掴まないようデバイスフィルタ併用が安全。表示サーフェス（VK_KHR_surface / VK_KHR_win32_surface）の扱いは、表示を Mac 側で行う設計とどう両立させるかが未決事項 [未検証]。

---

## 5. 仮想 ICD が申告すべき最小機能セットの提案（DX11 ゲーム想定）

以下は提案であり、**実機未検証**。原則は「Mac 側で実行可能な範囲だけを正直に申告する」こと [推測]。

### Tier A: DXVK 3.x の起動チェックを通す最小セット
- apiVersion: 1.3 以上（Mac 実測に合わせる。1.4 申告は必須拡張が揃う場合のみ）
- §3 の必須 features 全項目 + §2 の必須拡張（depth_clip_enable / maintenance5 / maintenance6 / load_store_op_none / robustness2 / swapchain）
- maxPushConstantsSize ≥ 256、グラフィックス+コンピュートキュー
- descriptor indexing の上限値（maxPerStageDescriptorUpdateAfterBind* / maxDescriptorSetUpdateAfterBind* 等）は Mac 実測値をそのまま転記する。盛ると DXVK が大きな descriptor 配列を前提に動き、Mac 側で破綻する [推測]

### Tier B: DX11 ゲーム（Assetto Corsa 等）が実用になる追加セット
- **tessellationShader = true**（FL11_0 到達条件。Assetto Corsa が FL11_0 必須か、tessellation を実際に使うかは [未検証]。ただし FL10_1 申告では起動を拒む DX11 ゲームが一般に多い [推測]）
- drawIndirectFirstInstance, logicOp, vertexPipelineStoresAndAtomics（FL11_1 相当）
- transformFeedback + geometryStreams（stream-output。無くても起動はするが SO 使用箇所で失敗）
- vertexAttributeInstanceRateDivisor / ZeroDivisor、customBorderColors、shaderStencilExport、depthBounds、pipelineStatisticsQuery、wideLines / largePoints
- フォーマット: BC1〜BC7（textureCompressionBC 前提）の sampled / color attachment / depth-stencil 各用途、D24S8 / D32F / D32FS8、R16F/RG16F/RGBA16F、SRGB 系。申告は Mac 側 format properties の実測転記が原則
- MSAA: framebufferColorSampleCounts / DepthSampleCounts に最低 4x（できれば 8x）。D3D11.1 は 16x を要求するが DXVK は最高対応数へフォールバックする [事実: Wiki]
- 上限値: maxImageDimension2D ≥ 8192（できれば 16384）、maxFramebufferWidth/Height 同等、maxColorAttachments ≥ 8、maxVertexInputBindings ≥ 16、maxPerStageResources は D3D11 相当（128 SRV 等）を満たす値。いずれも Mac 実測を超えて申告しない

### 申告しない方がよいもの（初期）
- sparse 系（tiled resources）: 申告すると FL12_0 として扱われ、ゲームが sparse 前提の経路を選ぶ。Mac 側・ネットワーク越しの sparse binding 実装は重い [推測]
- conservative rasterization / fragment shader interlock（FL12_1）: Mac 側に無いなら申告しない
- present_wait / present_timing / swapchain_maintenance1 等の表示系任意拡張: 表示が Mac 側である間は意味論が一致しない
- shaderFloat64: D3D11 の double 精度は任意機能。Mac 側に無ければ false のまま

### geometryShader 問題への対処案 [推測・未検証]
1. Mac 側（KosmicKrisp）が geometryShader を申告するなら問題なし（要実測、§6）。
2. 申告しない場合、選択肢は (a) DXVK フォークで geometryShader の必須条件を緩和し、GS を使わないゲームだけ通す（zlib ライセンスで改変可、§7）、(b) 仮想 ICD / Mac 側で GS を compute シェーダへ変換してエミュレーションする、(c) 対象ゲームを GS 不使用のものに絞る。Assetto Corsa が GS / stream-output を使うかは [未検証] で、要調査。

---

## 6. KosmicKrisp / MoltenVK が満たすか不明な点（vulkaninfo 確認項目）

### 既に分かっていること
- [事実] Khronos は MoltenVK を deprecated とし、Apple Silicon では KosmicKrisp（macOS Vulkan SDK 同梱 / Mesa ビルド）を推奨。MoltenVK は Intel Mac / iOS 向けに残る。
- [事実] MoltenVK は Vulkan 1.4 の「ほぼ完全なサブセット」で `VK_KHR_portability_subset` を申告。Runtime User Guide の拡張一覧には maintenance5/6/7/8/9、load_store_op_none、robustness2、depth_clip_enable、descriptor_indexing、scalar_block_layout、fragment_shader_interlock、shader_stencil_export、vertex_attribute_divisor、present_wait、swapchain_maintenance1 等が**有る**。
- [事実] 同一覧に**無い**もの: `VK_EXT_transform_feedback`、`VK_EXT_graphics_pipeline_library`、`VK_EXT_descriptor_heap`、`VK_EXT_conservative_rasterization`、`VK_KHR_maintenance10/11`、`VK_KHR_unified_image_layout`、`VK_EXT_attachment_feedback_loop_layout`。よって MoltenVK は必須拡張のうち transform feedback 以外は概ね揃う見込みだが、feature レベル（geometryShader 等）は一覧からは分からない。
- [未検証] KosmicKrisp の拡張・feature・上限値の一切。Mesa 系の本格ドライバである分 MoltenVK より広い可能性があるが、Metal の物理的制約（GS / SO ステージ無し）をエミュレーションでどこまで埋めているかは実測まで不明。

### vulkaninfo で確認すべき項目（両ドライバ共通、M2 実機）
`vulkaninfo --json` 等で全量保存し、以下を表にすること。

**デバイス基本**
- `apiVersion`（1.3 / 1.4 のどちらを申告するか）、`deviceName`、`driverName`、`driverInfo`、`driverID`
- `VK_KHR_portability_subset` の有無と、その features（`triangleFans`, `pointPolygons`, `imageViewFormatReinterpretation` 等）

**必須拡張の有無**（§2）
- VK_EXT_depth_clip_enable / VK_KHR_maintenance5 / VK_KHR_maintenance6 / VK_KHR_load_store_op_none / VK_EXT_robustness2 / VK_EXT_transform_feedback / VK_KHR_swapchain

**必須 features の真偽**（§3 全項目。特に以下）
- `geometryShader` ← 最重要。false なら §5 の対処案が必須になる
- `tessellationShader`、`robustBufferAccess`、`samplerAnisotropy`、`textureCompressionBC`、`fragmentStoresAndAtomics`、`shaderInt64`、`shaderInt16`
- `descriptorIndexing` と付随 4 項目（descriptorBindingSampledImageUpdateAfterBind / UpdateUnusedWhilePending / PartiallyBound / runtimeDescriptorArray）
- `bufferDeviceAddress`、`scalarBlockLayout`、`timelineSemaphore`、`dynamicRendering`、`synchronization2`、`inlineUniformBlock`、`subgroupSizeControl`、`computeFullSubgroups`
- `robustBufferAccess2`、`nullDescriptor`、`depthClipEnable`、`maintenance5`、`maintenance6`
- 任意側: `transformFeedback`、`geometryStreams`、`logicOp`、`vertexPipelineStoresAndAtomics`、`drawIndirectFirstInstance`、`sparseBinding` 一式、`shaderFloat64`

**上限値（limits / properties）**
- `maxPushConstantsSize`（256 以上か）
- descriptor indexing 上限: `maxPerStageDescriptorUpdateAfterBindSamplers/SampledImages/StorageImages/StorageBuffers/UniformBuffers`、`maxDescriptorSetUpdateAfterBind*`、`maxUpdateAfterBindDescriptorsInAllPools`
- `maxPerStageResources`、`maxPerStageDescriptorSamplers/SampledImages/StorageBuffers/UniformBuffers`、`maxDescriptorSetSamplers/SampledImages`
- `maxImageDimension2D`、`maxFramebufferWidth/Height`、`maxColorAttachments`、`maxVertexInputBindings`、`maxVertexInputAttributes`
- `framebufferColorSampleCounts` / `framebufferDepthSampleCounts` / `framebufferStencilSampleCounts` / `sampledImageColorSampleCounts`
- `maxSamplerAnisotropy`、`maxTessellationGenerationLevel`、`maxGeometryOutputVertices`（GS 有る場合）
- subgroup: `subgroupSize`、`supportedStages`、`supportedOperations`、`minSubgroupSize` / `maxSubgroupSize`
- `maxBufferSize`、`maxInlineUniformBlockSize`、`maxTimelineSemaphoreValueDifference`
- `timestampPeriod`、queue families（graphics/compute/transfer の構成と `timestampValidBits`）

**メモリ・フォーマット**
- memory heaps / types（統合メモリの申告方法、DEVICE_LOCAL + HOST_VISIBLE の有無、heap サイズ）
- format properties: BC1〜BC7、D24_UNORM_S8_UINT / D32_SFLOAT / D32_SFLOAT_S8_UINT、R16G16B16A16_SFLOAT、R8G8B8A8_SRGB 等の optimalTilingFeatures

---

## 7. ライセンス [事実]

- DXVK は **zlib/libpng license**（リポジトリ `LICENSE` で確認。GitHub 表示も zlib）。使用・改変・再配布が自由で、条件は「起源を偽らない」「改変版である旨を明示する」「ソース配布時にライセンス表示を除去・改変しない」こと。商用利用も可。
- [推測] したがって §5 の「DXVK フォークで必須条件を緩和」案はライセンス上問題ない。フォークを配布する場合は改変明示と LICENSE 同梱が必要。

---

## 出典

- DXVK リポジトリ（README / LICENSE / RELEASE 3.2.1）: https://github.com/doitsujin/dxvk
- DXVK Wiki「Driver support」（3.x / 1.10.3 要件、必須・任意拡張）: https://github.com/doitsujin/dxvk/wiki/Driver-support
- DXVK Wiki「Windows」: https://github.com/doitsujin/dxvk/wiki/Windows
- DXVK Wiki「Feature support」: https://github.com/doitsujin/dxvk/wiki/Feature-support
- DXVK ソース（master 882df46 / v2.7 / v1.10.3 タグ）: `src/dxvk/dxvk_device_info.cpp`（必須 feature 表・互換性チェック）、`src/dxvk/dxvk_instance.h`（DxvkVulkanApiVersion）、`src/dxvk/dxvk_limits.h`（MaxTotalPushDataSize=256）、`src/d3d11/d3d11_device.cpp` / `d3d11_features.cpp`（FL 判定・SO 要件）、`VP_DXVK_requirements.json`（公式プロファイル）
- MoltenVK リポジトリ（deprecated 告知・KosmicKrisp 推奨）: https://github.com/KhronosGroup/MoltenVK
- MoltenVK Runtime User Guide（対応拡張一覧）: https://github.com/KhronosGroup/MoltenVK/blob/main/Docs/MoltenVK_Runtime_UserGuide.md

注: KosmicKrisp の詳細機能、Assetto Corsa の FL / GS / SO 使用状況、Mac M2 実機の vulkaninfo は本調査で一次確認に至らず [未検証] と明記した。既存調査 `research-graphics-stack.md` §1・§4 の「transform feedback が現行 DXVK の必須拡張で壁になる」という記述は、Wiki 記載に基づくものとしては正しいが、ソースの起動チェック上は任意であることが本調査で判明した（§2 注記）。既存ファイルは変更していないため、親側で整合を取ること。
