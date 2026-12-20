# DXVK フォーク緩和パッチ

- 対象: DXVK v3.2.1（tag v3.2.1、commit 83247ae03db742faee609d31619a86dcdbfe0a3e）
- ライセンス: zlib（原著表示保持、改変版であることを明記）
- `0001-relax-required-features-m2.patch`: M2/MoltenVK実測で欠ける5項目
  （geometryShader / shaderCullDistance / depthClipEnable /
  robustBufferAccess2 / nullDescriptor）を必須→任意に緩和。
  `src/dxvk/dxvk_device_info.cpp` の getFeatureList() のみ変更。
  対応デバイスでは従来通り有効化される。
- 注意: これはデバイス拒否を回避するだけ。下流コードが
  nullDescriptor（未バインドdescriptor）やdepthClipEnable構造体を
  前提にしている箇所は別途代替実装が要る（docs/dxvk-fork-plan.md参照）。
  GS使用タイトルは描画欠落/失敗しうる。
- 適用: DXVKソースで `git apply 0001-relax-required-features-m2.patch`
  ビルドは2026-12-19にLinuxクロスで成功（llvm-mingw 20261215 ucrt +
  Meson 1.12.1/Ninja 1.13.2 + glslang 16.7.0、sudo無し）。
  再現: `python3 tools/build_dxvk_fork.py`、成果物 `dxvk-fork/artifacts/`
  （d3d11.dll 8,286,208 bytes sha256 782ea7ef…、dxgi.dll 5,632,000 bytes
  sha256 64c80f6a…、PE32+ x86-64、LICENSE同梱）。Windows実機ロードは未検証。
  詳細: docs/dxvk-fork-plan.md「Linux クロスビルド手段の確保と実績」。
- 無改変DLLは dxvk/ に同梱（公式リリース、zipのみ、git対象外）。
  まず無改変で仮想ICD拒否ログを確認してからフォーク版と比較する。
- 下流確認（v3.2.1ソースgrep）: geometryShaderは
  src/dxvk/dxvk_device.cpp で既に条件分岐あり。
  nullDescriptorは src/dxvk/dxvk_descriptor_info.{h,cpp} の
  m_nullDescriptors 経路が前提のため、ダミーリソース代替が本丸。
  depthClipEnableは graphics_state/context/cmdlist 等複数箇所。
