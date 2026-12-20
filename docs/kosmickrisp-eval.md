# KosmicKrisp 評価（2026-12-20 調査、実機未検証）

MoltenVK 1.4.2（M2 実測、docs/vulkaninfo-m2-verdict.md）で不足する
5 項目 — `geometryShader` / `shaderCullDistance` /
`robustBufferAccess2` / `nullDescriptor` /
`VK_EXT_depth_clip_enable` — が KosmicKrisp（Mesa の Vulkan-on-Metal
ドライバ）で埋まるかを、2026-12 時点の公開資料で調べた結果。

凡例: **[事実]** = 一次資料/実測レポートで確認、**[推測]** = 推論、
**[未検証]** = 悠雅の M2 実機では未確認。本書の結論はすべて
「M2 実機で vulkaninfo を取るまで未検証」である。

## 0. 結論

- **[事実] 不足 5 項目は、少なくとも M3 Pro / macOS 27.2.1 /
  Vulkan SDK 1.4.370 の KosmicKrisp 実測レポートでは全て True/有り**
  （§2）。DXVK 3.2.1 の必須要件を無改変で満たす可能性が出てきた。
  ただし M2 / macOS 26 では拡張の露出が世代・OS で変わり得るため
  **[未検証]**。実機測定（§4）が白黒をつける。
- **[事実] 前提条件は Apple Silicon + macOS 26 以上（Metal 4）。**
  macOS が 26 未満なら KosmicKrisp は使えず、MoltenVK + DXVK フォーク
  緩和が引き続き本線。まず macOS バージョン確認が分岐点。
- **[事実] descriptor indexing 上限は MoltenVK と同等以上**
  （UpdateAfterBind 系 1,048,576、§2）。VKD3D-Proton の「100 万個」
  要求は上限値の上では満たす。ただし transform feedback /
  mesh shader / descriptor buffer は無く（§3）、DX12 経路の
  再判定は「上限は通るが他の必須条件が残る」状態。
- 導入は LunarG Vulkan SDK（無料）をホーム配下に入れ、
  `VK_DRIVER_FILES` で ICD を明示選択する形が、既存の Homebrew
  MoltenVK 環境を壊さない（§4）。予算 0 円、セキュリティ設定変更なし。

## 1. KosmicKrisp の現状 [事実]

- LunarG が設計・実装・保守する Vulkan-on-Metal ドライバ。Google が
  スポンサー（Android Emulator 用）。Mesa の Vulkan ドライバ
  フレームワーク + NIR コンパイラ基盤。Mesa 26.0 で upstream 化。
- Vulkan 1.3 CTS 合格 2025-10、**Vulkan 1.4 CTS 合格 2026-09**、
  Khronos の conformant 製品リスト掲載。MoltenVK は Khronos が
  deprecated とし、Apple Silicon + macOS 26+ では KosmicKrisp が
  推奨経路。Intel Mac / macOS 26 未満 / iOS は MoltenVK が引き続き
  推奨（KosmicKrisp は Intel 非対応、iOS 未対応）。
- Metal 4 前提のため **macOS 26 以上必須**。初期の 1.3 版は
  macOS 15+ だったが、現行版は Metal 4 に一本化されている。
- 入手方法は 2 つ: (1) LunarG macOS Vulkan SDK（2026-09 から
  KosmicKrisp が SDK の中核構成、2026-12-15 の SDK 1.4.370.0 が
  最新）、(2) Mesa ソースから自前ビルド
  （`-Dplatforms=macos -Dvulkan-drivers=kosmickrisp`、Xcode +
  Homebrew 依存多数）。本プロジェクトでは (1) が現実的。
- SDK 1.4.370.0（2026-12-15）で **Geometry Shaders support** が
  明記された。あわせて BC フォーマットは GPU 対応時のみ露出する
  よう修正、M1/M2 vs M3 で Metal ワークアラウンドを世代別調整。
- Mesa 公式ドキュメントは「M1/M2 + macOS 26 は新しい拡張/機能の
  露出で問題がかなり多い」と警告している。M2 実機で 5 項目全てが
  True になる保証はない **[未検証]**。

出典:
- Khronos blog: https://www.khronos.org/blog/from-portability-to-conformance-a-new-chapter-for-layered-vulkan-on-apple
- LunarG SDK 1.4.370.0: https://www.lunarg.com/lunarg-releases-vulkan-sdk-1-4-370-0/
- LunarG 1.4 conformance: https://www.lunarg.com/kosmickrisp-achieves-vulkan-1-4-conformance-on-apple-silicon/
- Mesa docs: https://docs.mesa3d.org/drivers/kosmickrisp.html
- LunarG macOS SDK getting started: https://vulkan.lunarg.com/doc/view/latest/mac/getting_started.html

## 2. 不足 5 項目と上限の比較

M3 Pro / macOS 27.2.1 / driverInfo=vulkan-sdk-1.4.370 /
conformance 1.4.6.2 の gpuinfo 実測レポート（2026-12-19 投稿）
[事実]: https://vulkan.gpuinfo.org/displayreport.php?id=54370

| 項目 | MoltenVK 1.4.2 (M2実測) | KosmicKrisp (M3 Pro実測) |
|---|---|---|
| geometryShader | False | **True** |
| shaderCullDistance | False | **True**（maxCullDistances=8） |
| robustBufferAccess2 | False | **True** |
| nullDescriptor | False | **True** |
| VK_EXT_depth_clip_enable | 無し | **有り**（depthClipEnable=True） |
| logicOp | False（FL11_1不可） | **True** |
| tessellationShader | True | True |
| textureCompressionBC | True | True |
| maxPushConstantsSize | 4096 | **256**（DXVK要件ちょうど） |
| UpdateAfterBind 上限（sampled images等） | 1,000,000 | **1,048,576** |
| maxUpdateAfterBindDescriptorsInAllPools | 1,073,741,824 | 4,294,967,295 |
| MSAA（framebufferColorSampleCounts） | 最大 4x | 1/2/4/8/16/32/64（M3 Pro値） |
| maxColorAttachments | 8 | 8 |
| apiVersion | 1.4.357 申告 | 1.4.370 |

裏付けの経緯 [事実]: robustness2 一式（nullDescriptor /
robustBufferAccess2 含む）は 2026-05 に Mesa へ入り
（MR 41313）、shaderCullDistance と VK_EXT_depth_clip_enable は
2026-08 に実装、geometry shader は SDK 1.4.370（2026-12-15）で
サポート明記。つまり 5 項目は「最近そろった」もので、古い SDK
（1.4.363 以前）では geometryShader が無い可能性がある。
**測定には SDK 1.4.370 以降を使うこと。**

注意点:
- **[推測] maxPushConstantsSize=256 は DXVK 要件（256 以上）を
  ちょうど満たすが、余裕はない。** DXVK フォーク緩和側で push
  constant を増やす変更は入れないこと。
- **[未検証] M2 / macOS 26 で同じ値になるか。** 世代別
  ワークアラウンドと Mesa の警告（§1）から、拡張が隠れる可能性は
  ある。MSAA 上限も M2 では 4x の可能性が高い [推測]。
- **[推測] 5 項目が埋まれば DXVK 無改変 DLL が仮想 ICD の申告
  （KosmicKrisp 実測値へ更新後）を受け入れる見込み**だが、仮想 ICD
  の申告セット更新と Mac 側実行部が KosmicKrisp 上で実際に
  描画できるかは別問題で、どちらも [未検証]。フォーク緩和は
  保険として維持する。

## 3. DX12 / VKD3D 観点（descriptor buffer・mesh・transform feedback）

- **descriptor indexing 上限 [事実]**: §2 の通り 1,048,576 で
  VKD3D-Proton の 100 万要求を上限値では満たす。cyberpunk-verdict.md
  の「上限が届くか未検証」は、少なくとも M3 Pro 実測では
  「届く」に更新できる。M2 実機値は [未検証]。
- **VK_EXT_descriptor_buffer [事実: 実測レポートに無し]**。
  上記 gpuinfo レポートの拡張一覧に含まれない。XDC 2026 の
  ロードマップでも「Descriptor heaps」は将来項目。
- **VK_EXT_mesh_shader [事実: 実測レポートに無し]**。XDC 2025 の
  将来目標に mesh shaders が挙がり、2026 時点でも未露出とみられる。
- **VK_EXT_transform_feedback [事実: 無し]**。2026-08 の第三者
  検証（Mesa 26.2.1 / 26.3-devel、M4）でも「KosmicKrisp does not
  expose VK_EXT_transform_feedback」と明記。DXVK では stream-output
  作成失敗のみで済む任意項目だが、VKD3D 側の扱いは要確認 [未検証]。
- したがって **[推測] DX12 再判定は「descriptor 上限の壁は越えたが、
  descriptor buffer / mesh / transform feedback の壁が残る」**。
  Cyberpunk 2077 目標の復活にはならない（ホスト CPU/RAM と
  通信の壁も不変）。DX11 目標にとっては §2 が本命。

出典（§3）:
- gpuinfo レポート（上記）
- LunarG XDC 2026 update: https://www.lunarg.com/lunarg-at-xdc-2026-kosmickrisp-update/
- LunarG XDC 2025 overview: https://www.lunarg.com/lunarg-at-xdc-2025-kosmickrisp-overview/

## 4. Mac 実機での導入・測定手順（予算0、既存環境を壊さない）

前提: 現在の Mac 側は Homebrew の molten-vk / vulkan-loader /
glslang で動いている（実機検証済み）。これを置き換えず、
KosmicKrisp は SDK をホーム配下に並置して環境変数で切り替える。

1. **macOS バージョン確認**（分岐点）: Appleメニュー →
   このMacについて。**26 未満ならここで終了**し、バージョンだけ
   共有する（MoltenVK 本線継続）。26 以上なら次へ。
2. LunarG Vulkan SDK for macOS（**1.4.370 以降**）を
   https://vulkan.lunarg.com/sdk/home から取得し、インストーラで
   **ホーム配下**（例 `~/VulkanSDK/1.4.370.0`）へ入れる。
   「System Global Installation」（/usr/local へのコピー）は
   **チェックを外す**。既存の Homebrew MoltenVK には触らない。
   KosmicKrisp は現行 SDK の中核構成だが、古い SDK では任意
   コンポーネント `com.lunarg.vulkan.kosmic` の追加が要る場合が
   ある（Maintenance Tool から追加可能）。
3. ターミナル（zsh）で ICD を明示選択して測定する。
   `setup-env.sh` は両ドライバを有効化する場合があるため、
   `VK_DRIVER_FILES` で KosmicKrisp の manifest だけに絞る:

   ```sh
   source ~/VulkanSDK/1.4.370.0/setup-env.sh
   ls "$VULKAN_SDK/share/vulkan/icd.d/"
   export VK_DRIVER_FILES="$VULKAN_SDK/share/vulkan/icd.d/libkosmickrisp_icd.json"
   vulkaninfo --summary
   ```

   成功判定: summary の GPU が `driverName = KosmicKrisp` を示す
   こと。`MoltenVK` と出たら ICD 選択が効いていない
   （manifest のファイル名を ls の実物に合わせる）。
   manifest 名 `libkosmickrisp_icd.json` は SDK 同梱物の実例で
   確認済みだが、版で変わり得る [未検証: 実機の ls が正]。
4. 全量取得と判定:

   ```sh
   cd ~/Downloads/m2-remote-gpu
   vulkaninfo --json > ~/vulkaninfo-kosmickrisp.json
   vulkaninfo > ~/vulkaninfo-kosmickrisp.txt
   python3 tools/vulkaninfo_check.py ~/vulkaninfo-kosmickrisp.json
   ```

   成功判定: 不足 5 項目が全て `[OK ]` で
   `VERDICT: all hard requirements present` になること。
   あわせて optional 行の transform_feedback / descriptor_buffer /
   mesh_shader と maxPushConstantsSize を記録する。
   JSON 2 ファイルと判定出力を Muse に共有する。
5. 受信サーバが KosmicKrisp で描画できるかの確認（測定の次段、
   同じターミナルで環境変数を維持したまま）:

   ```sh
   python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window
   ```

   Windows 側から通常通り `py tools\vk_submit_demo.py 192.168.1.10`
   を実行し、ブラウザに三角形が出れば KosmicKrisp 実行経路も
   通ったことになる [未検証]。なお受信サーバは物理デバイス
   index 0 を選ぶため、両 ICD が列挙される環境では
   `VK_DRIVER_FILES` による絞り込みが必須（`M2RG_VK_DEVICE_INDEX`
   は同名デバイス間の tie-breaker 用に用意した）。
6. 後片付け: ターミナルを閉じれば環境変数は消え、既存の
   Homebrew MoltenVK 経路に戻る。SDK を消す場合は
   `~/VulkanSDK/1.4.370.0` フォルダ削除のみでよい。

## 5. 未検証・残課題

- M2 + 悠雅の macOS バージョンでの 5 項目・上限・MSAA 上限の実測。
- KosmicKrisp 上で受信サーバ（vulkan_ctypes）が実際に描画できるか。
  特に portability subset を有効化しない経路、BC テクスチャ、
  MSAA resolve、MRT、depth/stencil の各実装は実機未検証
  （docs/mac-renderer-formats.md）。
- 仮想 ICD の申告セットを KosmicKrisp 実測値へ更新するかは
  実測後に判断（盛らない原則は維持）。
- 性能比較（MoltenVK vs KosmicKrisp の bench3d）は実測後に実施。
  LunarG は 1.3 時点から約 3 倍高速化したと主張 [事実: 主張の存在]。
