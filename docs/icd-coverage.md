# DXVK 3.2.1 と M2RG ICD の対応状況

**Windows / DXVK 実機は UNVERIFIED（未検証）。** fork のソースと [ICD](../icd/m2rg_icd.c) の静的照合。本文と ICD 行番号は監査開始時の `000b8b3` 基準。作業ツリーの差分は後述。通常の Win32 新規作成経路を対象とし、外部からの instance / device の取り込みは除く。DXVK の出典は `dxvk-fork/dxvk-3.2.1/src/` 基準、ディレクトリ省略時は `dxvk/`。

**要点**　初期化・表示の主要な入口は揃う。監査時点では宣言済み maintenance5 の画像レイアウト照会が欠落し、頻出の CopyBuffer2、PipelineBarrier2、PushConstants2KHR が転送されなかったが、後述の拡充（lane-icd）でいずれも実装した。present 成功は実画面への表示を保証しない。

## 呼び出し順と ENTRY

各行は処理単位。列挙の「×2」は件数取得 → 配列取得。接頭辞 `vk` を省略し、`vkGetPhysicalDevice` は `P.` と略す。下表はすべて ENTRY あり（ICD 4571 行以降）。条件分岐・再作成・別スレッドの処理を含む。

|段階・DXVK 出典|主な呼び出し順|ICD の実態|
|---|---|---|
|1 読み込み・instance　`vulkan/vulkan_loader.cpp:12–91`, `dxvk_instance.cpp:104–280`|GetInstanceProcAddr → EnumerateInstanceLayerProperties ×2 → EnumerateInstanceExtensionProperties ×2 → CreateInstance → デバッグ時 CreateDebugUtilsMessengerEXT|レイヤーなし。messenger は仮想ハンドル。EnumerateInstanceVersion も登録済みだがこの列挙経路に直接呼び出しなし|
|2 候補抽出　`dxvk_instance.cpp:287–360`, `dxvk_device_info.cpp:106–128,323–394`|EnumeratePhysicalDevices ×2 → 各 P.Properties → 候補ごとに P.Properties 再取得 → EnumerateDeviceExtensionProperties ×2|Apple M2 スタブ、API 1.4.357。DXVK の基準は 1.3（`dxvk_instance.h:12`）|
|3 能力判定　`dxvk_device_info.cpp:400–497,792–815`|P.Features2 → P.Properties2 → P.QueueFamilyProperties2 ×2 → P.MemoryProperties2 → 必須機能・queue・push 容量の判定|固定値。4 family 各16 queue、graphics / compute / transfer。仮想 8 GiB、3 メモリ型。pNext は下表|
|随時　`dxvk_adapter.cpp:112–177`|P.MemoryProperties2 再照会、P.FormatProperties2、P.ImageFormatProperties2|形式・上限は仮値。VkFormatProperties3 に旧 flags を拡幅。外部画像の入出力 pNext は無視|
|4 device　`dxvk_adapter.cpp:10–20,260–306`, `vulkan/vulkan_loader.cpp:80`|CreateDevice → GetDeviceProcAddr で解決 → GetDeviceQueue（graphics、transfer、該当時 sparse）|拡張、既知 feature、queue 要求を検査。ローカルの device / queue を返す|
|5 surface　`wsi/win32/wsi_window_win32.cpp:364`, `dxvk_presenter.cpp:685–800,1040–1132`|GetInstanceProcAddr → CreateWin32SurfaceKHR → P.SurfaceCapabilities2KHR → P.SurfaceFormats2KHR ×2 → P.SurfacePresentModesKHR ×2|仮想 1280×1024、BGRA/RGBA 8 bit、FIFO / MAILBOX / IMMEDIATE。旧 SurfaceCapabilitiesKHR / SurfaceFormatsKHR 分岐も登録。SurfaceSupportKHR はこの順序中に直接呼ばない|
|6 swapchain　`dxvk_presenter.cpp:875–1029,1138–1152`|CreateSwapchainKHR → GetSwapchainImagesKHR ×2 → 同期用 CreateSemaphore ×2、CreateFence を組ごとに作成|仮想画像 2～8 枚、旧チェーンは新規取得を停止|
|7 フレーム　`dxvk_presenter.cpp:107–166,292–343,2095–2101`, `dxvk_cmdlist.cpp:85–215,906–922`|AcquireNextImageKHR → 記録（CreateCommandPool、AllocateCommandBuffers、BeginCommandBuffer、各命令、EndCommandBuffer）→ QueueSubmit2 → QueuePresentKHR → 次画像の先取りも可。再利用時 WaitForFences / ResetFences、ResetCommandPool|取得時即 signal。submit はローカル同期更新と条件付き転送。未通知 fence は無限待ちでも timeout。present は wait を消費して取得ビットを解除するだけ|
|8 再作成・終了　`dxvk_presenter.cpp:2039–2084`, `dxvk_instance.cpp:66`|DestroySemaphore / DestroyFence → DestroySwapchainKHR → 必要時 DestroySurfaceKHR。終了時 DestroyDebugUtilsMessengerEXT、DestroyDevice / DestroyInstance|仮想資源を解放|

## 欠落と拡張条件

ICD の広告（966–1000 行）は instance が `VK_KHR_{surface,win32_surface,get_surface_capabilities2}` と `VK_EXT_debug_utils`、device が `VK_KHR_{fragment_shader_barycentric,load_store_op_none,maintenance5,maintenance6,swapchain}` と `VK_EXT_robustness2`。

- **core / 宣言済み拡張**　`vkGetDeviceImageSubresourceLayoutKHR` は ENTRY なし。core 名の `vkGetDeviceImageSubresourceLayout` もない。`vkGetImageSubresourceLayout` は既存画像用で代用不可。`d3d11/d3d11_texture.cpp:669` の直接 map 時に `dxvk_device.cpp:70–104` から呼ぶため、起動直後に必ず通るとは限らない。
- **未宣言の任意拡張**　以下は ENTRY なし。通常は該当機能を選択しない。拡張を広告する際に再確認が必要（`dxvk_presenter.cpp:147–166,486–536,1029–1124,1368–1625,1958,2175–2177`）。

|拡張（VK_ 省略）|欠落する関数（vk 省略）|
|---|---|
|EXT_full_screen_exclusive / EXT_hdr_metadata|GetPhysicalDeviceSurfacePresentModes2EXT / SetHdrMetadataEXT|
|KHR_present_wait / KHR_present_wait2|WaitForPresentKHR / WaitForPresent2KHR|
|EXT_present_timing|SetSwapchainPresentTimingQueueSizeEXT、GetSwapchainTimeDomainPropertiesEXT、GetSwapchainTimingPropertiesEXT、GetPastPresentationTimingEXT|
|KHR_calibrated_timestamps|GetPhysicalDeviceCalibrateableTimeDomainsKHR、GetCalibratedTimestampsKHR|
|NV_low_latency2|SetLatencySleepModeNV、SetLatencyMarkerNV、LatencySleepNV、GetLatencyTimingsNV（WaitSemaphores 自体は core、登録済み）|

## feature / property の pNext

`dxvk_device_info.h:25–135,485–510`、`.cpp:13–103,406–497,704,819–844,871–1112`。集約型の後ろに core、続いて広告済み拡張の構造体を**先頭挿入**する。実際の照会順は Features2 / Properties2 → Maintenance6 → Maintenance5 → Robustness2 → Vulkan13 → Vulkan12 → Vulkan11。型名は `VkPhysicalDevice` を省略。ICD 1180–1358、1457–1480 行と照合。

|型の組（Features / Properties）|feature 応答|property 応答|
|---|---|---|
|Features2 / Properties2|固定 core ビット列|固定 ID、名称、limits。maxPushConstantsSize は 4096、DXVK 要求 256 以上（`dxvk_limits.h:22`）|
|Vulkan11|storageBuffer16BitAccess、shaderDrawParameters|UUID、LUID、subgroup、割当上限など固定値|
|Vulkan12|必須14項目を有効化。descriptorIndexing、bufferDeviceAddress、timelineSemaphore など|maxUpdateAfterBindDescriptorsInAllPools と maxPerStageDescriptorUpdateAfterBindSampledImages のみ。driverID 等は未記入|
|Vulkan13|必須8項目を有効化。dynamicRendering、synchronization2、maintenance4 など|未記入|
|Robustness2FeaturesEXT / PropertiesEXT|robustBufferAccess2、robustImageAccess2、nullDescriptor の順に 0 / 1 / 0。DXVK の必須判定は全て false、正しさに注意|storage / uniform の alignment は各 1|
|Maintenance5FeaturesKHR / PropertiesKHR、Maintenance6FeaturesKHR / PropertiesKHR|両方 1、DXVK 必須|両方未記入|

- `load_store_op_none` と `swapchain` は必須の拡張有無フラグで、構造体なし。barycentric は当該リスト外。ICD が扱う Vulkan14Features や単独の DescriptorIndexingProperties はこのチェーンに入らない。
- 未広告の descriptor buffer / heap、extended dynamic state 3、transform feedback、present 系などは除外。別照会の ComputeShaderDerivativesPropertiesKHR、QueueFamilyOwnershipTransferPropertiesKHR（maintenance9）、MemoryBudgetPropertiesEXT も通常付かない。ICD の queue / memory は本体のみ。
- 有効化時は `pEnabledFeatures` と有効な feature の `pNext` を渡す。ICD は照会と同じ `feature_bits` で検査し、未知の型は無視。未記入の property は DXVK の初期値が残る。必須ビットの一致だけでは動作を判定できない。

### 監査中の作業ツリーとの差分

ICD の blob `3b9fc35` では以下の応答が追加された。ENTRY と wire の判定は同じ。値には仮定が含まれる。

|照会|作業ツリーでの応答（ICD 1335–1686 行）|
|---|---|
|Vulkan12 / 13 Properties|MoltenVK の driver 情報、descriptor 上限、timeline 差分上限 / subgroup 32、inline uniform 上限、maxBufferSize 8 GiB など|
|Maintenance5 / 6 PropertiesKHR|5 はゼロで初期化、6 は maxCombinedImageSamplerDescriptorCount = 1280|
|queue / memory / image|ownership transfer はゼロ、budget 8 GiB・使用量 0、外部画像と YCbCr の出力はゼロ。拡張の広告は増えていない|

## コマンド記録と転送

`dxvk_context.cpp` の `->cmd[A-Z]…(` の静的出現数を `dxvk_cmdlist.h` の実呼び出しに対応付けた。回数は実行頻度ではない。番号は [ローカル表](cmdbuf-recording.md) と [wire の _LAYOUT](../src/m2rg/vk_commands.py) を ICD 3749–4220 行で確認。関数名は `vkCmd` を省略。— は wire 出力なし。

|命令|箇所数|ローカル|wire・制約|
|---|---:|---|---|
|BindPipeline|16|5|3|
|Draw / DrawIndexed|12 / 3|11 / 12|6 / 7|
|BeginRendering / EndRendering|10 / 9|3 / 4|13 / 14|
|SetViewportWithCount / SetScissorWithCount|7 / 7|33 / 35|8 / 9（first = 0）|
|Dispatch / FillBuffer|6 / 5|17 / 28|18 / 17|
|CopyBuffer2 / PipelineBarrier2|6 / 6|75 / 31|—（旧版のみ 15 / 12、旧 barrier も件数中心）|
|SetStencilWriteMask / ClearAttachments|6 / 4|41 / 27|—|
|BindDescriptorSets2KHR|4|69|11（純 compute 以外は graphics 扱い）|
|CopyBufferToImage2|3|77|20（領域ごとに旧形式へ変換。既存文書の転送一覧は 19 まで）|
|PushConstants2KHR|1|70|—（旧版のみ 10）|
|Begin / End / Insert の DebugUtilsLabelEXT|18 / 17 / 6|ENTRY のみ、no-op|—|

|その他の呼び出し（`dxvk_cmdlist.h/.cpp`）|ローカル → wire|
|---|---|
|BindVertexBuffers2 / BindIndexBuffer2KHR|9 / 10 → 4 / 5。サイズや stride は落ちる|
|ClearColorImage / UpdateBuffer|25 / 29 → 19 / 16|
|DrawIndirect、DrawIndirectCount、DrawIndexedIndirect、DrawIndexedIndirectCount、DispatchIndirect|13～16、18 → —|
|ClearDepthStencilImage、CopyImage2、CopyImageToBuffer2、BlitImage2、ResolveImage2|26、76、78～80 → —|
|その他の動的状態、ExecuteCommands、ResetQueryPool、WriteTimestamp2、BeginQuery / EndQuery、CopyQueryPoolResults、SetEvent2|37～42、44～45、47～50、52、54～55、56、57、59～62、67 → —。二次 buffer の展開なし|

未広告拡張で ENTRY もない命令は、descriptor heap / buffer（BindSamplerHeapEXT、BindResourceHeapEXT、PushDataEXT、BindDescriptorBuffersEXT、SetDescriptorBufferOffsets2EXT）、transform feedback（Begin / EndTransformFeedbackEXT、BindTransformFeedbackBuffersEXT、Begin / EndQueryIndexedEXT、DrawIndirectByteCountEXT）、DrawMultiEXT / DrawMultiIndexedEXT、SetDepthBias2EXT、SetSampleLocationsEXT、EXT 動的状態 3（SetAlphaToCoverageEnable、SetDepthClipEnable、SetRasterizationSamples、SetSampleMask、SetSampleLocationsEnable の各 EXT）、CuLaunchKernelNVX、SetCheckpointNV、WriteBufferMarkerAMD。

ローカルと wire は各 32 KiB。ローカルにはポインタが残り、転送用に流用できない。`remote_submit`（ICD 2664 行以降）は VK_COMMANDS 合意時に wire 列だけを送る。受信側の実行結果は監査対象外。

## VKD3D の今後の確認

D3D12 向けには対象の VKD3D / vkd3d-proton 版を固定し、必須拡張・feature、GPU 仮想アドレス、descriptor、同期と間接実行の転送を別途照合する。今回の DXVK 調査から互換性は判定できない。


## 拡充実装（lane-icd、2026-12-20）

監査を受けて以下を実装した。Windows / DXVK 実機は引き続き **UNVERIFIED**。
Linux ローダー 1.3.275 経由で列挙 → DXVK 形式の feature/property チェーン照会 →
device 作成（swapchain / robustness2 / maintenance5 / maintenance6 有効化）→
queue 取得 → command buffer 記録（PipelineBarrier2、SetCullMode、ClearAttachments）→
空 submit → fence 待ちが通ることを確認した。wine が無いため DXVK フォーク DLL の
Linux 側ロード検証は不可（無理に導入しない）。

### pNext 応答

- Features2: 集約 1.1〜1.4 に加え、単独拡張構造体（descriptor indexing、
  timeline semaphore、buffer device address、scalar block、dynamic rendering、
  synchronization2、host query reset、inline uniform block、shader demote、
  subgroup size control、maintenance4、vulkan memory model、float16/int8、
  8/16bit storage 等）を集約値と同一に回答。CreateDevice の検査も同じ表を使う。
  fragment shader barycentric は拡張宣言済みだが feature ビット自体が未実測のため
  正直に false のまま。
- Properties2: Vulkan12（driverID = MoltenVK、driverName / driverInfo /
  conformance は実測値、descriptor update-after-bind 上限は sampled images の
  実測 1,000,000 と core 上限以下の保守値、timeline 差分上限、integer color
  sample counts）、Vulkan13（subgroup 32 実測から min = max = 32、inline uniform
  保守下限、maxBufferSize = 8 GiB でヒープ申告と整合）、Vulkan14 / maintenance5 /
  barycentric はゼロ初期化、maintenance6（blockTexelViewCompatibleMultipleLayers
  = false、maxCombinedImageSamplerDescriptorCount = 1280）、descriptor indexing /
  timeline / inline uniform / subgroup size control / maintenance4 の単独構造体。
  既知サイズの pNext ノードは呼び出し側ゴミを残さずゼロ初期化してから埋める。
- queue family: timestampValidBits = 64、minImageTransferGranularity = {1,1,1}
  （仮想プレースホルダ・未実測）。ownership transfer ノードはゼロ回答。
- memory: 8 GiB device-local ヒープ 1 本、型 3 種（local|visible|coherent、
  +cached、local のみ）。memory budget ノードは予算 8 GiB・使用量 0 で回答。
- format: sRGB は storage 不可、整数形式は filter / blend 不可、depth/stencil は
  color 不可、BC は sampled + filter + blit src のみ、ETC2/ASTC（147 以上）は
  無申告のままゼロ。color 形式に sampled image filter linear を追加（従来欠落）。
  ImageFormatProperties は usage ごとに必要な feature ビットを検査し、extent /
  mip / layer / MSAA（最大 4x 実測）/ maxResourceSize 8 GiB を形式・種別で出し分ける。
  外部メモリ / YCbCr の出力ノードはゼロ回答。
- surface: 1280×1024 固定の仮想表示、形式 6 種（BGRA/RGBA 8bit UNORM・sRGB、
  A2B10G10R10、RGBA16F）、present mode は FIFO / FIFO_RELAXED / MAILBOX /
  IMMEDIATE、usage に storage を追加。present-id / wait / timing の caps ノードは
  未対応としてゼロ回答し、DXVK がゴミ値で有効化しないようにした。

### 追加した入口

core / 宣言済み拡張の範囲で以下を追加した（ENTRY 登録済み）。
未宣言の任意拡張（present wait / timing、full screen exclusive、HDR metadata、
calibrated timestamps、low latency、transform feedback、descriptor buffer / heap、
multi draw 等）の関数は意図的に不在のままで、クライアント側の feature 判定で
無効化される。

- 物理デバイス: EnumeratePhysicalDeviceGroups(+KHR)、GetPhysicalDeviceToolProperties(+EXT)、
  GetPhysicalDeviceExternalFence/BufferProperties(+KHR)、GetPhysicalDevicePresentRectanglesKHR
- device: GetDeviceImageSubresourceLayout(+KHR)（maintenance5。DXVK の直接 map 照会。
  緊密配置の近似値）、TrimCommandPool(+KHR)、Create/DestroySamplerYcbcrConversion(+KHR)、
  private data 一式、GetBuffer/DeviceMemoryOpaqueCaptureAddress(+KHR)、
  GetDeviceGroupPresentCapabilities/SurfacePresentModesKHR、GetSwapchainStatusKHR、
  ReleaseSwapchainImagesKHR/EXT
- command: CmdDispatchBase、CmdSetDeviceMask(+KHR)、push descriptor 一式、
  CmdSetDepthClipEnableEXT、extended dynamic state 3 の setter 群
  （feature は無効のまま、記録のみ）

### コマンド記録 wire の拡充

wire opcode を 20 → 48 まで拡充した（詳細は
[cmdbuf-recording.md](cmdbuf-recording.md)）。DXVK 頻出の PipelineBarrier2、
CopyBuffer2 / CopyImage2 / CopyImageToBuffer2 / BlitImage2 / ResolveImage2、
PushConstants2、ClearAttachments、ClearDepthStencilImage、CopyImage /
CopyImageToBuffer / BlitImage / ResolveImage、indirect draw / dispatch 系、
動的状態 setter 群、query 系、ExecuteCommands（件数のみ）、NextSubpass、
Begin/EndRenderPass2（v1 形式で送信）が wire に乗る。受信側は未実行分を
skip + 件数ログで数える。未知 opcode は従来の全体エラーから
「長さで skip + ログ」に変更し、新しい ICD が初期化・クリア・present 経路を
落とさないようにした（切り詰められたレコードは従来どおりエラー）。

## 拡張申告拡充（lane-ext、2026-12-20）

実測プロファイルのデバイス拡張129種中127種を実測 specVersion で申告し
（Metal ハンドル系2種のみ除外）、feature/property/形式プロパティを
実測値へ全面転記、関数入口57件を追加した（ENTRY 348 → 405）。
生成は `tools/gen_icd_caps.py`（プロファイル JSON + vk.xml →
`icd/icd_caps_tables.h`）、構造体サイズは実ヘッダと103/103一致。
詳細・除外理由・実測に無い項目の個別判定は
[icd-extensions.md](icd-extensions.md)。Windows / DXVK / VKD3D 実機は
引き続き **UNVERIFIED**。Linux ローダー経由で全拡張有効化 device
作成 → 空 submit まで確認済み。
