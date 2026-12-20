# DXVK 3.2.1 限定フォーク計画（Phase 4）

対象は Windows 10 の自作 DX11 アプリから仮想 ICD 経由で M2 に描画する実験。
フォーク作成・ビルド・実機起動は未実施。[要件調査](dxvk-requirements.md) と
[M2 実測](vulkaninfo-m2-verdict.md) に基づく。Assetto Corsa の GS 依存は未確認。

## 再現条件

1. [上流](https://github.com/doitsujin/dxvk) の 3.2.1 相当のソースを
   submodule 込みで取得し、RELEASE と完全な SHA を記録する。調査時の
   master 882df46 との差分を確認する。zlib の原著表示と LICENSE を保持し、
   改変版と明記する。配布前に依存物のライセンスも確認する。
2. Windows では MSYS2 の MinGW-w64 x64 環境に Git、C/C++ コンパイラ、
   Python、Meson、Ninja、glslangValidator を用意する。固定版の README と
   meson.build で必要バージョン、追加ツール、ビルドオプションを要確認。
   まず無改変で `meson setup build64 --buildtype=release`、
   `meson compile -C build64` を試し、フォークは別ビルドディレクトリで比較する。
   自作 x64 exe 隣に同一ビルドの d3d11.dll と dxgi.dll を置く。
   x86 は別ツールチェーンと同ビット数の ICD が必要。システム DLL 置換や
   アンチチート対象のテストは行わない。
3. `python3 tools/dxvk_gap_report.py` で [申告](../icd/icd_capabilities.json)
   を検証する。これは能力表であり、Windows ローダー用 ICD JSON は下記コマンドで生成する。
   ICD の feature 照会と拡張列挙を表と照合し、未実装部分は公開しない。
   DXVK のデバイスログで仮想 ICD の選択を確認する。実測更新時は
   [申告手順](icd-declaration.md) に従い実機 JSON と再照合する。

## Phase 4 仮想 ICD の初期化・記録スタブ（Windows 全手順 UNVERIFIED）

Phase 3 は 2026-12-19 に実機確認済み。今回の [C スタブ](../icd/m2rg_icd.c)
は x64 の直接呼び出し試験用。Linux では GCC ビルドと ctypes プローブを確認した。
[生成ツール](../tools/icd_manifest.py) は既存の申告検証を通し、API 版を実測・
スタブと照合する。ローダー JSON に入るのは形式版、DLL パス、API 版のみ。
申告更新時には C の定数も更新してプローブを再実行する。

リポジトリ直下で Linux から確認する場合

```sh
gcc -std=c11 -Wall -Wextra -Werror -shared -fPIC icd/m2rg_icd.c -o /tmp/m2rg_icd.so
python3 tests/test_icd_stub.py /tmp/m2rg_icd.so
PYTHONPATH=src python3 -m unittest discover -s tests -p test_icd_stub.py
```

Windows、MinGW-w64 x64、MSVC、Windows ローダー、DXVK 実行はすべて **UNVERIFIED**。
MSYS2 MINGW64 シェルで x64 GCC と x64 Python を使う想定。
`__declspec(dllexport)` で公開するため x64 では .def 不要の想定。
DLL と JSON は同じディレクトリに置く。

```sh
mkdir -p build-icd
x86_64-w64-mingw32-gcc -std=c11 -Wall -Wextra -Werror -shared icd/m2rg_icd.c -o build-icd/m2rg_icd.dll
python tools/icd_manifest.py --library-path '.\m2rg_icd.dll' -o build-icd/m2rg_icd.json
python tests/test_icd_stub.py build-icd/m2rg_icd.dll
```

プローブは DLL を直接ロードする。ローダー JSON の読み込みや DXVK 起動は検証しない。
### 実装済み（Linux x64 直接 ABI 試験）

- ICD インターフェース版 2～5。物理デバイス 1 個、レイヤー 0 件、デバイス拡張 6 件。
  instance は VK_KHR_surface、VK_KHR_win32_surface、VK_EXT_debug_utils を列挙する。
  カスタムアロケータは受理して無視する。debug utils はハンドル管理と no-op のみ。
- Features2 と CreateDevice は core、Vulkan 1.1～1.4、maintenance5/6、robustness2 の
  同じ値を使用する。未知の pNext は無視する。Properties2 は実測済みの core limits・MSAA と
  descriptor indexing 上限 2 件（Vulkan 1.2 集約構造体にも反映）、
  Vulkan 1.1 properties（subgroup 等）と robustness2 properties を含む。
  core limits は vulkaninfo プロファイルの実測値を全件転記した。
- graphics + compute + transfer の実測 4 ファミリに各 16 個の仮想キュー枠。
  memory / format / surface / swapchain は **仮想プレースホルダ・実測未転記**。
  map、buffer / image と view、descriptor、shader、pipeline、command pool / buffer、
  fence、binary / timeline semaphore、即時 submit、仮想 acquire / present の直接呼び出しに対応。
  [記録形式と制限](cmdbuf-recording.md)、[初期化試験](../tests/test_icd_device.py) を参照。
- Linux では通常版と freestanding 版の直接プローブ、通常版でローダー 1.3.275 経由の
  列挙、デバイス生成、2 本目のキュー取得、空の QueueSubmit を確認。
  Windows x64 DLL はクロスビルドのみ。実機および DXVK 初期化は未検証。

### 未実装・未検証

- maintenance6 の sType は Vulkan ヘッダ 1.4.363 で照合済み（features 1000545000 /
  properties 1000545001）。互換入力 1000546000 の先頭 feature も引き続き扱う。
  BindMemoryStatus は 1000545002 として扱う。実機での照合は未実施。
- Vulkan 1.2/1.3/1.4 集約 properties と単独拡張 properties は 2026-12-20 に拡充済み
  （[icd-coverage.md](icd-coverage.md)）。maxBufferSize は 8 GiB でヒープ申告と整合。
  完全な descriptor 内容、シェーダコンパイル、描画の完全実行、実表示、
  非同期完了と並行利用は未対応。

次は Windows で直接プローブ後、プロセス限定で `VK_DRIVER_FILES` に生成 JSON の
Windows 絶対パスを指定し、`VK_LOADER_DEBUG=all` で自作 Vulkan プローブの
標準エラーを保存する。システム登録は不要。必須エントリポイント不足で
ローダーが拒否する可能性がある。メモリ・形式・画像形式の実測値の転記、
追加 properties、キュー投入時の転送、Win32 surface と実表示の対応を順に補う。
ローダー経由の列挙成功後、無改変 DXVK で `DXVK_LOG_LEVEL=debug` と
`DXVK_LOG_PATH`（保存先ディレクトリ）を指定し、自作 DX11 アプリの
dxgi / d3d11 ログ、使用 SHA、JSON を保存する。仮想 GPU 選択前の失敗と
選択後の不足 5 項目による拒否を区別してから限定フォークと比較する。

## 必須チェックと実行時の変更

要件調査 §2、§3 の共通入口は `src/dxvk/dxvk_device_info.cpp` の
`getFeatureList()` と `checkDeviceCompatibility()`。固定版で下表の語を
`git grep -n` し、個別のマクロ、拡張必須リスト、デバイス作成時の有効化、
内部シェーダを含む利用箇所を確認する。下流の具体的な分岐位置は要確認。
実験設定を明示して仮想 ICD を選択した場合だけ必須指定を緩和し、
未対応ビット・拡張を要求しない。通常設定は上流と同じ拒否結果をテストする。

| 不足項目（共通入口で検索） | 追跡する語・場所 | 変更案と確認 |
|---|---|---|
| geometryShader | src/d3d11/d3d11_device.cpp の CreateGeometryShader / CreateGeometryShaderWithStreamOutput | GS と SO 付き作成はエラーとシェーダ識別子を返す・記録する。GS 必須なら設定で該当効果を切るか GS 不使用タイトルへ変更。compute 変換は保留。 |
| shaderCullDistance | SV_CullDistance、CullDistance、DXBC 変換 | 使用シェーダは SPIR-V 生成前に拒否。shaderClipDistance は維持し、両方の入力例で区別を確認。 |
| robustBufferAccess2 | robustBufferAccess、Robustness2、バッファ load/store | core robustBufferAccess を維持。境界を跨ぐ読み書きは明示的な範囲チェックでゼロ読み・書き捨てを補い、隣接領域の番兵と照合。保証できない経路は拒否。 |
| nullDescriptor | VK_NULL_HANDLE、VkWriteDescriptorSet、未バインド処理 | 下記の代替を実装。未設定→設定→解除の各時点で値を検証。 |
| VK_EXT_depth_clip_enable | depthClipEnable、VkPipelineRasterizationDepthClipStateCreateInfoEXT、depthClampEnable | 拡張構造体を外し、clip 有効時は clamp 無効、clip 無効時は core depthClamp を試す。近遠面を跨ぐ画像を比較。depth_clip_control は代替にならない。 |

EXT_robustness2 自体は存在する。transform feedback は任意。
depthClipEnable は欠落拡張と一緒に扱う。申告上の FL11_0 は実験目標であり、
GS 等を欠くため完全互換を保証しない。src/d3d11/d3d11_features.cpp の
レベル判定と実際の作成成功範囲を別々に記録する。

### nullDescriptor の代替

デバイスごとにゼロ初期化した読み取り用バッファ、次元・形式・サンプル数に
合う画像ビューと有効なサンプラを用意する。解除時も有効な descriptor を書く。
UAV は共有ゼロ領域に書かせず、専用の捨て先とバインド状態マスクを使う。
未設定時はシェーダで読みをゼロにし、書き込みと atomic の副作用を抑える。
サイズ照会や範囲外アクセスも検査し、対応できない形式は失敗させる。
全参照フェンス完了まで保持し、再バインド後や別スロットへの値の漏れを試験する。

## 順序と中止条件

1. Phase 3 の実 GPU パイプライン成功とベンチ実測を先行する。同期律速で
   30 fps を大幅に下回り改善見込みがなければ対象縮小。
2. ICD 列挙、キュー、メモリの map/flush/invalidate とフェンス後の読み戻しを
   自作 Vulkan プローブで検証。Win32 surface と仮想 swapchain の acquire、
   Mac 表示、present 完了の対応を決める。整合性が取れなければ DXVK 接続を保留。
3. 無改変版の拒否ログを保存し、限定版でデバイス作成と上記の個別テストを通す。
   虚偽申告が必要、未設定リソースの値漏れ、破損、GPU ハングが残る場合は中止。
   起動要件が障壁なら 1.10.3 で要件を再評価する。
4. 自作 DX11 三角形→テクスチャ→軽量なオフラインタイトルの順で画像と
   遅延を比較。必須 GS や深度差異で成立しないタイトルは除外する。

## DXVK 3.2.1 の取得と自作アプリでの比較手順

比較基準は **v3.2.1** に固定する。[公式リリース](https://github.com/doitsujin/dxvk/releases/tag/v3.2.1)
の Assets からビルド済みアーカイブを取得し、展開した x64 の
`d3d11.dll` と `dxgi.dll` を対で使う。ソースから調査・ビルドする場合は
別の作業ディレクトリで次を実行し、コミットと依存物の版を記録する。

```sh
git clone --branch v3.2.1 --recurse-submodules https://github.com/doitsujin/dxvk.git dxvk-3.2.1
git -C dxvk-3.2.1 rev-parse HEAD
git -C dxvk-3.2.1 submodule status --recursive
git -C dxvk-3.2.1 show HEAD:RELEASE
```

[固定版の README](https://github.com/doitsujin/dxvk/blob/v3.2.1/README.md)
に従い、上流の LICENSE、著作権表示、依存物のライセンスを保持する。
フォーク配布時には変更を明記し、無改変版の成果物と分ける。

### ICD の一括ビルド

リポジトリ直下で 64 ビット Python 3.9 以降を使う。Windows は x64 Native
Tools 環境の cl.exe（C11 対応）、MinGW-w64 の x86_64-w64-mingw32-gcc、
gcc の順で PATH を検索する。Linux と macOS は cc、clang、gcc の順。
必要に応じて python を python3 に読み替える。

```sh
python tools/build_icd.py --dry-run
python tools/build_icd.py
```

1 行目はコマンド表示のみ。2 行目は `build-icd/` に共有ライブラリ
（Windows は .dll、Linux は .so、macOS は .dylib）を作り、
`tools/icd_manifest.py` で絶対パス入りの `m2rg_icd.json` を生成し、
`tests/test_icd_stub.py` で同じライブラリを直接検査する。
`--out-dir DIR` で出力先を変更できる。移動後は再生成する。
プローブ成功で確認できるのは直接 ABI のみ。Windows と macOS は未検証。

### Windows x64 での比較（ビルド・実行未検証）

cmd.exe で `call dx11_test\build.bat` を実行し、まず
`dx11_test\triangle.exe` 単体で三角形を確認する。次に上記 DLL 2 個を
exe の隣に置き、通常の Vulkan ドライバーで試す。最後に
`VK_DRIVER_FILES` と `VK_ICD_FILENAMES` の両方に
`%CD%\build-icd\m2rg_icd.json` を設定し、
現行スタブでの初期化失敗を記録する。ログの分離と復元手順は
[自作 DX11 テスト](../dx11_test/README.md) を参照。

## Linux クロスビルド手段の確保と実績（2026-12-19、レーンB）

Windows 実機にコンパイラが無いため、こちら側 Linux で sudo・システム変更なしに
ツールチェーンを確保し、フォーク DLL のクロスビルドを試みた。再現は
`python3 tools/build_dxvk_fork.py`（`--dry-run` で手順表示のみ確認済み）。
ツールは git 外の `~/workspace/tools/`、ソース・ビルド・成果物は gitignore 対象の
`dxvk-fork/`（`.gitignore` に追加済み）に置く。

| 入力 | 公式取得元 | 固定版 | sha256 |
|---|---|---|---|
| llvm-mingw (ucrt, ubuntu-22.04, x86_64) | github.com/mstorsjo/llvm-mingw releases | 20261215 | `7f4e94c4c3a22644d55d161c15c3c0cb4aae2373a83af87e460bb8c0af7058be` |
| glslangValidator | github.com/KhronosGroup/glslang releases | 16.7.0 linux-x86_64-release | `d0b5b4e5c49555481787cbe609dc1852e5b3c2c077d2ff2c1c1286f2d8697b9c` |
| Meson / Ninja | PyPI（venv `~/workspace/tools/dxvk-build-venv`） | meson 1.12.1 / ninja 1.13.2 | venv 内 pip 管理 |
| DXVK ソース | github.com/doitsujin/dxvk.git | tag v3.2.1 = `83247ae03db742faee609d31619a86dcdbfe0a3e`、RELEASE `3.2.1` | git SHA で固定 |

- llvm-mingw 同梱の `x86_64-w64-mingw32-clang`（clang 23.1.8）・`widl`・`windres`
  を Meson クロスファイル `dxvk-fork/cross-llvm-mingw64.txt` で指定する。
  glslang 展開時の tar 所有者警告は `--no-same-owner` で回避（スクリプト反映済み）。
- submodule（実測）: include/native/directx `9df86f2`、include/spirv `04f10f6`、
  include/vulkan `6802bb4` (v1.4.363)、subprojects/dxbc-spirv `2ecf5bc`
  （spirv_headers `c8ad050`）、subprojects/libdisplay-info `e318319`。
- zlib LICENSE はソース・成果物（`dxvk-fork/artifacts/LICENSE`）双方に保持。
  成果物は改変版（緩和パッチ適用済み）であり、無改変公式 DLL（`dxvk/`）と混ぜない。
- ビルド構成: `--buildtype release -Denable_dxgi=true -Denable_d3d11=true
  -Denable_d3d10=false -Denable_d3d9=false -Denable_d3d8=false`（x64 のみ）。
- ビルド結果（2026-12-19 実測、約8分・265ターゲット、警告のみで成功）:
  `dxvk-fork/artifacts/d3d11.dll` 8,286,208 bytes、PE32+ x86-64 (machine 0x8664)、
  sha256 `782ea7ef2cffaa0e3bf2ff62208dbfa514bdb1afd1dc737cea2ccb788c8985df`、
  export に D3D11CreateDevice / D3D11CreateDeviceAndSwapChain 等を確認。
  `dxvk-fork/artifacts/dxgi.dll` 5,632,000 bytes、PE32+ x86-64、
  sha256 `64c80f6a54264139288bec783f3de5e031232e11459db7e7ed5e10a2da493328`、
  export に CreateDXGIFactory / CreateDXGIFactory1 / CreateDXGIFactory2 等を確認。
  import は KERNEL32/USER32/GDI32/ADVAPI32/SETUPAPI と ucrt
  （api-ms-win-crt-*、Windows 10 以降はシステム同梱）および相互の dxgi.dll のみで、
  追加ランタイム同梱は不要な見込み（実機ロードは未検証）。
  公式無改変版（d3d11.dll 7,671,808 / dxgi.dll 5,640,192 bytes）と同規模。

## 初期化到達の実機手順（Windows、未検証）

前提: 自作 `dx11_test\triangle.exe`（x64）単体で標準 D3D11 表示確認済みであること。
システム DLL（System32 等）の置換・アンチチート対象プロセスでの使用は禁止。
DLL は exe の隣に置く方式のみ。専用の非管理者 cmd.exe で実施し、終了後は
その cmd を閉じて環境変数を破棄する。Mac 側サーバーを先に起動しておく
（M2RG_MAC_HOST は Mac の LAN IP、ポート既定 47610）。

### A. 無改変 DXVK で拒否ログを取る（対照）

```bat
rem リポジトリ直下。公式無改変 DLL (dxvk\) を exe の隣へ
copy /Y dxvk\d3d11.dll dx11_test\
copy /Y dxvk\dxgi.dll  dx11_test\
set "VK_DRIVER_FILES=%CD%\build-icd\m2rg_icd.json"
set "VK_ICD_FILENAMES=%CD%\build-icd\m2rg_icd.json"
set "VK_LOADER_DEBUG=all"
set "M2RG_MAC_HOST=<MacのLAN IP>"
set "DXVK_LOG_LEVEL=debug"
set "DXVK_LOG_PATH=%CD%\dx11_test\logs-stock"
if not exist "%DXVK_LOG_PATH%" mkdir "%DXVK_LOG_PATH%"
dx11_test\triangle.exe > "%DXVK_LOG_PATH%\app.txt" 2>&1
echo exit=%ERRORLEVEL%
```

期待（未検証）: DXVK ログ（`triangle_d3d11.log` / `triangle_dxgi.log`）に
仮想 GPU（Apple M2 申告）が列挙された上で、不足 5 項目
（geometryShader / shaderCullDistance / depthClipEnable /
robustBufferAccess2 / nullDescriptor）のいずれかによるデバイス不適合・
初期化失敗が記録される。GPU 選択前に落ちる場合は ICD 列挙側の問題として
切り分ける（VK_LOADER_DEBUG 出力と ICD の HELLO ログを照合）。

### B. フォーク版で比較する

```bat
rem DLL 2 個だけをフォーク版 (dxvk-fork\artifacts\) に差し替え、他は A と同一
copy /Y dxvk-fork\artifacts\d3d11.dll dx11_test\
copy /Y dxvk-fork\artifacts\dxgi.dll  dx11_test\
set "DXVK_LOG_PATH=%CD%\dx11_test\logs-fork"
if not exist "%DXVK_LOG_PATH%" mkdir "%DXVK_LOG_PATH%"
dx11_test\triangle.exe > "%DXVK_LOG_PATH%\app.txt" 2>&1
echo exit=%ERRORLEVEL%
```

判定: A の拒否理由が 5 項目起因で、B でその拒否を越えて
`vkCreateDevice` 以降（スワップチェーン作成・シェーダ作成・描画コマンド記録）
まで進めば初期化到達。現行 ICD は記録・転送が未完成のため、三角形表示までは
期待しない。B で新たに落ちる箇所（nullDescriptor 前提の descriptor 書き込み、
depthClipEnable 構造体、未実装 ICD エントリポイント等）をログの最初の失敗で特定し、
次パッチの対象にする。A/B 両ログ・使用 DLL の sha256・ICD JSON を保存する。

### 後片付け

```bat
del dx11_test\d3d11.dll dx11_test\dxgi.dll
rem 専用 cmd を閉じる（VK_DRIVER_FILES / M2RG_MAC_HOST / DXVK_* を残さない）
```

未検証点: フォーク DLL の Windows 実機ロード、無改変版の実際の拒否文言、
フォーク版がデバイス作成を越えるか、ICD 側の不足エントリポイントで
ローダーが拒否しないか。いずれも実機ログで確定する。

## 初期化到達監査（2026-12-20 レーンC、実機未検証）

現行 ICD（拡張 127 種申告、ENTRY 405 件）との静的照合結果は
[init-reachability-audit.md](init-reachability-audit.md) に集約した。要点:

- DXVK 初期化ゲート（instance/device 拡張、緩和後必須 feature 44 件）は
  静的に通過可能。FL11_0 止まり。
- **P0: DXVK のインライン SPIR-V（stage pNext の VkShaderModuleCreateInfo）を
  ICD が取得しておらず、swapchain blit を含む通常描画の Mac 転送が
  `missing shader copy` で止まる見込み。** 初期化成功と表示成功は別判定。
- 転送失敗が Vulkan 成功として返るため、判定は DXVK ログ＋ICD 転送ログ＋
  Mac 受信の三段階で行う（[log-collection-spec.md](log-collection-spec.md)）。
- DX12 側は `vkGetDeviceImageSparseMemoryRequirements` コア名欠落が
  D3D12CreateDevice の P0 阻害（KHR 版のみ実装）。
