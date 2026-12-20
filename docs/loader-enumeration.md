# Vulkan ローダー経由の仮想 ICD 列挙

Windows 実機では仮想 ICD DLL の直接プローブが成功済み。DXVK は Vulkan ローダーを経由して ICD を呼ぶため、次はローダーがマニフェストを読み、仮想 GPU を列挙できるか確認する。**Windows 実機でのローダー経由の列挙は2026-12-19に成功済み**（vulkan-1.dll 1.3.204、Apple M2 (M2RG stub) apiVersion 1.4.357、LOADER ENUMERATION PASSED）。ここで確認する範囲は物理デバイスの列挙まで。

## Windows 実機での手順

zip をフォルダ構成ごと展開し、プロジェクトルートで次の順に実行する。最初の出力が `64` であることを確認する。

```powershell
py -c "import struct; print(struct.calcsize('P') * 8)"
py tools\vk_loader_probe.py
py tools\vk_loader_probe.py --plain
```

1. 既定では `build-icd\m2rg_icd.json` の絶対パスを `VK_DRIVER_FILES` と旧ローダー用の `VK_ICD_FILENAMES` に設定する。**`Apple M2 (M2RG stub)` と `LOADER ENUMERATION PASSED`** が表示されれば成功。終了コードは 0。判定には名前中の `M2RG` を使う。
2. `--plain` は両変数をプロセス環境から外して通常のドライバ探索を試す。シェルの設定は変わらない。`vkCreateInstance` 成功で終了コード 0。Quadro 600 世代ではデバイス 0 件も、ドライバがなくインスタンス作成で -9（終了コード 1）になる場合も想定内。既定モードの結果とは分けて読む。

## 失敗時の切り分け

PowerShell で詳細ログを含めて見るには `py tools\vk_loader_probe.py --loader-debug 2>&1` を実行する。`VK_LOADER_DEBUG=all` が有効になる。読み込まれた JSON と DLL のパスを確認し、最後の -9 から上にたどって最初の警告やエラーを探す。

| 症状 | 確認と対処 |
| --- | --- |
| ローダー不在・読み込み不可（終了コード 2） | 探索一覧で System32 の vulkan-1.dll を確認。下記の公式 Runtime を導入する。特定のファイルを試すには `--loader PATH` を使う。 |
| マニフェスト不在（終了コード 1）・DLL 不在の警告 | zip の展開漏れを確認。ビルド環境なら `py tools\build_icd.py` で生成する。JSON の `ICD.library_path` が相対パスなら JSON のあるディレクトリを基準に DLL を探す。 |
| `VK_ERROR_INCOMPATIBLE_DRIVER`（-9） | `--loader-debug` で DLL の読み込みと必須関数を確認。`Failed to find required entrypoints` は必須関数が見つからず ICD が除外されたことを示す。直前の sparse 関数名に注目。インターフェース版の警告については下記参照。 |
| M2RG 以外だけ見える（既定で終了コード 1） | 両環境変数のパスがログに反映されたか確認する。管理者権限を外して試し、古いローダーなら更新する。 |
| アーキテクチャ不一致 | 64bit Python、System32 の64bitローダー、64bit ICD を揃える。SysWOW64 の DLL は32bit用。 |
| その他の VkResult | 失敗した関数名と数値を控える。-1/-2 はメモリ、-3 は初期化、-6/-7 はレイヤーや拡張を確認する。 |

### Windows ローダーの入手と同梱

通常 vulkan-1.dll は GPU ドライバに同梱される。対象機の Quadro 600 世代は Vulkan 非対応で、入っていない可能性が高い。GPU が非対応でもローダーは単独で動作し、仮想 ICD 一式があれば列挙に必要な追加コンポーネントはローダーだけ。

Runtime 単体配布は 1.4.313.0（2025年5月）で終了。[LunarG Vulkan SDK](https://vulkan.lunarg.com/sdk/home) をインストールし、インストール先の `Helpers\VulkanRT.exe` で System32 と SysWOW64 に導入する。

Khronos Vulkan-Loader は Apache-2.0。ライセンス表示などの条件を満たせば再配布できる。同梱する場合は公式配布物の64bit版を確認し、出所不明の DLL は使わない。System32 へ手動コピーせず、インストーラを使うかアプリの隣に配置する。隣に置いた DLL は `--loader` で明示指定できる。

## Linux での再現

64bit Python、C コンパイラ、`libvulkan.so.1` を用意する。Windows DLL 用の既定 JSON を残したまま、一時ディレクトリに .so と絶対パス指定のマニフェストを作る。

```sh
tmp=$(mktemp -d)
cc -std=c11 -shared -fPIC icd/m2rg_icd.c -o "$tmp/stub.so"
python3 tools/icd_manifest.py --library-path "$tmp/stub.so" -o "$tmp/icd.json"
python3 tools/vk_loader_probe.py --icd-json "$tmp/icd.json" --loader-debug
python3 tools/vk_loader_probe.py --plain
```

## 既知問題と ICD 側の対応

2026-12-19、Linux ローダー 1.3.275 で確認。当初 ICD は `vkGetPhysicalDeviceSparseImageFormatProperties` が未実装・未登録で、`Skipping this driver` の後に `vkCreateInstance` が -9 になっていた。同日 sparse スタブ（+2版）の追加・登録、`vk_icdGetPhysicalDeviceProcAddr` 実装、インターフェース版 5 対応を実施し、Linux ローダー経由で `Apple M2 (M2RG stub)`（API 1.4.357）の列挙成功（LOADER ENUMERATION PASSED）を確認済み。Windows 実機でも2026-12-19にローダー1.3.204経由で列挙成功を確認済み。
