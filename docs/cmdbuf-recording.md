# 仮想 ICD のコマンド記録と Mac 転送

対象は [x64 ICD](../icd/m2rg_icd.c) の初期化試験。Linux の ctypes で直接呼び出しを確認。
Windows、DXVK 3.2.1、Mac との実機連携は未検証。
[HELLO](icd-tcp.md) で VK_COMMANDS を合意した場合に転送する。

## 実装済みのローカル記録

- 非 dispatchable ハンドルは上位から種別 16 bit、世代 32 bit、添字 16 bit の u64。
  全種別共有で 8192 個。解放時に世代を進める。古い ID は検索に失敗し、再破棄は無視する。
  dispatchable ハンドルは先頭が ICD_LOADER_MAGIC のポインタ。ローダーが先頭語を書き換えられる。
  解放後に同じアドレスを再利用した場合の古いポインタは識別できない。
- command buffer は 256 本、各 32 KiB。Begin で記録を初期化し、End で投入可能にする。
  pool の reset は所属する全記録を消去し、destroy は所属する全 buffer を解放する。
- 1 命令は little endian の `u32 opcode | u32 payload_len | payload`。
  長さはヘッダを除くバイト数。命令間のパディングなし。KHR / EXT 別名も同じ opcode。
  例として Draw は opcode 11、長さ 16、頂点数、インスタンス数、先頭頂点、先頭インスタンスの
  u32 が続き、計 24 バイト。EndRendering は opcode 4、長さ 0、計 8 バイト。
- payload の順序は各関数の `RECORD` 引数順。command buffer 自身は省略する。
  `ARG` は値を x64 ABI のサイズで複写し、`ARRAY` は指定件数 × stride バイトをその場で複写する。
  `OPTIONAL` の NULL は 0 バイト。追加の長さや区切りは付けない。
  BeginRendering は 72 バイトの VkRenderingInfo に色、深度、ステンシルの順で
  VkRenderingAttachmentInfo（各 72 バイト）を追加。PipelineBarrier2 は VkDependencyInfo
  に memory / buffer / image barrier（各 48 / 80 / 96 バイト）の配列を追加する。
  WaitEvents2 は件数とイベント配列に続けて各 dependency を同じ規則で記録する。
- 構造体のパディング、pNext、配列ポインタ、ExecuteCommands のプロセス内アドレスも
  残り得る。pNext の先は保存しない。保存したポインタを後から参照してはいけない。
  この形式は調査用で、単独での再生やバイト列の直接送信には使えない。
- 配列は残容量を stride で割ってから件数を検査。WaitEvents2 はさらに 32 件まで。
  容量超過時は当該命令を確定せず、以降の記録を止め、End で
  VK_ERROR_OUT_OF_DEVICE_MEMORY（−2）を返す。再記録には reset または Begin を使う。
  debug utils のラベルは no-op。テスト用 export は
  `m2rg_icd_debug_command_count(cb)` と `m2rg_icd_debug_recorded_bytes(cb)`。
  後者はヘッダ込みの確定バイト数。どちらも proc addr 表には載せない。

### opcode 一覧

関数名の先頭の `vkCmd` を省略。

| opcode | 関数 |
|---:|---|
| 1 | BeginRenderPass |
| 2 | EndRenderPass |
| 3 | BeginRendering |
| 4 | EndRendering |
| 5 | BindPipeline |
| 6 | BindDescriptorSets |
| 7 | BindVertexBuffers |
| 8 | BindIndexBuffer |
| 9 | BindVertexBuffers2 |
| 10 | BindIndexBuffer2 |
| 11 | Draw |
| 12 | DrawIndexed |
| 13 | DrawIndirect |
| 14 | DrawIndirectCount |
| 15 | DrawIndexedIndirect |
| 16 | DrawIndexedIndirectCount |
| 17 | Dispatch |
| 18 | DispatchIndirect |
| 19 | CopyBuffer |
| 20 | CopyImage |
| 21 | CopyBufferToImage |
| 22 | CopyImageToBuffer |
| 23 | BlitImage |
| 24 | ResolveImage |
| 25 | ClearColorImage |
| 26 | ClearDepthStencilImage |
| 27 | ClearAttachments |
| 28 | FillBuffer |
| 29 | UpdateBuffer |
| 30 | PipelineBarrier |
| 31 | PipelineBarrier2 |
| 32 | SetViewport |
| 33 | SetViewportWithCount |
| 34 | SetScissor |
| 35 | SetScissorWithCount |
| 36 | SetLineWidth |
| 37 | SetDepthBias |
| 38 | SetBlendConstants |
| 39 | SetDepthBounds |
| 40 | SetStencilCompareMask |
| 41 | SetStencilWriteMask |
| 42 | SetStencilReference |
| 43 | PushConstants |
| 44 | SetCullMode |
| 45 | SetFrontFace |
| 46 | SetPrimitiveTopology |
| 47 | SetDepthTestEnable |
| 48 | SetDepthWriteEnable |
| 49 | SetDepthCompareOp |
| 50 | SetStencilTestEnable |
| 51 | SetRasterizerDiscardEnable |
| 52 | SetDepthBiasEnable |
| 53 | SetPrimitiveRestartEnable |
| 54 | SetDepthBoundsTestEnable |
| 55 | SetStencilOp |
| 56 | ExecuteCommands |
| 57 | ResetQueryPool |
| 58 | WriteTimestamp |
| 59 | WriteTimestamp2 |
| 60 | BeginQuery |
| 61 | EndQuery |
| 62 | CopyQueryPoolResults |
| 63 | SetEvent |
| 64 | ResetEvent |
| 65 | WaitEvents |
| 66 | WaitEvents2 |
| 67 | SetEvent2 |
| 68 | ResetEvent2 |
| 69 | BindDescriptorSets2 |
| 70 | PushConstants2 |
| 71 | NextSubpass |
| 72 | BeginRenderPass2 |
| 73 | EndRenderPass2 |
| 74 | NextSubpass2 |
| 75 | CopyBuffer2 |
| 76 | CopyImage2 |
| 77 | CopyBufferToImage2 |
| 78 | CopyImageToBuffer2 |
| 79 | BlitImage2 |
| 80 | ResolveImage2 |
| 81 | DispatchBase |
| 82 | SetDeviceMask |
| 83 | PushDescriptorSetKHR |
| 84 | PushDescriptorSetWithTemplateKHR |
| 85 | PushDescriptorSet2KHR |
| 86 | PushDescriptorSetWithTemplate2KHR |
| 87 | SetDepthClipEnableEXT |
| 88–104 | extended dynamic state 3 setter 群 |

## 実装済みのスタブと制限

- surface / swapchain / memory / format はすべて **仮想プレースホルダ・実測未転記**。
  表示は 1280×1024、画像 2～8 枚、BGRA8 / RGBA8 の UNORM と SRGB、
  FIFO / MAILBOX / IMMEDIATE を想定。acquire は空き画像を巡回して semaphore / fence を
  即 signal。present は binary wait を消費して画像を解放する。旧 swapchain は新規取得を停止する。
- 仮想ヒープ 8 GiB、型は local + visible + coherent、その cached 版、local 専用。
  map 時に 128 MiB の静的領域から 64 KiB 単位で連続確保する。各 allocation で保持するのは
  最後のウィンドウだけ。unmap 後も保持し、別範囲の map では重複部分だけ引き継ぐ。
  範囲外、二重 map、local 専用型は拒否。flush と invalidate は方向別に範囲の包絡を記録する。
  coherent 書き込みの自動検出、離れた範囲の永続化、GPU 読み戻しは未実装。
  メモリ要件は概算で alignment 256、型マスク 7。合成アドレスは逆参照できない。
- descriptor 更新は entry 単位で保持し submit 時に定義を転送する（上記）。
  null 書き込みはダミー資源へ置換するが nullDescriptor は false のまま。
  descriptor pool 全体上限 8192 entry、pipeline layout は先頭 8 set まで
  （VKD3D legacy bindless の 9 set 目・巨大配列は劣化）。shader はサイズと
  FNV-1a 32 bit に加えて転送用コピーを保持する。cache データは空、query 結果はゼロ。
- QueueSubmit / Submit2 はローカルでtimeline 値と fence を更新する。
  未通知の fence は無限待ち指定でも VK_TIMEOUT。未達の semaphore wait も待機しない。
  将来の signal を待つキュー投入、途中失敗時の同期状態の巻き戻し、GPU 上のイベント処理は未実装。
  カスタムアロケータは受理して無視。共有プールに排他制御はなく、並行利用時の安全性は未検証。

## 実装済みの Mac 転送

- 各 command buffer に転送専用の 32 KiB を追加。Begin / reset で両方を消去する。
  ヘッダは little endian の `u32 opcode | u32 payload_len`。ポインタと ABI の
  パディングを含めず、ハンドルは u64。ローカル記録とは opcode が異なる。
- 1〜7 は BeginRenderPass、EndRenderPass、BindPipeline、BindVertexBuffers、
  BindIndexBuffer、Draw、DrawIndexed。8〜14 は SetViewport、SetScissor、
  PushConstants、BindDescriptorSets、PipelineBarrier（件数のみ）、BeginRendering、
  EndRendering。15〜20 は CopyBuffer、UpdateBuffer、FillBuffer、Dispatch、
  ClearColorImage、CopyBufferToImage。
- 21〜48（2026-12-20 拡充）: ClearDepthStencilImage、ClearAttachments、CopyImage、
  CopyImageToBuffer、BlitImage、ResolveImage、DrawIndirect、DrawIndexedIndirect、
  DispatchIndirect、PipelineBarrier2（件数のみ）、NextSubpass、DynamicState
  （動的状態 setter 群を state id = ローカル opcode + raw u32×4 で汎用記録）、
  ResetQueryPool、WriteTimestamp、BeginQuery、EndQuery、ExecuteCommands（件数のみ、
  二次 buffer の展開は未対応）、PushDescriptorSet、DispatchBase、
  DrawIndirectCount、DrawIndexedIndirectCount、CopyBuffer2、CopyImage2、
  CopyImageToBuffer2、BlitImage2、ResolveImage2（領域は raw バイト列）、
  CopyQueryPoolResults、EventCommand。PushConstants2 は v1 の PushConstants、
  Begin/EndRenderPass2 は v1 の Begin/EndRenderPass として送る。
  受信側（vk_commands.py）は未実行の opcode を skip して件数をログする。
  未知 opcode も長さで skip + ログし、submit 全体を落とさない
  （切り詰めは従来どおりエラー）。
- 参照された graphics pipeline の頂点・フラグメント shader と先頭 binding の
  stride を送る。flags は 0。SPIR-V は 1 件 1 MiB、同時に 32 件まで保持し、
  module 破棄後も pipeline が参照中なら残す。送信にはヘッダ込みで交渉上限に収まる必要がある。
- compute / 複数 descriptor set（2026-12-20 レーンB）: `vkCreateComputePipelines`
  は compute shader・エントリポイント名・pipeline layout（set 最大 8、各 set の
  binding/type/count/stage）を保持し、bind 時に COMMAND_BATCH opcode 34
  `CreateComputePipeline` で送る。graphics pipeline は opcode 35
  `DefinePipelineLayout`（pipeline handle キー）で全 set layout を先行送信する。
  `BindDescriptorSets` は bind point・first set を問わず全 set を setup
  （資源転送＋`DefineDescriptorSet`）し、受信側は opcode 37
  `BindDescriptorSetsGeneric` で set index ごとに解決する（dynamic offset は
  Vulkan 順序で消費、未定義 set・null はダミー置換で劣化、submit は落とさない）。
  graphics set 0 は従来の固定レイアウト bind（binding 0 uniform / 1 texture）も
  併送し互換維持。`Dispatch` / `DispatchIndirect` / `DispatchBase` は opcode
  38 / 39 の compute batch としてパス外順序を保って送り、Mac 側
  `VulkanContext.dispatch_compute` が MoltenVK で実行する設計（storage
  buffer/image は fence 後 readback して受信側資源表へ書き戻す。**実機未検証**）。
  software / null receiver は実行せず劣化記録のみ。specialization constants
  付き compute pipeline は opcode 34 の flags で通知し dispatch を skip する。
  compute で書いた storage buffer は `gpu_written` 印で次回 submit の host
  mapping 再アップロードから保護する（明示 flush で解除）。storage image の
  host 側再アップロード保護は未実装。push descriptor（opcode 38 wire）は
  writes 本体未転送のまま skip。
- buffer は要求サイズで作成し、保持中の map 範囲と重なる場合に初回は全体を送る
  （最大 128 MiB、範囲外はゼロ）。以降は submit ごとに重なる部分だけを更新する。
- 連結後の記録列が交渉上限を超えた場合や別の転送が進行中の場合はログを残して
  転送を見送る。ローカルの同期結果はリモート側の成功を保証しない。

## 今後の拡張案

[プロトコル案](protocol-v2-design.md) に沿い、次の段階で実装する。

1. HELLO で命令セットの版、最大 payload、受信クレジットを合意する。記録時に構造体を
   フィールド単位で符号化し、ポインタとパディングを除外する。配列には件数と有無を明示し、
   必要な pNext は種別ごとに展開する。dispatchable も世代付き ID に変換し、セッション内で
   Mac のハンドルと対応付ける。参照中の破棄は最終利用バッチ完了まで遅延する。
2. QueueSubmit ごとに、依存する生成・更新、二次 command buffer を含む記録列、待機・通知を
   一つの論理バッチにし、キュー ID と連番を付ける。上限超過分は分割し、受信側は全片を
   検証してから実行する。未知 opcode、不正長、古い ID はバッチ全体を拒否し、ERROR と
   失敗位置を返してセッションを止める。未実行バッチを成功通知しない。
3. flush / unmap 時に変更範囲の内容を退避し、常時 map された coherent 領域は submit 時に
   前回との差分を採取する。参照命令より先に ID・offset・差分を送る。invalidate 時は
   Mac の完了後に必要な範囲を取得する。SPIR-V は SHA-256 とサイズで照合し、キャッシュに
   ない場合だけ本体を送る。ローカルの簡易ハッシュだけでは同一性を判定しない。
4. binary の消費、timeline の値、fence の世代とバッチ連番を Mac の完了通知に結び付ける。
   acquire は Mac 側で再利用可能な画像の予約、present は描画完了後の Mac 側表示要求とする。
   表示完了 ACK で画像とフレーム枠を返す。未完了は初期値 2 フレームまでとし、枠か受信
   バイトクレジットが尽きたら送信を止める。切断時は待機をエラーで解除する。
