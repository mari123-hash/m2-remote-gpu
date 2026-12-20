# Mac M2 実機 vulkaninfo 判定（2026-12-19）

入力: 悠雅の Mac 実機で取得した Vulkan Profiles 形式エクスポート
`VP_VULKANINFO_Apple_M2_0_2_2210.json`
（Apple M2 / driver 0.2.2210 / api-version 1.4.357）。
`tools/vulkaninfo_check.py` をプロファイル形式対応に修正し、
DXVK 3.2.1 必須要件（docs/dxvk-requirements.md §2・§3 全項目）と
突き合わせた結果。

凡例: **[事実]** = 実機JSON/一次資料で確認、**[推測]** = 設計上の推論、
**[未検証]** = 実機で未確認。

## 0. 結論

- **[事実] ドライバは KosmicKrisp ではなく MoltenVK 1.4.2**
  （driverID = VK_DRIVER_ID_MOLTENVK、driverInfo = 1.4.2、
  conformance 1.4.4）。apiVersion 1.4.357 申告。
  KosmicKrisp 実測は依然として未取得（別途要確認）。
- **[事実] DXVK 3.2.1 必須要件に対する不足は 5 項目のみ。**
  必須 feature 53 項目中 49 項目、必須拡張 6 種中 5 種を満たす。
  tessellationShader = True なので FL11_0 の素地はある。
- **[推測] 不足 5 項目はいずれも「DXVK フォークでの必須チェック緩和 +
  対象限定」で回避可能な性質のもので、DX11 目標（Assetto Corsa 想定）は
  まだ成立し得る。** ただし GS（geometry shader）を使うタイトル/エフェクトは
  動かない。compute エミュレーションは初期段階では不要と判断する（§3）。
- 通信は USB-C–Ethernet アダプタ無し（悠雅確認済み 2026-12-19）。
  予算 0 円のため新規購入前提にせず、**既存 LAN 経由**を前提とする。

## 1. 不足項目 全リスト [事実]

| # | 不足項目 | 種別 | 備考 |
|---|---|---|---|
| 1 | `geometryShader` = False | core feature | DXVK がデバイス拒否する真の必須。Metal に GS ステージ無し |
| 2 | `shaderCullDistance` = False | core feature | shaderClipDistance は True。SV_CullDistance 使用シェーダに影響 |
| 3 | `robustBufferAccess2` = False | EXT_robustness2 feature | 拡張自体は有り。core の robustBufferAccess は True |
| 4 | `nullDescriptor` = False | EXT_robustness2 feature | robustImageAccess2 は True |
| 5 | `VK_EXT_depth_clip_enable` 無し | 拡張 | depth_clip_control は有り（代替にはならない） |

任意項目の状況 [事実]: transform_feedback 無し（SO 作成失敗のみ）、
graphics_pipeline_library 無し、descriptor_buffer 無し、
fragment_shader_barycentric 有り、shaderFloat64 = False、
logicOp = False（FL11_1 条件の1つが欠ける。FL11_0 は可）、
vertexPipelineStoresAndAtomics / drawIndirectFirstInstance = True。

満たしている主要項目 [事実]: descriptorIndexing 一式
（UpdateAfterBind 上限は sampled images 等で 1,000,000、
maxUpdateAfterBindDescriptorsInAllPools = 1,073,741,824 と大きい）、
bufferDeviceAddress、scalarBlockLayout、timelineSemaphore、
dynamicRendering、synchronization2、inlineUniformBlock、
maintenance5 / maintenance6（Vulkan 1.4 core feature として True）、
VK_KHR_load_store_op_none、VK_KHR_swapchain、textureCompressionBC、
maxPushConstantsSize = 4096（要件 256 以上）、
maxImageDimension2D / framebuffer = 16384、maxColorAttachments = 8、
MSAA は最大 4x（framebufferColor/DepthSampleCounts = 1/2/4）。
queue family は graphics+compute+transfer が 4 本。

## 2. DXVK フォーク緩和でどこまで成立するか [推測・未検証]

DXVK は zlib ライセンスでフォーク可（dxvk-requirements.md §7）。
不足 5 項目それぞれの緩和方針:

1. **geometryShader**: `getFeatureList()` の require を外す。
   GS を使わないゲームはそのまま動く見込み。GS シェーダ作成時は
   D3D11 側で失敗を返す（stream-output と同じ扱い）のが正直な実装。
   申告を盛って True にするのは不可（Mac 側で実行できず落ちる）。
2. **shaderCullDistance**: require を外す。SV_CullDistance を使う
   シェーダはコンパイル/作成失敗になるが、DX11 タイトルでの使用は
   稀と推測。clip distance 側は True なので通常のクリッピングは可。
3. **robustBufferAccess2 / nullDescriptor**: require を外す。
   影響は (a) 範囲外バッファアクセスの安全化が core
   robustBufferAccess の範囲に後退、(b) 未バインドリソースを
   null descriptor で表現できず、DXVK 側でダミーリソースを
   バインドする経路が必要になる可能性がある。
   ここが 5 項目の中で最も実装確認が要る箇所 [未検証]。
   DXVK ソースで nullDescriptor 前提の分岐がどれだけあるか要調査。
4. **depth_clip_enable**: require を外し、depth clamp 意味論で代替。
   D3D の深度クリップと完全一致しないため、画面端・近平面付近で
   描画差異（アーティファクト）が出る可能性はあるが、
   起動不能にはならないと推測。

**Assetto Corsa 想定の成立見込み [推測・未検証]**:
AC 本体が GS / stream-output / SV_CullDistance を使うかは未確認。
2014 年発売の DX11 タイトルで、通常の車両・コース描画は
VS/PS 中心と推測されるため、フォーク緩和 + 対象限定で
「起動して走れる」可能性は十分ある。ただし CSP 等の MOD は
対象外とする。最終判定は仮想 ICD + フォーク DXVK を実ゲームに
当てる Phase 4/5 まで確定しない。

**GS を使う DX11 タイトルへの影響 [推測]**:
GS は DX11 世代では主に (a) パーティクル/草木の増幅、
(b) キューブマップ一括描画、(c) stream-output による
GPU パーティクル、に使われた。これらを使うタイトルは
該当エフェクトが欠けるか、シェーダ作成失敗で起動できない。
「DX11 ゲーム全般」ではなく「GS 不使用タイトル限定」が
本構成の正直な到達範囲。

## 3. compute エミュレーション要否

- **[推測] 初期段階では不要。** GS の compute 化は
  プリミティブ増幅・順序保証・ラスタライズ接続の再実装になり、
  仮想 ICD + ネットワーク越しという本構成の複雑さに
  さらに大きな層を足す。費用対効果が合わない。
- 再検討条件: 目標タイトルが GS 必須と判明した場合のみ。
  その場合もまず「対象タイトル変更」を先に検討する
  （kill criteria の精神: 無理なら早く畳む/縮小する）。

## 4. 次フェーズ具体計画

### 仮想 ICD 申告セット確定（Phase 4 前倒し設計）
- 申告は MoltenVK 実測値の部分集合を原則とし、不足 5 項目は
  正直に False / 拡張なしで申告する。DXVK フォーク側で
  require を緩和して受ける。
- apiVersion は 1.4 申告可（実測 1.4.357、maintenance5/6 等
  1.4 core feature が揃っている）。
- descriptor indexing 上限・limits・format properties は
  実測 JSON から転記する（盛らない）。
- MSAA 申告は最大 4x。D3D11.1 の 16x 要求は DXVK が
  フォールバックする（dxvk-requirements.md §5）。
- FL 申告は 11_0（logicOp = False のため 11_1 は不可）。

### Mac 三角形 PoC（Phase 2）
- 既存 LAN 経由（アダプタ無し・購入前提なし）で、
  Windows 側クライアント → Mac 側受信サーバ → MoltenVK 実 Vulkan
  実行部の順に接続する。まずオフスクリーン描画 → PNG 確認、
  次にウィンドウ表示。
- 実機待ち項目: iperf3 実測（既存 LAN の実効帯域・RTT、
  Windows 側有線 LAN 速度の不審点切り分け）、
  KosmicKrisp 実測（MoltenVK との比較。GS 等の不足が
  埋まるかは [未検証]）。
- kill criteria は dx11-roadmap.md の通り維持。

## 5. ツール修正内容

`tools/vulkaninfo_check.py`:
- Vulkan Profiles 形式（capabilities.device +
  capabilities.macos-specific のマージ）に対応。
  従来はデバイスを発見できず誤判定していた。
- 必須 feature リストを DXVK 3.2.1 require=true 全項目
  （core 22 + 1.1 2 + 1.2 14 + 1.3 8 + robustness2 2 +
  maintenance5/6 2 = 50 判定項目）に拡張。
- 必須拡張の `VK_EXT_load_store_op_none` を
  正しい `VK_KHR_load_store_op_none` に修正。
- 実機 JSON で実行し、上記不足 5 項目を正しく NG 判定
  することを確認済み（2026-12-19、Muse 側）。
