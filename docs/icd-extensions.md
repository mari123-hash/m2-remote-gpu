# ICD 拡張申告拡充（ラウンド2レーンD、2026-12-20）

**Windows / DXVK / VKD3D 実機は UNVERIFIED（未検証）。** Linux ローダー
1.3.275 経由の列挙・照会・device 作成・空 submit まで確認済み。

## 何をしたか

実測プロファイル `VP_VULKANINFO_Apple_M2_0_2_2210.json`（M2 /
MoltenVK 1.4.2、api 1.4.357）のデバイス拡張 **129 種**と現行 ICD 申告
（6 種）を突き合わせ、**127 種を実測 specVersion で申告追加**した。
あわせて feature / property 構造体応答と形式プロパティを実測値へ
全面転記し、対応する関数入口 57 件を追加した（ENTRY 総数 348 → 405）。

生成は機械化した: `tools/gen_icd_caps.py` がプロファイル JSON と
Vulkan レジストリ vk.xml から `icd/icd_caps_tables.h` とマニフェスト
（`icd/icd_capabilities.json`）を生成する。手書き転記はしない。
構造体サイズは `tools/check_icd_caps_abi.py` で実ヘッダ
（Vulkan-Headers、DXVK 同梱版）と照合し **103/103 一致**を確認した。
再実測したら生成器を再実行すること。

### 申告追加の内訳（127 種）

- VKD3D/DXVK が直接効くもの: `VK_KHR_push_descriptor`(2)、
  `VK_KHR_vertex_attribute_divisor`(1) / `VK_EXT_vertex_attribute_divisor`(3)、
  `VK_EXT_descriptor_indexing`(2)、`VK_KHR_calibrated_timestamps`(1) /
  `VK_EXT_calibrated_timestamps`(2)、`VK_KHR_maintenance4/7/8/9`、
  `VK_KHR_dynamic_rendering`、`VK_KHR_synchronization2`、
  `VK_KHR_timeline_semaphore`(2)、`VK_KHR_buffer_device_address`、
  `VK_EXT_extended_dynamic_state/2/3`、`VK_KHR_swapchain_maintenance1` /
  `VK_EXT_swapchain_maintenance1`、`VK_KHR_present_id/2`・`present_wait/2`、
  `VK_EXT_hdr_metadata`(3)、`VK_KHR_fragment_shader_barycentric`（feature も
  実測 True に修正。従来「未実測」として false だった）
- 既存申告の specVersion 修正: `VK_KHR_swapchain` 1 → **70**（実測値）
- その他実測にある全て: AMD/INTEL/IMG シェーダ拡張、4444/ASTC HDR/
  PVRTC 形式、fragment shader interlock、host image copy、sample
  locations、line rasterization、global priority、memory budget、
  private data、pipeline creation feedback/robustness、shader atomic
  float / FMA / maximal reconvergence 等（全リストはマニフェストの
  `extension_spec_versions`）

### feature / property / 形式の実測転記

従来は保守的に絞った値（descriptor indexing feature ほぼ false、
update-after-bind 上限を core 上限以下に丸める、Vulkan 1.4 properties
ゼロ、maintenance6 の maxCombinedImageSamplerDescriptorCount=1280、
ETC2/ASTC 形式ゼロ等）だったが、実測プロファイルにある値は全て
実測値に置き換えた。主なもの:

- core feature 55 項目、Vulkan 1.1〜1.4 集約、個別拡張 feature
  構造体 70 種（descriptor indexing 全 True、pushDescriptor True、
  vertexAttributeInstanceRateDivisor/ZeroDivisor True 等）
- property 構造体 33 種（update-after-bind 上限 sampled/storage/
  uniform とも 1,000,000、sampler 1024、maxPushDescriptors 287、
  texel alignment 16B・single-texel False、maintenance6 の
  maxCombinedImageSamplerDescriptorCount は実測 **3**（従来 1280 は
  盛っていたので修正）、maxBufferSize / maxMemoryAllocationSize
  9534832640、copy layout 一覧 18 件、layered API 一覧）
- 形式プロパティ 201 形式（ETC2/ASTC/PVRTC/4444 含む。sRGB 形式の
  storage ビットも MoltenVK 実測通り True）
- queue family: 4 本 × queueCount **1**（従来 16 は盛っていたので
  修正。CreateDevice の queueCount 検査も 1 以下に）
- ヒープサイズを実測 maxMemoryAllocationSize に一致させた
  （メモリ型自体は未実測の仮想プレースホルダのまま）

プロファイルに無いフィールドは false/ゼロで回答する。該当は
`VkPhysicalDeviceShaderIntegerFunctions2FeaturesINTEL` のみ
（拡張は実測にあるが feature 値がプロファイルに無い）。

### 除外した実測拡張（2 種）と portability_subset

| 拡張 | 理由 |
|---|---|
| `VK_EXT_external_memory_metal` | Metal ハンドルは Windows クライアント側に存在し得ない。申告すると呼べない経路を約束することになる |
| `VK_EXT_metal_objects` | 同上 |
| `VK_KHR_portability_subset` | プロファイルの macos-specific 節にありデバイス拡張一覧に無い。仮想デバイスは portability subset デバイスではないので申告しない（申告すると有効化必須になる） |

### 追加した関数入口（57 件）の意味論

- 記録のみ（wire dynamic state）: EDS2/3 の残り setter、
  line stipple、sample locations、dynamic rendering local read の
  setter 群、descriptor buffer offsets 系（descriptor buffer 自体は
  未申告。入口だけ存在し記録する）
- 仮想実装: calibrated timestamps（仮想クロック、time domain は
  DEVICE と QUERY_PERFORMANCE_COUNTER）、present wait（present は
  同期完了するので即成功）、swapchain present fence の signal、
  deferred host operations（即完了オブジェクト）、map/unmap memory 2
  （既存 map へ委譲）、image subresource layout 2、debug marker
  （no-op）、HDR metadata（no-op）、GOOGLE display timing
  （refresh 60Hz は未実測プレースホルダと明記、過去タイミングは 0 件）
- 正直に失敗: host image copy 4 関数は転送経路が未実装のため
  `VK_ERROR_OUT_OF_HOST_MEMORY` を返す（成功を偽らない）。
  external memory host はプロパティ照会のみ回答し、import 自体は
  未転送と明記

## 実測に無いが DXVK/VKD3D が欲しがるもの（個別判定、盛らない）

現時点では**どれも申告しない**。仮想 ICD が自前で意味論を実装
できれば将来申告可能だが、実装前に申告するのは盛りになる。

| 項目 | 誰が欲しいか | 仮想実装の可否判定 |
|---|---|---|
| `VK_EXT_transform_feedback` | VKD3D 硬い必須（緩和パッチ済み）、DXVK stream output | Mac 側に無い。compute エミュレーションは大工事で現実的でない。申告不可 |
| nullDescriptor / robustBufferAccess2 | VKD3D 硬い必須（緩和済み）、DXVK 必須 | ダミーリソース代替・境界チェック変換で原理的には仮想実装可能（本丸、未実装）。実装後に feature を立てるのが正しい順序 |
| single-texel alignment | VKD3D 硬い必須（緩和済み） | 実測 16B を正直に申告済み。view offset の量子化で吸収する側の仕事 |
| `VK_EXT_custom_border_color` | VKD3D baseline、DXVK 任意 | カスタム色を Mac へ渡せない。近似（transparent black）で申告するのは意味論が違う。不可 |
| `VK_EXT_depth_clip_enable` | DXVK 必須（緩和済み）、VKD3D baseline | depth clamp 代替では深度意味論が一致しない。不可 |
| `VK_EXT_dynamic_rendering_unused_attachments` | VKD3D baseline（上流が「正しい動作に必要」と警告） | 未使用 attachment を ICD 側で落として転送すれば原理的には可能。未実装 |
| `VK_EXT_descriptor_buffer` / `VK_EXT_descriptor_heap` / mutable descriptor type | VKD3D 最適経路、DXVK 任意 | descriptor set への変換で原理的には仮想実装可能だが大工事。legacy 経路で初期化は狙える |
| `VK_EXT_mesh_shader` | VKD3D 任意（tier NOT_SUPPORTED） | compute+indirect エミュレーションは大工事。不可 |
| `VK_EXT_conservative_rasterization` | VKD3D FL12_1 | Mac に無い。不可（fragment interlock は実測あり申告済み） |
| `VK_KHR_fragment_shading_rate` | VKD3D FL12_2 | Mac に無い。不可 |
| ray tracing 一式 | VKD3D FL12_2 | 不可 |
| `VK_EXT_shader_image_atomic_int64` / `VK_KHR_compute_shader_derivatives` | VKD3D SM6.6 | シェーダ変換で原理的には一部可能だが未実装。不可 |
| `VK_EXT_graphics_pipeline_library` | DXVK 任意（コンパイル停滞回避） | ICD 側でライブラリオブジェクトを保持し link 時に通常パイプライン生成で仮想実装可能。未実装 |
| `VK_EXT_shader_module_identifier` | DXVK 任意 | ICD が SPIR-V をハッシュすれば自前実装可能。未実装（安い） |
| `VK_EXT_full_screen_exclusive` | DXVK presenter 任意 | 仮想表示に排他モードの意味論が無い。常時取得成功を返すのは偽り。不可 |
| `VK_EXT_present_timing` | DXVK presenter 任意 | 実表示タイミング未実測。仮想クロックで合成は可能だが実測でない値を返すことになる。保留 |
| `VK_NV_low_latency2` | DXVK 任意 | NVIDIA 固有。不可 |
| geometryShader / shaderCullDistance / logicOp / drawIndirectCount / pipelineStatisticsQuery（feature false） | DXVK/VKD3D | 実測 false を正直に申告。drawIndirectCount は count バッファ読み戻しで原理的には可能だが未実装。他は不可〜大工事 |

## 検証

- テスト 170 件 OK（新規 `tests/test_icd_extensions.py` 5 件:
  列挙 127 種とマニフェスト一致、全拡張有効化 device 作成、
  nullDescriptor 有効化は -8、Metal 拡張有効化は -7、実測
  property 構造体、新入口挙動、present fence signal）
- DLL クロスビルド（build-icd/）: 229,888 bytes、import 無し
  （PE import directory 空）、sha256
  `190e2572e8be8c91182d5ccc3d7ec0727a22b02bd141a4b4fc6c62d82b68c195`
- Linux ローダー 1.3.275 経由: 列挙 → 拡張照会（127 種）→
  Features2/Properties2 照会 → 全拡張有効化 device 作成 → queue
  取得 → 空 submit → fence 待ち、成功
- 構造体サイズ 103/103 が実ヘッダと一致

## 未検証

- Windows 実機での DLL ロード、DXVK/VKD3D フォーク DLL の初期化到達
  （次手: 自作 DX11/DX12 アプリで A/B ログ）
- 申告を広げたことで DXVK/VKD3D が新たに選ぶ経路（present id/wait、
  calibrated timestamps、pipeline creation feedback、HDR metadata、
  swapchain maintenance1 等）の実機挙動
- host image copy / external memory host import の転送（現状は
  正直に失敗する）
- 1,000,000 個級 descriptor set の MoltenVK 実挙動（Mac 実機
  プローブが最安。vkd3d-requirements.md §8）
