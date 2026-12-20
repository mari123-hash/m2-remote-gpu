# DX12 (VKD3D-Proton) コマンド経路監査（レーン E）

2026-12-20 レーンE（branch `lane-null`）。監査は agy が実施し、
実装可能な不足は同レーンで追加した:

- **nullDescriptor 代替**: ICD descriptor update で null 書き込み
  （pImageInfo/pBufferInfo/pTexelBufferView が NULL、imageView/
  buffer/bufferView が VK_NULL_HANDLE、解決不能ハンドル）を予約
  ダミー（1x1 マゼンタテクスチャ / 256B ゼロバッファ）へ差し替え、
  接続ごとに一度 Mac へ転送。Mac 側でも resource 0・未バインド
  参照はマゼンタ/ゼロへ劣化しフレームを落とさない。転送不能な
  descriptor entry（BC 等）は DefineDescriptorSet から除外して
  劣化（従来は submit 全体が失敗）。
- **転送実行**: CopyBuffer(2)/FillBuffer/UpdateBuffer/
  ClearColorImage（base mip/layer のみ）/CopyImage(2)（単一
  region・offset0・mip0・同サイズ同形式）/CopyImageToBuffer(2)
  （単一 region・非 stride）をパス外バッチとして submit 順に
  受信側リソース表へ実行。CopyBufferToImage は従来どおり ICD
  setup upload が実行。barrier/event は単一キュー順実行の
  no-op として明示（skip 非計上）。
- **root constants**: push constants を 256B 累積し Mac Vulkan
  パイプラインレイアウトに range 常設 + vkCmdPushConstants
  （software は固定機能のため無視）。
- **DrawInstanced/ExecuteIndirect**: instance_count/
  first_instance、VB/IB offset を全経路へ。Draw(Indexed)Indirect
  (Count) は引数/カウントバッファを転送し受信側で展開
  （M2 drawIndirectCount=False のため GPU コマンドは使わない）。
- **compute dispatch**: 全面不可のまま（§3）。明示ログで skip。

以下はその実装込みの現時点ソースに対する監査表。実機
（Windows VKD3D / Mac MoltenVK・KosmicKrisp）では全て未検証。

- **監査対象**: worktree `lane-null`（基準 `f2450c8` + 同作業ツリー未コミット変更: `commands.py` op 26–32、`vk_commands.py` 転送・push constants・null ダミー、`server.py` / `software_renderer.py` / `mac_renderer.py` / `vulkan_ctypes.py`、`icd/m2rg_icd.c` null 代替・`setup_resources` 転送対象追加を含む現時点ソース）
- **前提・注意 [実機未検証]**: 本監査はソース静的分析のみ。Windows 実機での VKD3D-Proton ロード・ICD 記録、および Mac 実機（MoltenVK / KosmicKrisp）での `VulkanContext` 永続化・`vkCmdPushConstants`・転送・null ダミー描画は**いずれも実機未検証**であり、実機動作を主張しない。
- **参照範囲**: `VK_SUBMIT` opcode 1–48（`src/m2rg/vk_commands.py:435-484`）、`COMMAND_BATCH` opcode 1–32（`src/m2rg/commands.py:333-366`）、VKD3D-Proton v3.2 要件（`docs/vkd3d-requirements.md`）。

## 1. DX12 頻出操作 監査表

略記: **SW**=`SoftwareRenderer` (`src/m2rg/software_renderer.py`)、**VK**=`VulkanRenderer`/`VulkanContext` (`src/m2rg/mac_renderer.py`, `src/m2rg/vulkan_ctypes.py`)、**ICD**=`icd/m2rg_icd.c`。

| DX12 操作 | VKD3D 発行 Vulkan 命令 | Wire Op | ICD 記録 / `setup_resources` | `translate()` (`vk_commands.py`) | Receiver (SW / VK) | 判定・不足点 |
|---|---|---|---|---|---|---|
| **CopyResource** (Buf→Buf) | `vkCmdCopyBuffer` / `2` (+`UpdateBuffer`/`FillBuffer`) | **有** 15, 42 (16, 17) (`vk_commands.py:450-452,477`) | 記録可 (`m2rg_icd.c:4359,4745`)。`setup_resources` (:2981-2987) が op 15/16/17/42 の src/dst を `setup_buffer` | パス外で `_transfer_command` (:731-743,849-858) → `CopyBufferData` / `WriteBufferData` / `FillBufferData` | SW/VK 共通で `NullRenderer._transfer()` が Python `self.buffers` を更新 (`server.py:75-103`)。GPU `vkCmdCopyBuffer` なし | **部分対応 [未検証]**。CPU 由来バッファ間コピーは動作設計だが、GPU 側永続バッファ管理・GPU 生成データ間コピーは欠落 |
| **CopyResource** (Tex→Tex) | `vkCmdCopyImage` / `2` (状況により `BlitImage`/`ResolveImage`) | **有** 23, 43 (25, 26, 45, 46) (`vk_commands.py:458-461,478-481`) | 記録可 (`m2rg_icd.c:4365,4752`)。`setup_resources` (:2988-3004) が RGBA8/BGRA8 単一 mip のみ best-effort `setup_texture` | 単一 region・offset 0・mip 0 のみ `CopyTextureData` (:750-762)。部分・mip・複数 region・Blit・Resolve は **スキップ** | `NullRenderer._transfer()` が同一サイズ/フォーマットの `self.texture_data` を丸コピー (`server.py:118-130`)。GPU `vkCmdCopyImage` なし | **極限定 [未検証]**。RT/swapchain へ未反映、部分・mip・layer・圧縮/非8bit 形式・Blit/Resolve が欠落 |
| **CopyResource** (Buf→Tex) | `vkCmdCopyBufferToImage` / `2` | **有** 20 (`CopyBufferToImage2` は ICD が region 毎に op 20 展開 `m2rg_icd.c:4760-4772`) | 記録可 (`m2rg_icd.c:4372,4760`)。`setup_resources` (:3010-3032) が **単一 region・全幅全高・mip0/layer0・RGBA8/BGRA8** のみ staging `source` 記憶 | 明示 no-op (`:748-749`、ICD 事前 upload に依存) | `UploadTextureData` 経由でのみ SW デコード (`software_renderer.py:150-169`) / VK `vkCmdCopyBufferToImage` (`vulkan_ctypes.py:1299`) | **極限定 [未検証]**。複数 region・部分コピー・mip>0・array・BC/非8bit 形式・GPU 書き込み済みバッファからの転送不可 |
| **CopyResource** (Tex→Buf) | `vkCmdCopyImageToBuffer` / `2` | **有** 24, 44 (`vk_commands.py:459,479`) | 記録可 (`m2rg_icd.c:4379,4774`)。`setup_resources` (:2988-3004) が src テクスチャ（best-effort）と dst バッファを確立 | 単一 region・offset 0・mip 0・非 stride のみ `CopyTextureToBufferData` (:763-780)。他は **スキップ** | `NullRenderer._transfer()` が `self.texture_data` → `self.buffers` へコピー (`server.py:131-144`)。VK の `vkCmdCopyImageToBuffer` (:1433) はフレーム readback 専用 | **不可（実質機能不全）**。GPU 描画結果（RT）を読めず、Mac→Windows ICD `arena` への書き戻しプロトコルも欠落 (`vkMapMemory` に返らない) |
| **UAV barrier / リソース状態遷移** | `vkCmdPipelineBarrier2` / `vkCmdPipelineBarrier` (+`SetEvent2`/`WaitEvents2`) | **有** 12, 30, 48 (`vk_commands.py:447,465,483`)。`WaitEvents`/`2`, `SetEvent2`/`ResetEvent2` は **無し** | Barrier 12/30 は **配列本体を捨ててカウント数のみ送信** (`m2rg_icd.c:4434-4449`)。`WaitEvents`/`SetEvent2`/`ResetEvent2` はローカル `RECORD` のみで `WIRE` なし (`m2rg_icd.c:4662-4692`) | `_NOOP_RECORDS` として no-op 扱い（skip 非計上、`:787,835-836`） | SW/VK とも未実行（VK の `vkCmdPipelineBarrier` :1291,1308 はテクスチャ upload 固定用途のみ） | **no-op（GPU 同期は不可）**。単一パス順実行前提の暫定 no-op。GPU compute/UAV hazard や実レイアウト遷移にはバリア本体ワイヤー化＋GPU 発行が必須 |
| **Root Signature: Root Constants** | `vkCmdPushConstants` / `2` | **有** 10 (`vk_commands.py:445`) | 記録可 (`m2rg_icd.c:4520,4707` → WIRE 10)。ただし `vkCreatePipelineLayout` (:3657-3675) は `pushConstantRanges` を破棄 | 256B バッファへ累積し `SetPushConstants` 生成 (`:837-848`)。**`stages`/`layout` は破棄、256B 超は切り捨て** | **SW: 未実行** (`_render` が無視、`software_renderer.py:116-191`)。**VK**: `VK_SHADER_STAGE_ALL_GRAPHICS`・offset 0・最大 256B で `vkCmdPushConstants` (`vulkan_ctypes.py:1257-1262,1408-1416`) | **部分対応（VK のみ・[実機未検証]）**。SW 未対応、256B 固定上限（M2 は 4096B）、compute ステージ不可、`pipelineLayout` 側 range 未保持 |
| **Root Signature: Root Descriptors** (CBV/SRV/UAV) | `vkCmdPushDescriptorSetKHR` (+Template/`2KHR`) / dynamic offset 付き `vkCmdBindDescriptorSets` | **有** 38, 11 (`vk_commands.py:473,446`) | **致命的欠陥**: (1) `VK_KHR_push_descriptor` 未申告・`features14.pushDescriptor=0` (`m2rg_icd.c:976-980,1237-1240`)、(2) `vkCmdPushDescriptorSet*KHR` (:4817-4857) は **writes 本体を含めずヘッダ 4 値のみ WIRE 38 出力**、(3) op 11 は graphics set 0 先頭のみ `setup` | op 38 は **スキップ** (`:889`)。op 11 dynamic UBO のみ set 0 binding 0 を `BindUniformBufferRange` 化（`:678-707`、SSBO/SRV/UAV 不可） | `BindUniformBufferRange` は先頭 64B (mat4) のみ消費 (`commands.py:165-168`, `mac_renderer.py:229-231`, `vulkan_ctypes.py:1357`)。push descriptor 未実装 | **不可**。拡張申告（VKD3D 必須チェック項目）、push descriptor 本体ワイヤー化、任意サイズ CBV/SSBO/UAV 動的バインドが必要 |
| **Root Signature: Descriptor Tables 切替** (複数 set / binding / array) | `vkUpdateDescriptorSets` / `WithTemplate` + `vkCmdBindDescriptorSets` / `2` | **有** 11 + `COMMAND_BATCH` 22 (`DefineDescriptorSet`) | 記録可 (`m2rg_icd.c:4266,4693`)。ただし **`desc_pool` 全体上限 8,192** (`:1883`)・`pipe_layout.sets[4]` (`:1901`)・`setup_resources` は **`bind_point==0 && first==0` の `sets[0]` のみ送信** (`:3006-3008`)。null 書込はダミー置換 (`:2306-2374`) | `_descriptor_commands` (`:678-707`) が **graphics・`first==0`・`sets[0]`・`element==0`・binding 0 (UBO) / binding 1 (Texture) のみ**変換。set≥1・binding≥2・array element≥1・storage/texel/sampler 単体は **全スキップ** | SW/VK とも **set 0 の 2 スロット固定レイアウト** (`vulkan_ctypes.py:1021-1091`, `software_renderer.py:150-174`)。null はマゼンタ/ゼロへフォールバック | **極限定（実質不可）**。VKD3D legacy bindless（7–9 set・最大 1,000,000 要素、`docs/vkd3d-requirements.md:148-167`）と不整合。汎用 layout 転送・差分更新・プール拡張が必須 |
| **`SetGraphicsRootDescriptorTable`** | `vkCmdBindDescriptorSets` / `2` (+ ヒープオフセット用 `vkCmdPushConstants`) | **有** 11, 10 | op 11 は `first==0` の先頭 1 set のみ事前送信 (`m2rg_icd.c:3006-3008`)。`first > 0` でのテーブル切替や複数 set 同時バインドは未送信 | op 11 は `first != 0` で即スキップ (`:678-679`)。op 10 は 256B グラフィックス専用ブロックのみ | 上記 Descriptor Tables と同上（set 0 binding 0/1 固定、SW は push constants 無視） | **不可**。`firstSet > 0`・複数 set 切替・descriptor array indexing・sampler テーブル分離のすべてが欠落 |
| **Compute: パイプライン作成・バインド** | `vkCreateComputePipelines` + `vkCmdBindPipeline(COMPUTE=1)` | **有** 3 (`bind_point` 含む `vk_commands.py:438`) | `vkCreateComputePipelines` (`m2rg_icd.c:4062-4067`) が **`infos` を無視し空ハンドル返却**。`setup_resources` case 3 (:2973-2975) は `bind_point==0` のみ転送 | **スキップ** (`bind_point == 0` のみ受理、`vk_commands.py:876`) | **未実装** (`commands.py` に `CreateComputePipeline` なし、`vulkan_ctypes.py` に `vkCreateComputePipelines` 未ロード) | **不可**。ICD 側 compute shader/layout 保持、コマンド追加、VK compute パイプライン作成が必要 |
| **Compute: Storage Image / Buffer Descriptor** | `vkUpdateDescriptorSets` (type 3/5/7/9) + `vkCmdBindDescriptorSets(COMPUTE)` | **有** 11, 38 + `COMMAND_BATCH` 22 | `desc_write` (:2316-2374) は記録するが `setup_resources` case 11 (:3006-3008) は `bind_point==0` のみ転送（compute set 送信ゼロ） | **スキップ** (`bind_point != 0` で即返却、type 3/5/7/9 も対象外、`:678-707`) | `NullRenderer` の `DefineDescriptorSet` 検証のみ通過 (`server.py:293-305`)。バインド命令・SW/VK 実行経路なし | **不可**。storage buffer/image/texel buffer の汎用 descriptor モデル＋GPU 側 `USAGE_STORAGE_BIT` 作成が必要 |
| **Compute: `Dispatch` / `DispatchIndirect`** (+Base) | `vkCmdDispatch` / `vkCmdDispatchIndirect` (`vkCmdDispatchBase`) | **有** 18, 29, 39 (`vk_commands.py:453,464,474`) | 記録可 (`m2rg_icd.c:4347-4357,4802-4806`)。`setup_resources` に op 18/29/39 なく indirect 引数バッファも未送信。`present=0` で応答待ちなし | **明示スキップ**（ログ出力＋skip 計上、`vk_commands.py:859-866`） | **未実装** (`commands.py` 命令なし、SW は任意 SPIR-V 実行不可、`vulkan_ctypes.py` は `vkCmdDispatch*` 未ロード) | **不可**。エンドツーエンド全層断絶（§3 参照） |
| **`ClearRenderTargetView`** (RTV) | `vkCmdClearColorImage` / `vkCmdClearAttachments` / `BeginRendering(loadOp=CLEAR)` | **有** 19, 22, 1, 13 (`vk_commands.py:436,448,454,457`) | 全て WIRE 記録 (`m2rg_icd.c:4231-4258,4400-4419`)。`setup_resources` (:2988-2996) は op 19 を RGBA8/BGRA8 のみ best-effort `setup_texture` | `BeginRenderPass`(1)/`BeginRendering`(13) は **color[0] clear 値のみ** (`loadOp` 無視・color[1..] 破棄、`:819-826`)。op 19 はパス外 `ClearTextureData` (`:744-747`)、op 22 は **スキップ** | `BeginRenderPass` の単一 clear 色のみ全カラーアタッチメントへ適用 (`software_renderer.py:123-144`, `vulkan_ctypes.py:1391-1396`)。op 19 は `self.texture_data` のみ更新し **RT/swapchain へ未反映** | **極限定**。DX12 通常のパス外 RTV クリア（`vkCmdClearColorImage`）・部分矩形クリア（`ClearAttachments`）・MRT 別色クリア不可 |
| **`ClearDepthStencilView`** (DSV) | `vkCmdClearDepthStencilImage` / `vkCmdClearAttachments` / `BeginRendering` depth/stencil | **有** 21, 22, 13 (`vk_commands.py:456,457,448`) | 全て WIRE 記録 (`m2rg_icd.c:4246,4407-4419`) | op 21/22 は **スキップ** (`:889`)。`BeginRendering`(13) の `depth`/`stencil` クリア値・`loadOp` も **完全無視** (`:819-826`) | 常に固定値 `depth=1.0, stencil=0` 初期化のみ (`software_renderer.py:125-126`, `vulkan_ctypes.py:1397-1398`) | **不可（固定値のみ）**。任意深度/ステンシル値クリア不可（DX12 で主流の Reversed-Z `0.0` クリアが即破綻） |
| **`ClearUnorderedAccessView`** (Uint/Float) | `vkCmdFillBuffer` / `vkCmdClearColorImage` / コンピュートメタシェーダ `vkCmdDispatch` | **有** 17, 19, 18 (`vk_commands.py:452-454`) | 全て WIRE 記録 (`m2rg_icd.c:4347,4400,4421`)。`setup_resources` は op 17 (`setup_buffer`)・op 19 (`setup_texture` best-effort) 対応 | op 17→`FillBufferData`、op 19→`ClearTextureData`（パス外のみ、`:738-747`）。op 18 は **スキップ** | `NullRenderer._transfer()` で CPU テーブル書換のみ (`server.py:92-117`)。GPU UAV 実行経路・compute メタシェーダ経路ともなし | **極限定（実質不可）**。`FillBuffer`/`ClearColorImage` は CPU テーブル更新までだが、UAV バインド不可＋メタシェーダ（`Dispatch`）全滅 |
| **`DrawInstanced` / `DrawIndexedInstanced`** | `vkCmdDraw` / `vkCmdDrawIndexed` (+`BindVertexBuffers`/`IndexBuffer`/`SetViewport`/`SetScissor`) | **有** 6, 7 (4, 5, 8, 9) (`vk_commands.py:439-444`) | 記録可 (`m2rg_icd.c:4273-4317`)。`setup_resources` は op 4/5 のバッファ転送可 (`:2977-2984`) | `Draw`/`DrawIndexed` へ変換し `instance_count`/`first_instance`・VB/IB offset も保持。**VB≥1・`SetScissor`・Viewport≥1 は切り捨て** | VK は実 `instanceCount/firstInstance` を発行、SW は instance index 無しで反復。頂点属性は `pos2/3 (+uv2)` 固定、トポロジ `TRIANGLE_LIST`・blend/cull 固定 (`vulkan_ctypes.py:1220-1255,1420-1427`) | **部分対応（固定 PSO のみ）**。複数 VB、シザー、動的 PSO 状態、頂点属性レイアウト汎用化が欠落 |
| **`ExecuteIndirect`** (Draw/Indexed/Count) | `vkCmdDrawIndirect` / `DrawIndexedIndirect` / `DrawIndirectCount` / `DrawIndexedIndirectCount` (+`DispatchIndirect`) | **有** 27, 28, 40, 41 (29) (`vk_commands.py:462-463,475-476`) | 記録可。`setup_resources` が op 27/28/40/41 の引数・count バッファを転送 | `DrawIndirectData` へ変換し受信側で展開 | SW/VK とも展開した通常 draw として実行（GPU `vkCmdDraw*Indirect` は不使用） | **部分対応 [未検証]**。引数が GPU 生成（compute/UAV 書き込み）の場合は読めない。M2/MoltenVK 実測 `drawIndirectCount=False` のため count 版も受信側展開 |

## 2. 現行実装の重要ギャップ補足（`file:line`）

- **オフパス転送の適用境界**: `lane-null` 作業ツリー追加の `CopyBufferData`〜`CopyTextureToBufferData` (`commands.py:271-321`, `server.py:75-144`) はレシーバ側 Python 辞書（`self.buffers`/`self.texture_data`）に対する CPU メモリ操作。GPU レンダーターゲット/swapchain への直接コピー・クリア、および Mac→Windows ICD `arena` への readback 返信経路は存在しない。
- **Descriptor 規模の壁**: `icd/m2rg_icd.c` は `DESC_POOL_COUNT = 8192` (`:1883`)、`pipe_layout.sets[4]` (`:1901`)、`setup_data = 1 MiB` (`:2603`, `DefineDescriptorSet` は 44B/entry で一括送信 `:2894-2936`)、`wire[32768]` (`:1926`)。VKD3D-Proton の bindless ヒープ（最大 1,000,000 エントリ・7–9 set、`docs/vkd3d-requirements.md:148-167`）では `desc_pool` 枯渇と set 切り捨てが即発生する。
- **Null Descriptor 代替の範囲 (`lane-null` 作業ツリー)**: `icd/m2rg_icd.c:2306-2374` と `vk_commands.py:695-705` / `server.py:52-63` が null 書き込みを `NULL_TEXTURE_HANDLE`（1×1 マゼンタ）/ `NULL_BUFFER_HANDLE`（256B ゼロ）へ置換するが、適用されるのは依然として graphics set 0 binding 0/1 のみであり、実機 MoltenVK での挙動は **[実機未検証]**。
- **ICD 初期化ゲート未達**: `VK_KHR_push_descriptor`・`VK_EXT_vertex_attribute_divisor` 等が `icd/m2rg_icd.c:976-980` で未申告であり、VKD3D はコマンド記録以前にデバイス作成で失敗する（`docs/vkd3d-requirements.md:260-285`）。

## 3. Compute Dispatch 経路 エンドツーエンド判定

**総合判定: 全面不可（0%・全5層で断絶）**。単なる opcode 1 件の追加ではなく、アーキテクチャ境界が未対応。

1. **ICD パイプライン作成 (`icd/m2rg_icd.c:4062-4067`)**: `vkCreateComputePipelines` が `(void)infos;` で作成情報を全面破棄し、空の `PIPELINE` スロットを返すだけ。Compute SPIR-V・エントリポイント名・`PipelineLayout` が保持されない。
2. **ICD 記録・送信準備 (`icd/m2rg_icd.c:2963-3034,4260-4272,4347-4357`)**: `vkCmdBindPipeline` (WIRE 3)、`vkCmdBindDescriptorSets` (WIRE 11)、`vkCmdDispatch`/`Indirect` (WIRE 18/29) は記録されるが、`setup_resources` は case 3 (`!wire_u32(p + 8)`) と case 11 (`!wire_u32(p)`) で **`bind_point == 0`（Graphics）のみ**に限定しているため、compute パイプライン・compute descriptor set・storage buffer/image・indirect 引数バッファを一切転送しない。また `EndRenderPass`/`EndRendering` が無いため `present = 0` となり完了同期（`receive_present`）も行われない（`icd/m2rg_icd.c:3090-3095`）。
3. **Wire 変換・ディスパッチ (`src/m2rg/vk_commands.py:678-707,859-876`, `src/m2rg/server.py:408-413`)**: `BindPipeline(point=1)`・`BindDescriptorSets(point=1)`・`Dispatch`/`DispatchIndirect`/`DispatchBase` が全てスキップされる。Compute 専用 submit は `BeginRenderPass` も転送命令も生まないため `translate()` が `[]` を返し、`serve()` の `if not batches: continue` (`server.py:411-412`) で**実行せず破棄**される。
4. **内部コマンド層 (`src/m2rg/commands.py:333-366`)**: 全 32 命令がグラフィックス＋オフパス CPU 転送のみで、`CreateComputePipeline`・`BindComputePipeline`・`BindStorageBuffer`/`Image`・`Dispatch`/`DispatchIndirect`・GPU `MemoryBarrier` が存在しない。
5. **レシーバ実行 (`src/m2rg/server.py:153-378`, `software_renderer.py`, `mac_renderer.py`, `vulkan_ctypes.py`)**:
   - `SoftwareRenderer` は固定頂点ラスタライザであり、任意の Compute SPIR-V を実行できない。
   - `VulkanContext` (`src/m2rg/vulkan_ctypes.py:446-568,1314-1470`) は `vkCreateComputePipelines` / `vkCmdDispatch` / `vkCmdDispatchIndirect` をロードすらしておらず、`render()` が `vkCmdBeginRenderPass`〜`vkCmdEndRenderPass` 固定構造。さらにバッファは毎フレーム `temps` として一時作成・破棄される (`vulkan_ctypes.py:1352-1361,1468-1469`) ため、Compute シェーダが GPU 上で書き込んだ結果を後続の Graphics パスや CPU readback へ引き継ぐ永続 GPU リソース管理が存在しない。

**エンドツーエンド成立に最低限必要な構造変更**: (a) ICD の compute PSO 保持＋`setup_resources` の compute/storage/indirect 対応、(b) 汎用 `DescriptorSetLayout`/`PipelineLayout`（storage buffer/image・複数 set・array・push constants 含む）の転送と Mac 側生成、(c) `VulkanContext` の永続 GPU バッファ/イメージ管理と非レンダーパス submit（Compute/Transfer + 実 `vkCmdPipelineBarrier2` + 同期/readback 応答）の実装。

## 4. 実機未検証・ハードウェア制約まとめ

- **実機未検証**: `lane-null` 作業ツリーで追加されたオフパス転送（`CopyBuffer`/`FillBuffer`/`UpdateBuffer`/`ClearColorImage`/`CopyImage`/`CopyImageToBuffer`）、`vkCmdPushConstants`（256B）、null ダミー置換、永続 `VulkanContext`、および Windows 実機上での VKD3D-Proton + ICD 連携は**全て未検証**。
- **M2/MoltenVK 実測制約（`docs/vkd3d-requirements.md`）**: `nullDescriptor=False`、`drawIndirectCount=False`（count buffer 付き `ExecuteIndirect` 不可）、`maxBoundDescriptorSets=8`（legacy bindless は最大 9 set 要求し得る）、FL11_0 止まり（`logicOp=False`, sparse 無し）。これらはプロトコル実装を埋めても残る下限制約である。
