# DX11 三角形の動作確認

Windows x64 用の自作テスト。**この環境ではコンパイル・実行とも未検証**。
埋め込み HLSL を D3DCompile でコンパイルし、SV_VertexID から三頂点を作る。
機能レベル 11_0 を要求する。システム DLL は置換禁止。アンチチート対象の
ゲームやプロセスには使用しない。以下は専用の非管理者 cmd.exe で実施する。

## 1. Windows 標準の D3D11 で確認

Windows SDK と MSVC を入れた x64 Native Tools コマンドプロンプト、
または WRL ヘッダー（wrl/client.h）を含む MinGW-w64 x64 の g++ を
PATH に入れた環境を使う。両方あれば cl.exe を優先する。
リポジトリ直下から、ローカルに DXVK DLL がない状態で実行する。

```bat
call dx11_test\build.bat
dx11_test\triangle.exe
```

成功時は暗い背景に赤・緑・青の三角形が出る。閉じるボタンで終了する。
ビルドが失敗したら古い exe を実行せず、コンパイラと SDK の設定を確認する。

## 2. DXVK と通常の Vulkan ドライバーで比較

[公式 DXVK v3.2.1](https://github.com/doitsujin/dxvk/releases/tag/v3.2.1)
の配布アーカイブを展開し、同じ x64 フォルダーから `d3d11.dll` と
`dxgi.dll` を `dx11_test\triangle.exe` の隣にコピーする。ライセンスを保持する。
Vulkan ローダーと対応ドライバーが必要。リポジトリ直下から実行する。

```bat
set "VK_DRIVER_FILES="
set "DXVK_LOG_LEVEL=debug"
set "DXVK_LOG_PATH=%CD%\dx11_test\logs-native"
if not exist "%DXVK_LOG_PATH%" mkdir "%DXVK_LOG_PATH%"
dx11_test\triangle.exe > "%DXVK_LOG_PATH%\app.txt" 2>&1
```

DXVK のログでバージョンと使用 GPU を確認する。ログがなければ
DLL の配置・ビット数とログ先の書き込み権限を確認する。

## 3. 仮想 ICD の初期化ログを取る

64 ビット Python と C コンパイラを用意する。プローブ成功後に次へ進む。

```bat
python tools\build_icd.py
set "VK_DRIVER_FILES=%CD%\build-icd\m2rg_icd.json"
set "VK_ICD_FILENAMES=%CD%\build-icd\m2rg_icd.json"
set "VK_LOADER_DEBUG=all"
set "DXVK_LOG_PATH=%CD%\dx11_test\logs-icd"
if not exist "%DXVK_LOG_PATH%" mkdir "%DXVK_LOG_PATH%"
dx11_test\triangle.exe > "%DXVK_LOG_PATH%\app.txt" 2>&1
```

現行スタブは Win32 surface、描画、present が未実装なので、初期化失敗を想定する。
app.txt の HRESULT とローダー出力、DXVK のログを保存し、選択された JSON・
DLL と最初の失敗箇所を確認する。三角形が表示された場合も実 GPU が選ばれて
いないか確認する。終了後は専用 cmd を閉じ、追加した DLL 2 個を exe の隣から
退避すれば標準 D3D11 の確認に戻れる。
