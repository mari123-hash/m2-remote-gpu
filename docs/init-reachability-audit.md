# DXVK / DX12 初期化到達監査（2026-12-20 レーンC）

**全項目 hardware-UNVERIFIED（実機未検証）。** DXVK 3.2.1 フォークソース
（`dxvk-fork/dxvk-3.2.1/`、緩和パッチ適用済み）と VKD3D-Proton v3.2 フォーク DLL
（`vkd3d-fork/artifacts/`、ソースはツリー外のため DLL 埋め込み文字列＋逆アセンブル）
を、現行仮想 ICD（デバイス拡張 127 種申告、ENTRY 405 件）と静的照合した。
Codex 2 件の読み取り専用監査＋DLL 文字列突き合わせ（DXVK 埋め込み vk 名 317 件中
ICD 不在 64 件、VKD3D 309 件中 112 件）に基づく。
旧監査 [icd-coverage.md](icd-coverage.md) / [vkd3d-requirements.md](vkd3d-requirements.md) §7 の
「申告不足」は解消済みであり、本書が現行判定である。

## 結論

- **DXVK 初期化ゲートは静的に通過可能。** instance 拡張 5 件有効化分は全て申告済み、
  通常有効化する device 拡張 23 件に対応 ENTRY 欠落なし、緩和後の必須 feature
  44 件＋必須拡張 4 件を全て充足。FL は 11_0 止まり（logicOp=false）。
- **ただし初回フレームの Mac 転送に P0 阻害が 1 件**（下記 D-1）。
  D3D11CreateDevice 成功 ≠ 初回 Present 成功 ≠ Mac 表示成功。三段階を分けて判定すること。
- **DX12 は D3D12CreateDevice 阻害の必須関数欠落が 1 件**（下記 V-1）。
  それ以外は緩和パッチ 0001 前提で必須 feature/property を充足
  （UAB 上限 1,000,000 ちょうど、sampler 1024 clamp、push descriptor 287）。

## 不足リスト（優先順）

### P0: 初期化・初回フレームを止める

| ID | 内容 | 根拠 | 担当 |
|---|---|---|---|
| D-1 | **インライン SPIR-V を ICD が取得しない。** DXVK は graphics pipeline の stage pNext に `VkShaderModuleCreateInfo` を接続する（通常シェーダ・swapchain blitter 組み込みシェーダ両方）。ICD の `vkCreateGraphicsPipelines` は `stage->module` の lookup のみで pNext を探索しないため shader コピーが保持されず、転送時に `missing shader copy` で VK_SUBMIT が送られない。非空 swapchain blit で必ず到達する | DXVK `dxvk_shader.cpp:89-103`、`dxvk_device.cpp:347-368,496`、`dxvk_swapchain_blitter.cpp:766` / ICD `m2rg_icd.c` の stage lookup と `missing shader copy` | ICD レーン（icd/*.c）。src 側では直せない（SPIR-V が Mac に届かない） |
| V-1 | **`vkGetDeviceImageSparseMemoryRequirements`（コア名）未登録。** KHR 版のみ実装。VKD3D は proc table 初期化でコア名を取得し、NULL なら `E_FAIL`（DLL 逆アセンブルで分岐確認、診断文 "Could not get device proc addr for ..."）。sparse 不使用タイトルでも到達 | ICD ENTRY に KHR 版のみ / d3d12core.dll RVA 0x1D83F〜 | ICD レーン。既存 KHR 実装にコア名 alias を足すだけ |
| D-2 | **転送失敗が Vulkan 成功として返る。** `remote_submit()` は void で、未接続・setup 失敗・応答失敗でも `vkQueueSubmit2`/`vkQueuePresentKHR` は成功を返す。DXVK ログだけでは Mac 表示失敗を検知できない | ICD submit/present 経路 | ICD レーン＋ログ収集（[log-collection-spec.md](log-collection-spec.md) §4 で三段階判定） |

### P1: 条件付きで止める / 初期化直後に効く

| ID | 内容 | 根拠 |
|---|---|---|
| D-3 | コマンド記録固定 32 KiB（ローカル/wire 各）。超過で `vkEndCommandBuffer` が OOM を返し DXVK が例外送出、または wire 転送破棄。実ゲーム初回 command list が収まるか未検証 | ICD cmdbuf 構造体 / DXVK `dxvk_cmdlist.cpp:906-907` |
| D-4 | DrawAuto 経路が未申告 transform feedback の `vkCmdDrawIndirectByteCountEXT` を NULL 検査なしで直接呼ぶ。SO 使用タイトルで NULL 呼び出しの可能性 | DXVK `d3d11_context.cpp:1024-1052`、`dxvk_cmdlist.h:950` |
| D-5 | FL11_1 以上必須アプリは `E_INVALIDARG`（logicOp=false）。FL11_0 候補を含む通常タイトルは通過 | DXVK `d3d11_features.cpp:186-213` |
| V-2 | `VK_EXT_host_image_copy` 申告済み・入口ありだが 4 操作が常に `VK_ERROR_OUT_OF_HOST_MEMORY`。機能選択後に失敗する型 | ICD host_copy_unavailable |
| V-3 | map arena 共有 128 MiB（64 KiB×2048）。申告ヒープ約 9.5 GiB 前提の大規模 upload heap 確保で早期 OOM の可能性 | ICD arena 定数 |
| V-4 | descriptor 管理上限 8,192 エントリ・最大 8 set。legacy bindless は 7 set＋static sampler＋root descriptor で 9 set になり得て root signature 作成失敗候補。layout support query は常時 supported=true | ICD descriptor 管理 / [vkd3d-requirements.md](vkd3d-requirements.md) §4.1 |
| V-5 | Present 表示が render pass 終端依存。copy/blit のみで swapchain image を準備する経路では API 成功でも Mac にフレームが届かない可能性 | ICD QueuePresent は表示命令を送らない / `vk_commands.py` の Present 付加位置 |
| V-6 | DX12 試験の dxgi.dll は **DXVK フォーク版必須**。無改変 dxgi は adapter 列挙の feature gate で M2RG adapter を除外し得る | DXVK `dxvk_device_filter.cpp:43-56`、緩和パッチ対象 5 項目 |

### P2: 劣化（初期化は止めない）

- Present ID/wait/mode の履歴・実表示同期なし（wait は即時成功）。incremental present 領域無視。
- Swapchain pNext（format list、present modes create info）無視。画像サイズ一律
  width×height×4 で RGBA16F 等と不一致。surface format は全て sRGB nonlinear 申告。
- `VK_EXT_global_priority_query` feature=true だが queue family property 未応答
  （priorityCount 0 件に見える）。`vkCmdSetVertexInputEXT` /
  `vkCmdSetDepthClampRangeEXT`（EDS3）は入口なしだが DXVK/VKD3D とも埋め込み名に無く未使用。
- memory budget 固定値・usage 常時 0。calibrated timestamps 実質 1 ms 精度。
  HDR metadata no-op、GOOGLE display timing 固定 60 Hz。
- 外部共有（Win32 memory/semaphore handle）は未申告で無効。共有リソース/フェンス使用タイトルは対象外。
- 固定 descriptor レイアウト（set0 binding0/1）前提の pipeline flags 推測と
  generic dynamic state の受信側 skip は、転送成立後も描画互換性のリスクとして残る
  （[dx12-command-path-audit.md](dx12-command-path-audit.md) 参照。並行レーンで
  compute/multi-set 拡張が進行中）。

## OK と確認したもの（静的照合、実機未検証）

- DXVK instance 拡張: surface / win32_surface / get_surface_capabilities2 /
  surface_maintenance1(KHR) / swapchain_colorspace の 5 件有効化分を全て申告。
  debug_utils はデバッグ時のみ。ICD は未知 instance 拡張を無視して受理する
  （createInstance 成功だけでは実装保証にならない点に注意）。
- DXVK device 拡張 23 件（EDS3、fragment_shader_interlock、hdr_metadata、
  robustness2、sample_locations、shader_stencil_export、vertex_attribute_divisor、
  calibrated_timestamps、dynamic_rendering_local_read、incremental_present、
  load_store_op_none、maintenance5〜9、present_id、present_wait、shader_float_controls2、
  shader_subgroup_uniform_control_flow、swapchain、swapchain_maintenance1、
  swapchain_mutable_format）に対応 ENTRY 欠落なし。
  申告済みでも DXVK が有効化しないもの（memory_budget は passive、
  present_id2/wait2 は present timing 無効に連動、line_rasterization は feature 無効等）を確認済み。
- DXVK 必須 feature: core 20 + Vulkan 1.1 2 + 1.2 14 + 1.3 8 = 44 件全て true。
  緩和 5 項目（geometryShader / shaderCullDistance / robustBufferAccess2 /
  nullDescriptor / depth_clip_enable）は optional 化され判定を止めない。
- VKD3D 必須条件: vertexAttributeDivisor 両方 true、samplerMirrorClampToEdge、
  shaderDrawParameters、descriptor indexing 一式、maintenance5/6、
  maxPushDescriptors=287、UAB 上限 sampled/storage/uniform とも 1,000,000。
  不足 4 件（transformFeedbackQueries / single-texel alignment /
  robustBufferAccess2 / nullDescriptor）はパッチ緩和＋ICD ダミー代替で対応済み。
- VKD3D 欠落 112 件の内訳: 未申告拡張 111 件（device_address_commands 22、
  descriptor_heap 9、acceleration_structure 7、ray_tracing 6、descriptor_buffer 6、
  transform_feedback 5 等。通常は拡張ゲートで無効）＋コア関数 1 件（V-1）。
  申告済み拡張固有の入口欠落は 0 件。
- DXVK 欠落 64 件は全て未申告拡張（full_screen_exclusive、descriptor buffer/heap、
  transform feedback、present_timing、NV low latency 等）で通常経路では呼ばれない。
- instance 拡張の VKD3D 要求（surface 系、external_*_capabilities、
  get_physical_device_properties2、device_group_creation 等）は申告済み。
- queue: graphics+compute+transfer 4 family 各 1 queue。専用 compute/copy 無しは
  劣化のみ。memory: integrated、device-local 1 heap、host-visible/coherent 型あり
  （UMA/ReBAR 判定は実機未検証、topology は未実測仮値）。

## Mac 表示（presenter）完成度

2026-12-20 レーンCで実装（実機未検証、Linux テスト済み）:

- `/status` JSON 追加: state（waiting/connected/stalled/disconnected）、epoch、
  frames、解像度、present_fps（ゲーム側レート）と display_fps（readback 公開レート）の分離、
  last_frame_age、executed_frames、readbacks/skipped_readbacks、degraded 件数。
- ページ: 状態行を 500 ms 間隔で更新。切断・停滞時は最終フレームを減光＋ラベル表示。
  presenter 到達不能時も明示し、poll は止めないため再接続・サーバ再起動を
  タブ再読み込みなしで拾う。新セッション（epoch 変化）で ETag を破棄。
- `BrowserPresenter.session_ended()` / `WindowPresenter.session_ended()` を追加。
  **受信側（tools/lan_triangle.py の _session 終了時）からの呼び出し配線はレーンA担当**
  （tools/ は本レーン担当外）。配線前でもフレーム停止 2 秒で stalled 表示になる。
- Tk presenter（旧経路）のタイトルにも接続状態と present/display fps を表示。
- readback 削減の効果測定手順は [log-collection-spec.md](log-collection-spec.md) §5。
  `/status` の readbacks/skipped と present/display fps が実機証拠になる。

## 次の検証順序（推奨）

1. D-1（インライン SPIR-V 取得）と V-1（sparse コア名 alias）を ICD 側で修正。
2. DXVK 組み込み blit が Mac に届くこと（VK_SUBMIT 送信→受信→表示）を
   ログ三段階判定で確認。D-2 の可観測性改善とセット。
3. D3D12CreateDevice（FL11_0）→ queue 作成 → descriptor heap/root signature →
   swapchain ClearRTV/Present の順に実機確認（フォーク dxgi 使用）。
4. 32 KiB 記録上限（D-3）と map arena（V-3）を実ゲーム規模で検証。
