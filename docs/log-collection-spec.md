# ログ自動収集 仕様（レーンA実装前提、2026-12-20 レーンC）

実機テストのたびに「どのログを・どこから・どう共有するか」で往復しないための仕様。
既存の `tools/START-Windows.bat`（Windows 側 1 ファイル集約 `m2rg-log.txt`）を土台に、
Mac 側・DX12・判定行抽出まで含めた完成形を定義する。**本書は仕様のみ。実装はレーンA。**
実機未検証の項目はその旨明記する。

## 1. 原則

1. **共有物は常に 1 ファイル**（Windows: `m2rg-log.txt`、Mac: `m2rg-mac-log.txt`）。
   悠雅が探して添付するのはこの 1 個だけ。生ログは元の場所に残す（消さない）。
2. **先頭に判定サマリ**。読む側（Muse）が全文を読まなくても
   「どこまで到達したか」が最初の 30 行で分かること。
3. **版の固定**。DLL の sha256・サイズ、ICD JSON、zip の VERSION.txt を必ず含める。
   「古い zip のままだった」事故（2026-12-19 の 1280x1024 未反映、2026-12-20 の
   VK_DRIVER_FILES 罠）をログだけで切り分けられること。
4. **環境変数の実効値**を記録する（設定したつもりと実際に届いた値は別物だった）。
5. 個人情報・認証情報は含めない。LAN IP（192.168.x.x）とユーザー名入りパスは
   既に共有実績のある範囲で可。Steam のログイン情報・トークン類は絶対に集めない。
   ゲームフォルダ内の他ファイル（セーブデータ等）は集めない。
6. サイズ上限: 1 ファイル 2 MB 目安。各生ログは末尾 500 行まで（判定行抽出は全行対象）。
   `VK_LOADER_DEBUG=all` と `VKD3D_DEBUG=trace` は巨大化しやすいので特に末尾切り詰め必須。

## 2. Windows 側（START-Windows.bat 拡張）

現行実装（:84-158 付近）: Desktop またはゲームフォルダへ `m2rg-log.txt`、
VERSION.txt・起動情報・環境変数・各ログ末尾を集約。以下を追加・明文化する。

### 2.1 ヘッダ（判定サマリ、自動生成）

```
==== M2RG LOG SUMMARY ====
date/time, OS build (ver), loader version (vk_loader_probe 結果 or 不明)
game exe, exit code, 実行時間
DLL: d3d11.dll/dxgi.dll/d3d12.dll/d3d12core.dll/m2rg_icd.dll の
     サイズ + sha256（certutil -hashfile SHA256、無ければサイズのみ）
ICD manifest: build-icd\m2rg_icd.json の中身そのまま
env: VK_ICD_FILENAMES / VK_DRIVER_FILES / VK_LOADER_DEBUG /
     M2RG_MAC_HOST / M2RG_MAC_PORT / DXVK_LOG_LEVEL / DXVK_LOG_PATH /
     VKD3D_DEBUG / VKD3D_CONFIG（未設定は "(unset)" と明記）
到達判定（§4 の判定行から自動分類）:
  instance: OK/NG/不明   device: OK/NG/不明   swapchain: OK/NG/不明
  first present: OK/NG/不明   Mac接続(HELLO_ACK): OK/NG/不明
```

### 2.2 本文（この順）

1. VERSION.txt 全文
2. 起動コマンドと stdout/stderr（`m2rg_launch.log`）末尾 500 行
3. DXVK ログ `*_dxgi.log` / `*_d3d11.log`（DXVK_LOG_PATH 配下）末尾 500 行ずつ
4. VKD3D ログ（DX12 時。`VKD3D_DEBUG` 出力先。既定は stderr なので
   起動リダイレクトに含まれることを確認する）
5. ICD stderr（`[m2rg-icd]` 行のみ抽出、最大 200 行）
6. ローダーデバッグ（`VK_LOADER_DEBUG` 出力から `m2rg` / `ICD` / `fail` を含む行のみ抽出）
7. ゲームフォルダに置いた DLL の後片付け結果（削除済み / 要手動削除）

### 2.3 DX12 起動の追加

- 配置 DLL は `d3d12.dll` + `d3d12core.dll`（vkd3d-fork/artifacts）+
  `dxgi.dll`（dxvk-fork/artifacts。VKD3D は dxgi を import する）。
- 環境変数: `VKD3D_DEBUG=trace`（巨大化する場合は `warn` に落とす判断を
  サマリに記録）、`DXVK_LOG_LEVEL=debug` 併用（dxgi 側ログ用）。
- 判定行は §4.2。

## 3. Mac 側（新規: tools 側で実装）

受信サーバ起動時に自動でログファイルへ tee する形が望ましい
（悠雅に別コマンドを打たせない）。仕様:

- 出力先: カレントの `m2rg-mac-log.txt`（起動ごとに追記ではなく上書き、
  前回分は `m2rg-mac-log.prev.txt` へ退避）。
- ヘッダ: 日時、`sw_vers`、python 版、起動コマンドライン全体、
  解像度・renderer 種別、presenter URL、VERSION.txt（あれば）。
- 本文: サーバ標準出力/エラー全行（セッション開始/終了、HELLO_ACK、
  フレームタイミング、degraded 警告、例外）。フレーム毎行は
  「初回 + 60 フレーム毎 + 最終」に間引いて記録し、間引きを明記する。
- 終了時（Ctrl+C / セッション終了）に presenter の `/status` 相当
  （`BrowserPresenter.status()`）を JSON で 1 行追記する:
  state / epoch / frames / present_fps / display_fps / readbacks /
  skipped_readbacks / degraded 件数。これが readback 削減効果の
  実機証拠になる（§5）。
- Vulkan 実測が要る場合のみ `vulkaninfo --summary` 末尾を任意追加
  （既定では集めない。重い・長い）。

## 4. 到達判定行（自動分類の根拠）

### 4.1 DX11 / DXVK

| 段階 | OK の証拠（いずれか） | NG の証拠 |
|---|---|---|
| ICD 到達 | DXVK ログ「Enabled instance extensions:」に `VK_KHR_surface` 等が並ぶ | `VK_KHR_win32_surface` のみ（= Quadro 600 へフォールバック、2026-12-20 実機） |
| instance | `DxvkInstance::createInstance` 失敗行が無い | `Failed to create Vulkan instance` |
| adapter 選択 | ログに `Apple M2 (M2RG stub)` | 実 GPU 名のみ / `No adapters found` |
| device | feature 拒否行が無い | `geometryShader` / `depth_clip` / `robustBufferAccess2` / `nullDescriptor` / `shaderCullDistance` を含む拒否行（stock 版ではこれが正常な A 結果） |
| swapchain/present | `vkCreateSwapchainKHR` 成功相当 + Mac 側フレーム受信 | `Failed to create swapchain` 等 |
| Mac 接続 | ICD ログ `HELLO_ACK` | 接続失敗・タイムアウト行 |

### 4.2 DX12 / VKD3D

| 段階 | OK の証拠 | NG の証拠 |
|---|---|---|
| ICD 到達 | VKD3D ログに `Apple M2 (M2RG stub)` | 実 GPU 名のみ |
| device 作成 | `D3D12CreateDevice` 成功相当（feature level 申告行） | `transformFeedbackQueries` / `single-texel` / `robustBufferAccess2` / `nullDescriptor` の拒否行（無改変版では正常な A 結果） |
| descriptor heap | heap 作成成功行 | sampler 上限・UAB 上限超過行 |
| present | dxgi ログの swapchain 成功 + Mac 側フレーム受信 | swapchain 失敗行 |

判定は「証拠が無い = 不明」とし、OK と誤判定しないこと。

## 5. readback 削減の効果測定（presenter /status と連動）

2026-12-19 実機: 1280x1024 bench3d で fps 約 100、ack p50 約 1.6ms。
readback 削減（60Hz 間引き + 表示なし時スキップ）の効果は未分離。
測定手順（実機、Mac + Windows）:

1. Mac: `serve --renderer vulkan --width 1280 --height 1024 --window`
   （ブラウザ表示あり = readback 60Hz 間引き経路）
2. Windows: `bench3d --frames 600 --cubes 100`（初回生成を薄めるため 600）
3. 記録: bench3d の ack p50/p95・fps、Mac ログ末尾の `/status` JSON
   （readbacks / skipped_readbacks / present_fps / display_fps）
4. 対照: Mac を `--window` なし（headless、中間 readback 完全スキップ）で再測。
   さらに表示ありでも readback_hz を変えた比較が要る場合は
   `make_renderer(readback_hz=...)` の CLI 露出をレーンAで追加する
   （現状 CLI 未露出。0 = 初回/最終のみ、None = 毎フレーム）。
5. 判定: readbacks ≪ executed_frames かつ ack p50 が headless と同水準なら
   削減が効いている。display_fps が 60 近辺で頭打ちなのは仕様
   （present_fps がゲーム側の実レート）。

Linux 側の単体検証: `tests/test_readback.py`（間引き・最終 flush）と
`tests/test_browser_presenter.py`（status の fps 分離・切断・再接続）で担保済み。
実機数値は未検証。

## 6. 実装時の注意（レーンA向け）

- bat は cmd.exe 前提。PowerShell 構文を混ぜない。パスは引用符で囲む。
- ログ収集自体が失敗してもゲーム起動・DLL 後片付けを止めない
  （収集は best-effort、失敗箇所をサマリに 1 行残す）。
- DLL 配置/削除の既存ロールバック（`.m2rg-orig`）は変更しない。
- アンチチート対象・システム DLL 置換は従来通り禁止。収集対象は
  自分が置いた DLL と自分が出したログのみ。
- Mac 側 tee はサーバの ack 経路に同期 I/O を足さない
  （行バッファ + 間引き。フレーム毎 fsync 禁止）。
