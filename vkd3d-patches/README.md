# VKD3D-Proton フォーク緩和パッチ

- 対象: VKD3D-Proton v3.2（tag v3.2、commit 16ff748bd71a8662ac993fdf66f79370357608c4）
- ライセンス: LGPL-2.1-or-later（原著表示保持、改変版であることを明記。
  配布時は LGPL の条件に従う）
- `0001-relax-required-features-m2.patch`: M2/MoltenVK 1.4.2 実測で欠ける
  硬い必須チェック 4 件（transformFeedbackQueries /
  single-texel alignment / robustBufferAccess2 / nullDescriptor）を
  ERR+E_INVALIDARG から WARN+継続に緩和し、legacy 経路の sampler
  ヒープ最大数を Vulkan 上限（M2 では 1024）に clamp する。
  `libs/vkd3d/device.c` のみ変更（+32/-8 行）。
- 注意: これはデバイス拒否を回避するだけ。nullDescriptor の代替実装は
  入っておらず、descriptor heap 初期化等の null 書き込みはそのまま
  発行される（MoltenVK の挙動は未検証）。stream output / geometry
  shader / mesh shader 使用タイトルは動かない。申告 FL は 11_0 止まり。
  詳細: docs/vkd3d-requirements.md。
- 適用: VKD3D ソースで `git apply 0001-relax-required-features-m2.patch`
  ビルドは 2026-12-20 に Linux クロスで成功（llvm-mingw 20261215 ucrt +
  Meson 1.12.1/Ninja 1.13.2 + glslang 16.7.0、sudo 無し）。
  再現: `python3 tools/build_vkd3d_fork.py`、成果物 `vkd3d-fork/artifacts/`
  （d3d12.dll 487,424 bytes sha256 972dd950…、
  d3d12core.dll 6,483,968 bytes sha256 cb9b873b…、PE32+ x86-64、
  LICENSE/COPYING/AUTHORS 同梱）。dxgi.dll は DXVK フォーク版を使う。
  Windows 実機ロードは未検証。
- 無改変版は公式リリース tarball（vkd3d-fork/dl/vkd3d-proton-3.2.tar.zst、
  sha256 48c7bec7…）の x64 DLL。まず無改変で仮想 ICD 拒否ログを
  確認してからフォーク版と比較する。
