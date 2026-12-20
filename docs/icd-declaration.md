# 仮想ICD申告セット（2026-12-19 確定、2026-12-20 拡張拡充）

機械可読マニフェスト: `icd/icd_capabilities.json`
検証コード: `src/m2rg/icd_caps.py`（テスト `tests/test_icd_and_triangle.py`）
根拠: Mac M2 / MoltenVK 1.4.2 実測（docs/vulkaninfo-m2-verdict.md）

## 原則

- 申告は Mac 側が**実測で実行できる範囲の部分集合**。盛らない。
  盛ると DXVK のチェックは通っても描画命令が Mac 側で落ちる。
- 実測に無い値は書かない。limits は実測できた項目だけを転記し、
  未転記の上限値が必要になったらプロファイルJSONから転記してから使う。
- `VK_KHR_portability_subset` はプロファイルの macos-specific 節で
  確認できたが、仮想デバイスは portability subset デバイスではない
  ため申告しない（docs/icd-extensions.md）。
- 2026-12-20: 実測デバイス拡張129種中127種を実測 specVersion で申告
  （Metal ハンドル系2種のみ除外）。feature/property/形式も実測転記。
  生成は `tools/gen_icd_caps.py`、詳細は docs/icd-extensions.md。

## 申告内容サマリ

- apiVersion 1.4.357、D3D11 Feature Level **11_0**
  （tessellationShader=True で 11_0、logicOp=False のため 11_1 は不可）
- DXVK 3.2.1 必須 feature 50判定項目中 46項目 True、
  必須拡張6種中5種を申告
- limits（実測転記）: maxPushConstantsSize 4096（要件256以上）、
  maxImageDimension2D / framebuffer 16384、maxColorAttachments 8、
  descriptor update-after-bind sampled images 1,000,000、
  maxUpdateAfterBindDescriptorsInAllPools 1,073,741,824
- MSAA 最大 4x（1/2/4）。D3D11.1 の 16x 要求は DXVK フォールバック前提
- queue family: graphics+compute+transfer が4本

## 不足5項目 = DXVKフォーク緩和項目（正直申告）

| 項目 | 申告 | フォーク側の対処 | 影響 |
|---|---|---|---|
| geometryShader | false | require解除、GS作成は失敗を返す | GS使用タイトル/エフェクト不可。対象はGS不使用DX11に限定 |
| shaderCullDistance | false | require解除 | SV_CullDistance使用シェーダ作成失敗（DX11では稀と推測） |
| robustBufferAccess2 | false | require解除 | 範囲外アクセス安全化は core robustBufferAccess 範囲に後退 |
| nullDescriptor | false | require解除＋ダミーリソース・バインド経路の要否調査 | 5項目中もっとも実装確認が要る箇所 [未検証] |
| VK_EXT_depth_clip_enable | 拡張なし | require解除、depth clamp意味論で代替 | 近平面・画面端で描画差異の可能性 [未検証] |

compute による GS エミュレーションは初期スコープ外
（vulkaninfo-m2-verdict.md §3）。

## 申告しない任意項目

transform feedback / graphics pipeline library / descriptor buffer /
descriptor heap / mesh shader / conservative rasterization は実測で
無く申告しない（個別判定は docs/icd-extensions.md）。sparse 系は
実測 false。fragment shader interlock と present 系（present id/wait、
swapchain maintenance1、HDR metadata）は実測にあるため 2026-12-20 に
申告した。仮想 present は同期完了するので present wait / fence の
意味論は合う。

## 検証の仕組み（申告と実測の矛盾防止）

- `src/m2rg/dxvk_requirements.py` が DXVK 必須要件と
  「実測で不足している5項目」の単一情報源。
  `tools/vulkaninfo_check.py`（実機スクリーニング）と
  `icd_caps.validate_manifest()`（申告検証）が同じリストを使うため、
  判定基準と申告がずれることがない。
- validate_manifest は、不足5項目を True / 拡張ありに書き換えると
  失敗する。再実測なしに申告を盛れない。
- `icd_caps.check_against_vulkaninfo(manifest, data)` は実機
  vulkaninfo JSON と突き合わせ、「申告Trueなのに実測False/無し」を
  エラーにする。逆（実測Trueを申告False）は保守的申告として許容し
  info で報告する。KosmicKrisp 等で再実測したらまずこれを通すこと。
- テストでは実測相当の合成プロファイルJSONで
  vulkaninfo_check が不足5項目だけ NG になることも確認済み。

## 未検証

- この申告でフォークDXVKが実際に起動するか（Phase 4）
- nullDescriptor 前提分岐が DXVK ソースにどれだけあるか
- KosmicKrisp 実測（不足が埋まるか不明）
- format properties の転記（BC系・深度系など、ICD実装時に実測転記）
