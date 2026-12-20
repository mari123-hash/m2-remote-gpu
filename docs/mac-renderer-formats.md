# Mac側レンダラ拡充: BC/sRGB・depth/stencil・MSAA・MRT（2026-12-20）

DX11/DX12 ゲームで必須の要素のうち、Mac 側レンダラ
（software / Vulkan）の未対応を特定し、実装可能なものを実装した
記録。**Vulkan 経路の新規部分はすべて実機未検証**。software 経路は
テストで検証済み（tests/test_mac_renderer_formats.py）。

## 対応表

| 要素 | 従来 | 今回 | software | Vulkan (Mac GPU) |
|---|---|---|---|---|
| BC1-BC5 圧縮テクスチャ | 未対応（format_code 1-3 のみ、他はセッション即死） | format_code 10-21 追加 | CPU デコード実装 | VkFormat 131-142 へパススルー |
| BC6H/BC7 | 未対応 | format_code 22-25 追加 | チェッカーボード劣化 + degraded 記録 | VkFormat 143-146 へパススルー |
| sRGB テクスチャ | SRGB は UNORM 転送 | RGBA8_SRGB(4)/BGRA8_SRGB(5)/BC*_SRGB 追加 | 保存バイト維持（表示バッファが sRGB のため往復で一致）+ 変換ヘルパ | 真の *_SRGB VkFormat |
| R8 テクスチャ | サンプリングが 4bpp 前提で壊れていた | 修正 | グレー展開 | R8_UNORM (9) |
| depth | PIPELINE_DEPTH で D32 | 変更なし | 実装済み | 実装済み（実機確認済み） |
| stencil | 無し | SetStencilState (opcode 24) 追加 | compare/op/writeMask 実装、clear=0 | D32_SFLOAT_S8_UINT + pipeline stencil state |
| MSAA 解決 | 1x 固定 | PIPELINE_MSAA4 (flag 8) 追加 | 2x2 スーパーサンプリング + box resolve | 4x color/depth + resolve attachment |
| 複数レンダーターゲット | 1 枚固定 | SetColorAttachmentCount (opcode 25、1-8) 追加 | 副アタッチメント確保+clear のみ（劣化記録） | MRT renderpass（readback は attachment 0） |
| mip チェーン | mip>1 でセッション即死 | base level のみ受理 | base のみ | base のみ（mipLevels=1） |
| 未知 format_code | セッション即死 | 劣化受理 | チェッカーボード | 1x1 マゼンタ差し替え |

劣化はすべて `renderer.degraded` に理由付きで記録され、フレームは
提示され続ける。1 つの未対応リソースでセッションを落とさないのが
原則（DXVK 初期化探索で未知の要求が来てもログが残る）。

## 実装メモ

- 形式表は `src/m2rg/texture_formats.py` が正。protocol の
  format_code ↔ VkFormat 対応、upload サイズ（ブロック形式は
  4x4 ブロック単位）、BC1-BC5 デコード、sRGB 変換、チェッカー
  ボード生成を持つ。ICD 側が実 VkFormat から format_code へ
  変換する際は `CODE_BY_VK_FORMAT` を使う（ICD 側の対応は別レーン）。
- Vulkan デバイス生成で、デバイスが申告する範囲で
  `textureCompressionBC` / `geometryShader` / `tessellationShader` /
  `shaderCullDistance` を有効化するようにした。BC イメージ作成には
  feature 有効化が必須。MoltenVK では geometryShader 等は申告
  されないので有効化されず、従来通り。KosmicKrisp では有効化
  される見込み [未検証]。
- 物理デバイス選択: 両 ICD 列挙時は同名 "Apple M2" が並び得るため、
  `VK_DRIVER_FILES` での絞り込みが正。`M2RG_VK_DEVICE_INDEX` は
  tie-breaker。デバイス名一覧は verbose ログに出る。
- MSAA は MoltenVK 実測上限 4x に合わせた。KosmicKrisp の上限は
  M2 実測待ち（docs/kosmickrisp-eval.md）。
- MRT の副アタッチメントは readback しない。fragment shader が
  location 1 以降を書かない場合、その内容は不定（Vulkan 仕様通り）。
- stencil は front/back 共通状態。depth flag 無しでも stencil
  有効時は depth+stencil アタッチメントを作る（depth test 自体は
  PIPELINE_DEPTH 時のみ）。

## 未対応のまま残るもの

- BC6H/BC7 の software デコード（GPU パススルーが本線のため優先度低）。
- mip レベル転送・サンプリング（base のみ。遠景のちらつきは残る）。
- sampler 状態転送（nearest/clamp 固定。別レーンの descriptor 経路と連動）。
- ブレンド状態・ラスタライザ状態の転送（pipeline flags 方式の限界。
  DXVK 実コマンド経路の拡充は別途）。
- compute / storage image / UAV 系（DX12 経路の前提。未着手）。
