# VKD3D-Proton v3.2 要件 × M2/MoltenVK 実測 突き合わせ（2026-12-20、DX12レーンA）

凡例: **[事実]** = ソース/実機JSONで確認、**[推測]** = 設計上の推論、
**[未検証]** = 実機で未確認。行番号は VKD3D-Proton v3.2 無改変ソース
（`libs/vkd3d/` 配下、パッチ適用前）のもの。

## 0. 結論（先に判定）

- **[事実] 無改変 VKD3D-Proton v3.2 は M2/MoltenVK 申告のデバイスを
  4 件の硬い必須チェックで拒否する**: transform feedback queries、
  single-texel alignment、robustBufferAccess2、nullDescriptor（§3）。
- **[事実] 驚くほど多くの要件は M2 が満たしている。** 特に
  descriptor indexing の UpdateAfterBind 上限は sampled images /
  storage images / storage buffers / uniform buffers とも
  **ちょうど 1,000,000** で、VKD3D の最低値（D3D12 Tier 2 ヒープ
  1,000,000）を満たす。push descriptor、maintenance5/6、
  vertex attribute divisor、samplerMirrorClampToEdge、
  shaderDrawParameters、bufferDeviceAddress、timeline semaphore、
  dynamic rendering、synchronization2、scalar block layout も有り。
  2026-12-19 時点の「descriptor 上限が届かない可能性が高い」という
  推測（cyberpunk-verdict.md）は実測で否定された。
- **[事実] 緩和パッチ（vkd3d-patches/0001）で上記 4 件を任意化し、
  sampler ヒープを Vulkan 上限 1024 に clamp したフォーク DLL の
  Windows x64 クロスビルドに成功した**（§6）。実機ロードは未検証。
- **[推測・未検証] 「DX12 初期化到達」は条件付きで見込みがあるが、
  まだ証明されていない。** 壁は順に:
  1. 現行仮想 ICD の申告が不足している（§7）。これが今日の第一の壁で、
     MoltenVK 自体の能力とは別問題。ICD 申告を実測値まで拡張すれば
     越えられる性質のもの。
  2. nullDescriptor 無しで VKD3D が通常の descriptor heap 初期化時に
     null descriptor を書き込む（§4.5）。MoltenVK がこれを拒否/
     無視/クラッシュのどれにするか未検証で、正しく動かすには
     ダミーリソース代替が要る。これが本丸。
  3. 1,000,000 個級 descriptor set layout の生成が MoltenVK
     （argument buffer 実装）で実際に通るか未検証（§4.1）。
- **[事実] 申告できる D3D12 feature level は FL11_0 止まり**
  （logicOp=False で FL11_1 不可、sparse 無しで tiled resources
  tier 不足のため FL12_0 不可。device.c:9795-9806）。
  FL12_0 以上を最低要件にするタイトルはデバイス作成時点で拒否される。
  Cyberpunk 2077 級の判定は従来通り「無理」で変わらない
  （ホスト CPU/RAM の問題も含む。cyberpunk-verdict.md 参照）。
  狙えるのは FL11_0 で起動し、GS / stream output / mesh shader /
  RT を使わない DX12 タイトル・自作アプリに限られる。

## 1. 入力（公式取得・ライセンス・sha256）

| 入力 | 取得元 | 固定版 | sha256 / commit |
|---|---|---|---|
| VKD3D-Proton ソース | github.com/HansKristian-Work/vkd3d-proton.git | tag v3.2（2026-12-04 リリース、最新安定版） | commit `16ff748bd71a8662ac993fdf66f79370357608c4` |
| 公式リリース tarball | 同 releases/download/v3.2/vkd3d-proton-3.2.tar.zst | 3.2（x64/x86 無改変 DLL 同梱、A/B 比較用） | `48c7bec7ce0846d045d97998a66a9d1a34bc7643ef6dae75a3cb81e810d08d9b`（5,739,576 bytes） |
| M2 実測 | `VP_VULKANINFO_Apple_M2_0_2_2210.json`（悠雅の Mac 実機、MoltenVK 1.4.2、api 1.4.357） | 2026-12-19 取得 | docs/vulkaninfo-m2-verdict.md 参照 |

- ライセンス: **LGPL-2.1-or-later**（COPYING）。LICENSE / COPYING /
  AUTHORS をソース・成果物（`vkd3d-fork/artifacts/`）双方に保持し、
  成果物は改変版と明記する。配布する場合は LGPL の条件
  （改変ソースの提供等）に従うこと。
- ソース・ビルド・成果物は git 外の `vkd3d-fork/`（`.gitignore` 追加済み）。
  submodule: dxil-spirv `7ce4a2d`（dxbc-spirv `ffb2ce3`、
  SPIRV-Cross `c8eacd0`、SPIRV-Tools `ce1291d`）、
  Vulkan-Headers `ee2ec5f` (v1.4.362)、SPIRV-Headers `f88a2d7`。
- 再現: `python3 tools/build_vkd3d_fork.py`（`--dry-run` で手順表示）。
  ツールチェーンは DXVK フォークと共通（llvm-mingw 20261215 ucrt +
  glslang 16.7.0 + Meson 1.12.1/Ninja 1.13.2、sudo 無し）。

## 2. VKD3D-Proton v3.2 が要求するもの（ソース列挙）

要件の正は3層ある。混同しないこと。

### 2.1 硬い必須チェック（満たさないとデバイス作成が E_INVALIDARG で失敗）

`vkd3d_init_device_caps()`（device.c）と bindless 初期化（state.c）:

| # | 要件 | 場所 | M2 実測 | 判定 |
|---|---|---|---|---|
| 1 | Vulkan API ≥ 1.3（loader・物理デバイス両方） | include/vkd3d.h:53、device.c:678,2833 | 1.4.357 | OK |
| 2 | `vertexAttributeInstanceRateDivisor` + `...ZeroDivisor` | device.c:2589 | 両方 True（VK_EXT/KHR_vertex_attribute_divisor 有り） | OK |
| 3 | `transformFeedbackQueries` property | device.c:2595 | VK_EXT_transform_feedback 無し → False | **不足** |
| 4 | single-texel alignment（storage/uniform 両方、または alignmentBytes==1） | device.c:2601-2614 | 両方 False、alignmentBytes=16 | **不足** |
| 5 | `samplerMirrorClampToEdge` | device.c:2714 | True | OK |
| 6 | `robustBufferAccess2` + `robustImageAccess2` | device.c:2718 | False / True | **不足**（buffer 側） |
| 7 | `nullDescriptor` | device.c:2725 | False | **不足** |
| 8 | `shaderDrawParameters` | device.c:2736 | True | OK |
| 9 | `VK_KHR_push_descriptor` 拡張 | device.c:2742 | 有り（spec 2、maxPushDescriptors=287） | OK |
| 10 | `maintenance5` + `maintenance6` feature | device.c:2749 | 両方 True | OK |
| 11 | descriptor indexing 一式: `descriptorIndexing`、`shaderStorageTexelBufferArrayNonUniformIndexing`、`shaderStorageImageArrayNonUniformIndexing`、`descriptorBindingVariableDescriptorCount` | state.c:8295 | 全て True（他もほぼ全て True、§4.1） | OK |
| 12 | legacy 経路時: per-stage UpdateAfterBind 上限（sampled/storage image、storage buffer）≥ 1,000,000 | state.c:8148-8157 | 全てちょうど 1,000,000 | OK（余裕ゼロ） |

### 2.2 Vulkan Profile「baseline」（FL11_0 最低ライン、VP_D3D12_VKD3D_PROTON_profile.json）

プロファイルは「デバイスを作るための最低ライン」を名乗るが、
ソースの硬いチェックより広い（＝プロファイル不足でも起動はしうる）。
M2 の不足は次の通り **[事実]**:

- 拡張: `VK_EXT_custom_border_color`、`VK_EXT_depth_clip_enable`、
  `VK_EXT_transform_feedback`、`VK_EXT_dynamic_rendering_unused_attachments`
  （他 7 拡張は有り: push_descriptor、swapchain、calibrated_timestamps、
  maintenance5/6、robustness2、vertex_attribute_divisor）
- feature: customBorderColors(+WithoutFormat)、depthClipEnable、
  robustBufferAccess2、nullDescriptor、transformFeedback、geometryStreams、
  drawIndirectCount、geometryShader、pipelineStatisticsQuery、
  shaderCullDistance、dynamicRenderingUnusedAttachments
  （descriptor indexing 系・Vulkan 1.1〜1.3 系・core の他項目は全て True）
- property: maxCustomBorderColorSamplers、transformFeedbackQueries、
  storage/uniformTexelBufferOffsetSingleTexelAlignment
- limits（fl_11_0_properties）: UpdateAfterBind 1,000,000×3 はちょうど充足、
  robustBufferAccessUpdateAfterBind=True

### 2.3 任意（無くてもデバイス作成は通る。劣化・機能欠落のみ）

device.c の optional_device_extensions（約90種）全てが任意扱いで、
有れば有効化、無ければフォールバックする。M2 に無い主なものと影響は §4・§5。

## 3. 不足項目の確定リスト（M2 実測との突き合わせ）

### 3.1 硬い必須で不足（パッチ対象）— 4件

1. **transformFeedbackQueries**（VK_EXT_transform_feedback 無し）
2. **single-texel alignment**（storage/uniform とも alignmentBytes=16）
3. **robustBufferAccess2**（robustImageAccess2 は True、core robustBufferAccess も True）
4. **nullDescriptor**

加えて硬いチェックは無いが実質の壁になる limits 不足が1件:

5. **sampler UpdateAfterBind 上限 1024**（maxDescriptorSetUpdateAfterBindSamplers /
   maxPerStageDescriptorUpdateAfterBindSamplers とも 1024）。
   legacy 経路は D3D12 最低値 2048 個の sampler set layout を作るため
   （device.c:9360、state.c:7437-7453）、上限超過の layout 生成になる。
   maxSamplerAllocationCount も 1024（こちらは警告のみで作成は試みる。
   resource.c:8497,8568）。

### 3.2 baseline 不足だがソースでは任意 — 劣化として受ける

custom border color / depth clip enable / dynamic rendering unused
attachments / drawIndirectCount / geometryShader / shaderCullDistance /
pipelineStatisticsQuery（詳細 §5）。

### 3.3 上位 tier の不足（FL・SM・機能申告が下がるだけ）

- FL11_1: logicOp=False → 不可。**申告 FL は 11_0**
- FL12_0: sparse 一式 False（tiled resources tier 不足）、
  samplerFilterMinmax=False → 不可
- FL12_1: VK_EXT_conservative_rasterization 無し（ROV 用
  fragment_shader_interlock は有り）
- FL12_2: ray tracing 一式・mesh shader・fragment shading rate・
  depthBounds 無し → 不可
- SM 6.6: shaderBuffer/SharedInt64Atomics=False、
  VK_EXT_shader_image_atomic_int64・VK_KHR_compute_shader_derivatives 無し
  （shaderInt8、shaderIntegerDotProduct は有り。sampler feedback tier は
  shader image int64 atomics が無いため NOT_SUPPORTED）
- optimal performance: descriptor buffer / mutable descriptor type /
  graphics pipeline library / shader module identifier 無し（§4.2, 4.3）

## 4. 個別判定（指定項目）

### 4.1 descriptor indexing / UpdateAfterBind 上限

- **[事実] feature はほぼ全て True**: descriptorIndexing、
  shader*ArrayNonUniformIndexing 全種、descriptorBinding*UpdateAfterBind
  全種（uniform buffer 含む）、PartiallyBound、VariableDescriptorCount、
  runtimeDescriptorArray、UpdateUnusedWhilePending。
- **[事実] 上限**: maxPerStageDescriptorUpdateAfterBind{SampledImages,
  StorageImages, StorageBuffers, UniformBuffers} = 1,000,000、
  maxDescriptorSetUpdateAfterBind{同} = 1,000,000、
  maxPerStageUpdateAfterBindResources = 1,000,000、
  maxUpdateAfterBindDescriptorsInAllPools = 1,073,741,824。
  VKD3D の最低値 1,000,000 をちょうど満たす（余裕ゼロ）。
- **[事実] maxDescriptorSetSampledImages=1280 は非 UpdateAfterBind の
  上限**であり、legacy bindless 経路は UPDATE_AFTER_BIND フラグ付き
  layout を使う（state.c:7449-7453）ため、こちらは律速にならない想定。
  ただし host 側 set layout や push descriptor 等、非 UAB 経路で
  1280 / maxPerStageDescriptorSampledImages=256 /
  maxPerSetDescriptors=1212（maintenance3）が効く場面はあり得る **[未検証]**。
- **[推測・未検証] 集約上限が未確認**: legacy 経路は mutable 無しだと
  sampler + CBV + SRV(buffer/image) + UAV(buffer/image) + raw SSBO の
  7 set を作り（minStorageBufferOffsetAlignment=16 ≤ 16 なので raw SSBO
  有効、state.c:7770）、root signature によって static sampler set /
  root descriptor set が加わって最大 9 set になり得る。
  maxBoundDescriptorSets=8 を超えると root signature 作成が
  E_INVALIDARG で失敗する（state.c:339-344）。また各 set 1,000,000 個級
  layout の同時バインドが maxPerStageUpdateAfterBindResources=1,000,000
  とどう整合するか、MoltenVK の argument buffer 実装が
  1,000,000 個 sampled image の set layout 生成・pool 確保を
  実際に通すかは未検証。**ここは Mac 実機で小さな Vulkan プローブを
  書いて layout 生成だけ試すのが最安の検証**（§8）。

### 4.2 descriptor buffer（VK_EXT_descriptor_buffer）

- **[事実] 無し。任意項目**。有れば descriptor buffer 経路、
  無ければ legacy descriptor set 経路にフォールバックする
  （resource.c:11288、state.c:7441-7453）。性能面の不利のみで、
  初期化の壁にはならない。ただし legacy 経路こそが
  nullDescriptor 前提の書き込み（§4.5）と sampler 上限（§3.1-5）に
  直面する。

### 4.3 descriptor heap（VK_EXT_descriptor_heap）/ mutable descriptor type

- **[事実] 両方無し。任意項目**。v3.2 で descriptor heap がデフォルトに
  なったが、feature が無ければ legacy 経路へ落ちる
  （state.c:7957,8305-8307）。mutable descriptor type が無いため
  CBV/SRV/UAV が別 set になり、set 数圧力（§4.1）が増える。
  性能・set 数の不利のみ。

### 4.4 mesh shader（VK_EXT_mesh_shader）

- **[事実] 無し。任意項目**。mesh shader tier は NOT_SUPPORTED 申告
  （device.c:9286-9293）、mesh を使う root signature / PSO は使えない。
  mesh shader 必須タイトルは対象外。それ以外に影響なし。

### 4.5 robustness2 / nullDescriptor

- **[事実] VK_EXT_robustness2 拡張自体は有り**（KHR 版も）。
  robustImageAccess2=True、robustBufferAccess2=False、nullDescriptor=False。
  core robustBufferAccess=True、robustBufferAccessUpdateAfterBind=True。
- **[事実] nullDescriptor 前提は深い**。legacy 経路は
  descriptor heap 初期化時に全 descriptor をゼロ初期化する null 書き込みを
  自動発行し（resource.c:9608-9645,9691-9725）、明示的 null CBV/SRV/UAV、
  型跨ぎ差し替え時の消去、null テンプレート（resource.c:10011-10043）等、
  通常運用で VK_NULL_HANDLE の descriptor 書き込みが常態化している。
  PARTIALLY_BOUND フラグは未使用 descriptor の放置を許すだけで、
  明示的 null 書き込みを合法化しない。
- **[未検証] MoltenVK が null 書き込みをどう扱うか**（拒否/無視/
  クラッシュ/誤描画）。DXVK 側の同種問題
  （dxvk-fork-plan.md「nullDescriptor の代替」）と同じ本丸で、
  VKD3D 側は heap 初期化の自動書き込みがある分さらに広い。
- **[実装済み・実機未検証] ICD 側ダミー代替（2026-12-20 レーンE）**。
  仮想 ICD の descriptor update（vkUpdateDescriptorSets /
  WithTemplate / Copy 経由）で null 書き込み（pImageInfo/
  pBufferInfo/pTexelBufferView が NULL、imageView/buffer/
  bufferView が VK_NULL_HANDLE、解決不能ハンドル）を検出し、
  予約ダミーハンドル（1x1 マゼンタテクスチャ / 256B ゼロバッファ）
  へ差し替えて Mac へ転送する。Mac 側でも resource 0・未バインド
  参照はマゼンタ/ゼロへ劣化しフレームを落とさない。つまり
  MoltenVK へは null descriptor が渡らない設計。詳細と DX12
  コマンド経路監査は docs/dx12-command-path-audit.md。Windows
  実機（VKD3D 経由）と Mac GPU 実描画は未検証。
- **[推測] robustBufferAccess2 欠落**は範囲外バッファアクセスの
  保証後退。dxil-spirv の offset buffer 変換は境界チェック失敗時に
  意図的に範囲外インデックスを生成して robustness に頼る箇所がある
  （dxil_buffer.cpp:595-630）。境界跨ぎアクセスで誤読/誤書の可能性。

### 4.6 transform feedback

- **[事実] 無し**。硬いチェックは transformFeedbackQueries のみ。
  下流は比較的素直にガードされている: stream output PSO 作成は
  E_NOTIMPL（state.c:5693-5698）、SOSetTargets は何もせず戻る
  （command.c:15230-15234）、buffer usage の TF ビットは拡張ゲート
  （resource.c:5252）。ただし SO statistics query
  （device.c:3693、command.c の EXT query 呼び出し）と
  barrier の TF stage/access マスク（command.c:6375-6377 等）は
  別途到達し得る **[未検証]**。
- 判定: SO を使わないタイトルなら緩和で問題なし。SO 使用タイトルは
  PSO 作成失敗で起動不可（正直な失敗）。

### 4.7 その他 limits

- maxPushConstantsSize=4096（要件 256 以上）OK、maxPushDescriptors=287 OK
- maxBoundDescriptorSets=8（§4.1 の set 数問題）
- maxVertexInputAttributes/Bindings=31、maxColorAttachments=8、
  MSAA 最大 4x（framebuffer/sampled image とも 1/2/4）
- subgroup: size 32（min 4 / max 32）、operations は
  BASIC/VOTE/ARITHMETIC/BALLOT/SHUFFLE/SHUFFLE_RELATIVE/CLUSTERED/
  QUAD/ROTATE 系まで有り。supportedStages は tessellation-control /
  fragment / compute のみ（vertex / tessellation-evaluation 無し）。
  VKD3D の SM 判定は compute+fragment を要求するのでこの点は通る
  （device.c:9894-9907）。VS での wave ops 挙動は未検証。
  requiredSubgroupSizeStages は空（subgroupSizeControl /
  computeFullSubgroups は True）。
- minStorageBufferOffsetAlignment=16、minUniformBufferOffsetAlignment=16
  → raw SSBO 経路有効、SSBO offset buffer 有効。
- shaderOutputViewportIndex / shaderOutputLayer 両方 True
  → meta pipeline が geometry shader を使わない経路を選べる
  （meta.c:1500-1513）。GS 無しでも内部処理で詰まらない見込み **[推測]**。
- queue family: graphics+compute+transfer が 4 本。専用 compute/copy
  family は無いが必須ではない想定 **[未検証]**。
- memory properties はプロファイル JSON に含まれず未確認。
  MoltenVK の unified memory 申告と VKD3D の heap 種別判定
  （ReBAR / GPU upload heap 等）の整合は未検証。

## 5. 緩和パッチ（vkd3d-patches/0001-relax-required-features-m2.patch）

対象: `libs/vkd3d/device.c` のみ、+32/-8 行。LGPL-2.1-or-later、
改変版であることをコメントに明記。

| 変更 | 内容 | 緩和時に壊れる/劣化する範囲（正直な記載） |
|---|---|---|
| transformFeedbackQueries チェック緩和 | ERR+E_INVALIDARG → WARN で継続 | SO PSO は E_NOTIMPL、SOSetTargets は無効。SO statistics query / TF barrier マスクの到達可否は未検証。SO 不使用なら影響なし |
| single-texel alignment チェック緩和 | 同上 | typed buffer view の offset が 16B 境界に合わない場合、view 作成失敗または誤読の可能性。既存の typed offset buffer 量子化（resource.c:6249-6305）が多くを吸収する見込みだが完全ではない **[未検証]** |
| robustBufferAccess2 チェック緩和 | 同上（robustImageAccess2 含む複合チェック全体を WARN 化） | 範囲外バッファアクセス保証が core robustBufferAccess に後退。境界跨ぎ読み書きで誤動作し得る |
| nullDescriptor チェック緩和 | 同上 | VKD3D 側に代替は無いが、仮想 ICD 側で null 書き込みをダミーリソースへ差し替える代替を実装済み（2026-12-20 レーンE、§4.5、実機未検証）。実 MoltenVK へ直接 null を書く経路では依然クラッシュ/誤描画の可能性 |
| sampler ヒープ clamp | legacy 経路の sampler 最大数を min(2048, maxDescriptorSetUpdateAfterBindSamplers) に | M2 では 1024。1024 超の shader-visible sampler heap 要求は作成時 E_INVALIDARG（resource.c:10268-10275）。D3D12 最低値 2048 を下回る申告になる（MaxSamplerDescriptorHeapSize=1024）。layout 生成の上限超過は回避できる見込み |

緩和しなかったもの（意図的）:
- push descriptor / vertex attribute divisor / maintenance5/6 /
  samplerMirrorClampToEdge / shaderDrawParameters /
  descriptor indexing 一式: M2 実測では満たしているので緩和不要。
  現行 ICD が申告していない分は ICD 側で申告・実装すべきもの（§7）で、
  フォーク側で隠すと下流が前提崩壊する。
- geometryShader / shaderCullDistance / depthClipEnable /
  customBorderColor / dynamicRenderingUnusedAttachments /
  drawIndirectCount / pipelineStatisticsQuery: ソースで既に任意扱い。
  影響はそれぞれ: GS PSO は Vulkan pipeline 作成で失敗する見込み
  （state.c:5412,6967。エミュレーションなし）、SV_CullDistance 使用
  シェーダは SPIR-V CapabilityCullDistance を要求して失敗、
  DepthClipEnable=False 時は depth clamp で代替され深度意味論が
  完全一致しない（state.c:3740,3770-3780）、カスタム border color は
  transparent black に落ちる（resource.c:8434-8441）、
  unused attachments は「正しい動作に必要」と上流が警告する項目で
  attachment 不一致時の描画誤りの可能性（device.c:1624-1631）、
  count buffer 付き ExecuteIndirect は実行されずに落ちる
  （command.c:18852-18856）、pipeline statistics query は使えない。

## 6. クロスビルド結果（2026-12-20 実測）

- **[事実] 成功**。217 ターゲット、警告のみ。llvm-mingw clang 23.1.8
  （ucrt）、Meson 1.12.1 / Ninja 1.13.2、glslangValidator 16.7.0、
  widl は llvm-mingw 同梱版。`--buildtype release -Denable_tests=false`。
- 成果物 `vkd3d-fork/artifacts/`（git 外）:
  - `d3d12.dll` 487,424 bytes、PE32+ x86-64 (0x8664)、
    sha256 `972dd95099d736c2d2e2ee6431a1c6cef86a44d353ff150da3233bff07616bf1`、
    export: D3D12CreateDevice / D3D12GetDebugInterface /
    D3D12SerializeRootSignature 等 8 件
  - `d3d12core.dll` 6,483,968 bytes、PE32+ x86-64、
    sha256 `cb9b873b5399a447a82592ee2f3e361acc6cd3f79349e2093215bd6b718eeadf`、
    export: D3D12GetInterface / D3D12SDKVersion
  - LICENSE / COPYING / AUTHORS 同梱
  - import は KERNEL32/ADVAPI32/GDI32/VERSION、ucrt（api-ms-win-crt-*）、
    dxgi.dll のみ。追加ランタイム同梱不要な見込み（実機ロード未検証）
- **[事実] dxgi.dll は VKD3D-Proton ではビルドされない。**
  d3d12core.dll が dxgi.dll を import する構成で、DXGI 実装は
  DXVK フォーク版（dxvk-fork/artifacts/dxgi.dll）か Windows システム
  dxgi が供給する（Proton の標準構成）。公式リリース tarball も
  d3d12.dll + d3d12core.dll のみ（x64: 151,566 / 6,721,550 bytes）。
- Windows 実機ロード・初期化は**未検証**。

## 7. 現行仮想 ICD とのギャップ（初期化到達の第一の壁）

> **2026-12-20 更新（レーンD）**: 本節のギャップは解消した。実測
> デバイス拡張129種中127種を実測 specVersion で申告し（push_descriptor、
> vertex_attribute_divisor、calibrated_timestamps 含む）、feature/
> property 構造体・形式プロパティを実測転記、関数入口57件追加。
> 不足4件（transformFeedbackQueries / single-texel / robustBufferAccess2 /
> nullDescriptor）は正直に False/無しのまま。詳細は
> docs/icd-extensions.md。Windows 実機での初期化到達は未検証。

**[事実]** 現行 ICD（icd/m2rg_icd.c、icd/icd_capabilities.json）の申告は
DXVK 向けに絞られており、VKD3D の硬いチェックをそのままでは通らない。
MoltenVK 実測では満たしているのに ICD が申告していないもの:

- デバイス拡張: 現行 6 種（robustness2、fragment_shader_barycentric、
  load_store_op_none、maintenance5/6、swapchain）のみ。
  VKD3D が必須/使用する push_descriptor、vertex_attribute_divisor、
  calibrated_timestamps 等が未申告 → push descriptor チェックで即失敗。
- Features2 / Properties2 の pNext 構造体: core、robustness2、
  maintenance5/6、Vulkan 1.1/1.2 properties、descriptor indexing
  properties の一部のみ。VKD3D が照会する Vulkan 1.2/1.3/1.4 features、
  vertex divisor features、texel alignment properties 等が
  ゼロのまま返る → divisor / texel alignment チェックで失敗
  （texel はパッチで緩和済みだが、実測値 16 を正直に申告すべき）。
- エントリポイント: vkCmdPushDescriptorSetKHR 等、VKD3D が
  vkGetDeviceProcAddr で引く関数群の実装・転送が未整備。
  descriptor set layout / pool / update、pipeline layout 等の
  記録・転送も DXVK 経路で必要な範囲から拡張が要る。

つまり順序としては、(1) ICD 申告を M2 実測値まで拡張し
（盛らない。不足 4 件は正直に False/無し）、(2) VKD3D が使う
エントリポイントの記録・転送を足し、(3) その上で無改変版の拒否ログ
（4 件のどれで落ちるか）とフォーク版の到達点を A/B 比較する、
が正しい進め方。フォーク DLL 単体では初期化到達を証明できない。

## 8. 判定まとめと次手

### 到達見込みがあるもの [推測・未検証]
- フォーク版 VKD3D + 申告拡張済み ICD で、FL11_0 の自作 DX12 アプリが
  D3D12CreateDevice を越えて descriptor heap / root signature /
  PSO 作成まで進むこと。根拠: 硬いチェックはパッチで全て越えられ、
  descriptor indexing 上限・push descriptor 等の土台は実測で充足。
  ただし §4.1 の layout 集約上限と §4.5 の null 書き込み挙動が
  未検証のため「見込み」であって保証ではない。

### 壁として残るもの
- nullDescriptor ダミーリソース代替は ICD 側に実装済み
  （2026-12-20 レーンE、§4.5）。残る壁は実機検証と、
  binding 0/1 以外・複数 set・配列要素・storage 系 descriptor を
  実行できない受信側固定レイアウト（docs/dx12-command-path-audit.md）
- 1,000,000 個級 descriptor set の MoltenVK 実挙動
- maxBoundDescriptorSets=8 に対する set 数（最大 9 になり得る）
- FL11_0 止まり（FL12 必須タイトルは対象外）、GS/SO/mesh/RT 不使用が前提
- ICD 側の申告拡張とエントリポイント転送（作業量は ICD レーン側）
- 性能: legacy descriptor set 経路 + LAN 転送。descriptor 更新量の
  多い DX12 タイトルでは帯域・同期往復が律速になる見込み **[推測]**

### 未検証リスト
- フォーク DLL の Windows 実機ロード、無改変版の実際の拒否文言
- MoltenVK での 1,000,000 個 UAB set layout 生成・pool 確保・
  null descriptor 書き込みの挙動（Mac 実機プローブで最安に確認可能）
- ICD 申告拡張後の VKD3D 初期化到達点（A/B ログ）
- memory properties / heap 種別判定、queue family 割り当て
- KosmicKrisp 実測（transform feedback / GS / nullDescriptor 等が
  埋まるかは依然未取得。埋まればパッチ自体が不要になる可能性）

### 次手の提案（優先順）
1. Mac 実機で Vulkan プローブ: 1,000,000 sampled images の UAB set
   layout 生成、sampler 1024/2048 layout、null descriptor 書き込み
   （vkUpdateDescriptorSets に VK_NULL_HANDLE）を MoltenVK で直接試す。
   結果で §4.1/4.5 の未検証が白黒つく。
2. ICD 申告を実測値まで拡張（push_descriptor、vertex_attribute_divisor、
   calibrated_timestamps、Vulkan 1.2〜1.4 features/properties 転記）。
3. 自作 DX12 三角形アプリで無改変版 vs フォーク版の A/B ログ取得
   （DLL は exe 隣配置のみ、システム DLL 置換・アンチチート対象は禁止。
   VKD3D_DEBUG / VKD3D_CONFIG でログ有効化）。
4. ~~null descriptor ダミーリソース代替の実装~~ 実装済み
   （2026-12-20 レーンE）。次は実機 A/B での検証と受信側
   descriptor レイアウト拡張（複数 set/binding/storage）。
