# これだけやればいい（最短手順）

**ワンクリック手順は実機未検証です。** 2026-12-20時点で実機確認済みなのは旧版batの環境変数の受け渡しのみです。ゲームの自動検出、DLLの自動復元、.commandのダブルクリックは未検証です。

0. 両方のPCで同じzipを展開します。フォルダを二重にしないように注意してください。`START-Windows.bat` と `START-Mac.command` が見えるフォルダが正解です。バージョン付きzip名と `VERSION.txt` で新旧を確認します。
1. **Mac** で `START-Mac.command` をダブルクリックします。開かなければ右クリック →「開く」。セキュリティは無効化しません。ターミナルにIPとバージョンが表示され、ブラウザが開くことを確認し、両方とも開いたままにします。
2. **Windows** で `START-Windows.bat` をダブルクリックします。引数は不要です。Assetto Corsaの検出、Macへの接続確認、DLLの配置と復元、ログ収集は自動です。ゲームが見つからないときだけ `AssettoCorsa.exe` をbatにドラッグ＆ドロップします。
3. ランチャーからゲームを開始します。映像はMacのブラウザに出ます。Windows画面は黒いまま、または通常表示の場合があります。MacのブラウザでFrameが増え、ログに `Apple M2 (M2RG stub)` が出るか確認します。
4. ゲームとランチャーを閉じ、batがDLLを自動で戻すまで待ちます。Windowsのデスクトップにある `m2rg-log.txt` 1ファイルだけ共有してください。保存先が変わった場合はbatの最後に表示されます。Mac側は Ctrl+C で停止します。ログは `~/Desktop/m2rg-mac-log.txt` です。
5. うまくいかないときはMacのIPを確認します。`192.168.1.10` と違う場合はWindows側の展開フォルダ直下に `m2rg-host.txt` を作り、IPを1行だけ書いて再実行します。それ以外は下の詳細手順（旧§11/§12）へ進んでください。

通常のSteamプレイやアンチチート対象タイトルでテスト用DLLを残さないでください。復元に失敗した場合はbatの表示に従ってください。

# 以下、詳細・旧手順（参考）

# 実機検証手順書（悠雅用、2026-12-19）

安全原則: セキュリティ設定は変更しない。ドライバは入れない。
実験的なものは入れない。以下は全部「測って共有するだけ」の作業。

## 0. 完了済み（2026-12-19）
- Mac vulkaninfo 取得・判定済み（MoltenVK 1.4.2、不足5項目。
  docs/vulkaninfo-m2-verdict.md）。
- Mac実機GPU三角形 成功: `python3 tools/mac_triangle_vulkan.py
  triangle-mac.png` → non-black pixels=8192、参照値一致
  （docs/mac-triangle-poc.md）。Phase 2 達成。
- [LAN再測](net-bench-20261219.md)でupload 945.0 Mbit/s。通信判定は通過。
  VK_SUBMIT実描画も§10で成功済み。次の実機作業は§10手順3〜4（ICD features確認、DXVK初期化ログ）。Mac側アダプターの不調再発時は§3bで再測する。

## 1. Mac: vulkaninfo 取得（完了済み。再取得時の参考）
1. macOS バージョンを確認（Appleメニュー → このMacについて）。メモする。
2. Vulkan SDK for macOS を公式から入手: https://vulkan.lunarg.com/sdk/home
   （KosmicKrisp 同梱版がある場合はそちら。なければ通常版でよい）
3. ターミナルで:
   ```sh
   vulkaninfo --json > ~/vulkaninfo.json
   vulkaninfo > ~/vulkaninfo.txt
   ```
4. `vulkaninfo.json` を Muse に共有する。
   こちらで tools/vulkaninfo_check.py に通し、DXVK 要求機能との
   突き合わせ結果を返す。
- SDK インストールが重い/嫌な場合は、まず macOS バージョンだけ共有でもよい。

## 2. 通信環境（確認済み 2026-12-19）
- Mac/Windowsとも有線接続あり。USB-C–Ethernetアダプタは無し。
- 既存LAN有線経由を前提とする（新規購入前提にしない）。

## 2b. （旧）USB-C–Ethernet アダプタの有無
- 手持ちにあれば Mac–Windows 直結（GbE）が本線になる。
- なければ既存 LAN（ルーター/ハブ経由）で測る。買う必要はまだない（予算0円）。

## 3. 通信: iperf3 実測（任意、帯域・再送の切り分け）
1. Mac: `brew install iperf3`（Homebrew がなければ後回しでよい）
2. Windows: iperf3 公式バイナリをダウンロードして展開するだけ
   （インストール不要、ドライバ不要）: https://iperf.fr/iperf-download.php
3. Mac 側でサーバ起動: `iperf3 -s`
4. Windows 側で: `iperf3 -c <MacのIPアドレス>` と逆向き `iperf3 -c <MacのIP> -R`
5. 両方向の Mbit/s を共有する。GbE なら 900Mbit/s 前後が正常。
   100Mbit/s 前後ならケーブル/ポート/ネゴシエーションの問題を疑う。
- Windows ファイアウォールの許可ダイアログが出たら iperf3 のみ許可。
  設定を恒常的に緩める必要はない。

## 3b. 通信: 自前ベンチ（実施済み 2026-12-19、再測時の参考）
切断・速度低下・遅延急増の再発時は両端のリンク速度を記録し、以下を再実行する。
Python 3 が両側にあれば動く
（追加インストールなし、標準ライブラリのみ）。
1. Mac 側（受信）: プロジェクト直下で
   `python3 tools/net_bench.py serve`
   Mac の IP は システム設定 → ネットワーク → 有線接続の詳細で確認。
2. Windows 側（送信）: プロジェクト直下で
   `py tools\net_bench.py client <MacのIP>`
3. 出力（RTT p50/p95/p99、upload Mbit/s、triangle frames/s）を共有。
   GbE 正常なら upload は数百 Mbit/s 級のはず。100 Mbit/s 前後で
   頭打ちなら Windows 側 LAN の不審点（リンク速度 100Mbps 疑い）。
- ファイアウォールの許可ダイアログが出たら Python のみ、
  プライベートネットワークだけ許可。終わったら Mac 側は Ctrl+C。
- これは生の回線速度ではなく Python+プロトコル込みの実効値。
  生の上限は iperf3（§3）で別途測れる。

## 4. Windows側で今やらないこと
- ドライバ導入、テスト署名、セキュリティ緩和、ゲームファイル改変は一切なし。
- DXVK DLL の配置もまだしない（仮想ICDができてから）。

## 結果の使い方
- vulkaninfo → 仮想ICDが申告できる機能セット確定、DX11対象ゲームの絞り込み
- iperf3（任意）→ TCP帯域と再送数を自前ベンチの結果と照合する

## 5. Phase 2.5 LAN三角形（達成 2026-12-19）
前提: Mac/Windows両方に最新プロジェクト一式を展開済み。
Macには Homebrew の molten-vk / vulkan-loader / glslang が入っている
（Phase 2 で導入済み）。

1. Mac側（受信・GPU実行）: プロジェクト直下で
   ```sh
   python3 tools/lan_triangle.py serve --renderer vulkan
   ```
   `listening on 0.0.0.0:47610 renderer=vulkan ...` が出たら待ち受け中。
   この画面は開いたままにする。MacのIPは別タブ（Cmd+T）で
   `ipconfig getifaddr en0`（出なければ en1/en2）。
2. Windows側（送信）: コマンドプロンプトでプロジェクト直下へ移動し
   ```bat
   py tools\lan_triangle.py client <MacのIP> --frames 3
   ```
   `frame 1 ack in ... ms` が3行出れば、ackはGPU完了（フェンス待ち）
   後に返っている。
3. Mac側表示を確認: `frame N: wrote lan-triangle.png,
   non-clear pixels=8192` が出て、生成された `lan-triangle.png` が
   赤上・緑左下・青右下の三角形なら成功。
4. 両側の表示をそのまま共有する。エラー時はMac側の最後の
   `[m2rg] ->` 行を含める。終わったらMac側は Ctrl+C。
- うまくいかない場合の切り分け: Macで
  `python3 tools/lan_triangle.py serve --renderer software` に変えて
  同じクライアントを実行。softwareで通ってvulkanで落ちるなら
  GPU実行部、両方落ちるなら通信/プロトコル側。
- ファイアウォールの許可ダイアログが出たら Python のみ、
  プライベートネットワークだけ許可。

### 5b. 永続化後の再実測（実施済み）
最新zipを両方に展開し直し、§5と同じ手順で `--frames 10` 実行。
Mac側に `[m2rg] frame timings ms: setup_cache=..., upload=...,
record=..., submit_fence=..., readback=...` が出る。
判定: 2フレーム目以降 ack 10ms未満なら固定費除去成功。
大きい項目が残ればその内訳を共有。

## 6. 三角形の対策結果とPhase 3修正後の再実行

2026-12-19 実測（Windows→LAN→Mac VulkanRenderer）
- §5bではframe2以降のackが9.51〜10.16ms。vk詳細ログを既定OFFにし、
  on_presentの全画素走査を初回に限定後、frame1 213.82ms、frame2
  10.05ms、frame3〜10 **1.14〜1.26ms**。Mac側計測合計は約0.4ms/frame。
- Phase 3は初回Macの `vkCreateGraphicsPipelines` が `VkResult=-3` で
  失敗したが、手組みSPIR-V修正後の再実行で実機成功（2026-12-19）:
  ack frame1 312.64ms、frame2以降 0.99〜1.61ms、Mac non-clear
  pixels=41936、frame timings定常約0.5ms/frame、frames=10完走。
  下記手順は回帰確認用に残す。

### 再実行手順
最新zipを両方に展開し直す。SPIR-V生成はWindows側、エラー応答はMac側。

1. Mac側: `python3 tools/lan_triangle.py serve --renderer vulkan`
   （開いたまま。IPは別タブで `ipconfig getifaddr en0`）
2. Windows側（コマンドプロンプト、プロジェクト直下）:
   ```bat
   py tools\lan_triangle.py client <MacのIP> --frames 10
   ```
   比較はframe3〜10のackで行う。詳細ログは計測時OFFのまま。
   Mac側は初回のみ non-clear pixels=8192 表示、frame timings は
   毎フレーム表示。vk詳細ログが要る場合は Mac側で
   `M2RG_VK_VERBOSE=1 python3 tools/lan_triangle.py serve`。
3. Phase 3（同じMacサーバのまま、Windows側）:
   ```bat
   py tools\lan_triangle.py client <MacのIP> --frames 10 --phase3
   ```
   市松模様（赤/青）テクスチャ四角形がMVP回転するデモ。
   Mac側 `lan-triangle.png` が回転した市松四角形なら成功
   （PNGは初回フレーム+終了時に保存。回転の最終形は終了後）。
   三角形の古いPNGと区別するため更新時刻も確認し、ack分布と共有。
4. 再び描画に失敗した場合、サーバは接続を維持して `ERROR` を返す。
   CLIは `error: ...` を表示し非ゼロ終了する。Mac側をCtrl+Cで止めて
   次のコマンドで再起動し、手順3を再実行する。
   ```sh
   M2RG_VK_VERBOSE=1 python3 tools/lan_triangle.py serve --renderer vulkan 2>&1 | tee phase3-vk.log
   ```
   Windows側のエラー全文とMac側のログ（MoltenVKの変換診断、
   最後の `[m2rg] ->` と `[m2rg] <-` 行を含む）を共有。
5. 切り分け: vulkanで落ちる場合はMacを `--renderer software` に
   変えて同じ --phase3 を実行。softwareで通ればGPU実行部
   （SPIR-V/テクスチャ/descriptor）、両方落ちれば通信/プロトコル。


## 7. 次の実機確認（bench3d / 表示ウィンドウ等）
Phase 3中核は実証済み。次は以下を順に確認する（手順の詳細は
実装完了後にこの節へ追記する）。
1. bench3d: Mac `serve --renderer vulkan` のまま Windows で
   `py tools\bench3d.py <MacのIP> --frames 60 --cubes 100`
   （ack分布/fps/bytesを共有）。
2. ブラウザ表示（Mac実機成功 2026-12-19: Chromeに三角形Frame 10、回転市松Frame 272/300）。Tkはput()修正後も真っ白だったため見切り、
   --window はローカルHTTP＋canvasが既定になった。Macで
   `python3 tools/lan_triangle.py serve --renderer vulkan --window`
   起動時に `presenter=browser url=http://127.0.0.1:47611/ ...` が必ず出て、
   ブラウザが自動で開く（開かなければそのURLを手で開く）。
   Windowsで `py tools\lan_triangle.py client <MacのIP> --frames 10`
   続けて `--phase3 --frames 300`。ブラウザに三角形→回転市松と
   Frame番号が出れば成功。停止はMac側Ctrl+C（タブを閉じても受信は続く）。
   表示できない場合はMac側の起動ログ（presenter=...行）と
   ブラウザ画面の状態（Waiting for a frameのまま等）を共有する。
   旧Tk表示は --window-tk。
3. 深度（Mac実機成功 2026-12-19: 左青・中心右赤、ack定常1.13〜1.33ms）: Macで
   `python3 tools/lan_triangle.py serve --renderer vulkan --window`
   （ブラウザ表示で目視も可）、Windowsで
   `py tools\lan_triangle.py client <MacのIP> --frames 10 --depth`
   描画順は交互に反転する。成功判定: ブラウザ/PNGが左青・中心と
   右が赤・背景黒で、順序が反転しても絵が変わらないこと。
   Mac側ログの non-clear が 24576px（256x256）なら数値でも成功。
   失敗時（中心が青/順序で絵が変わる/エラー）はMac側ログと
   ブラウザ画面を共有。切り分けは Mac を --renderer software に
   変えて同じ --depth（softwareで正しくvulkanで違うならGPU深度経路）。
4. iperf3生上限（§3、任意）は引き続き未実施。

## 8. 1280×1024（5:4）の実機評価（実機実施 2026-12-19: depth ack定常1.65〜2.24ms、bench3d fps99.84 p50=1.575 p95=2.122。readback削減が次課題）

1. Mac で受信側を起動し、起動バナーの `1280x1024` 表示を必ず確認する。
   256x256 と出たら旧サーバ継続か展開漏れ（2026-12-19に実際に発生:
   non-clear=16304で256相当だった）。Ctrl+Cで止め、zip再展開後に再起動する。
   ```sh
   python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window --out monitor.png
   ```
2. Windows で `py tools\lan_triangle.py client <MacのIP> --frames 10` を実行する。
   Mac の初回ログで `non-clear pixels=163840`、別ターミナルで
   `sips -g pixelWidth -g pixelHeight monitor.png` の幅 1280、高さ 1024 を確認する。
   ブラウザで画像全体が 5:4 のまま収まり、Frame が 10 になることを確認する。
   ブラウザは表示領域に合わせて拡縮する。
3. Windows で `py tools\bench3d.py <MacのIP> --frames 60 --cubes 100` を実行し、
   ack の p50・p95 と fps を記録する。Mac で Ctrl+C 後、同じ起動コマンドから
   `--window` を外して再測定し、表示の有無を併記する。どちらも PNG 保存を含む。
4. 描画に問題があれば `--renderer software` で手順 1～2 を再確認する。
   解像度は受信側で指定する。`--size 256` は従来どおり 256×256 で、
   `--width` と `--height` は指定した軸だけ `--size`（既定 256）に優先する。

## 9. readback削減の再測（Mac側再起動を必ず行うこと）

2026-12-19の再測（fps92.97〜100.82、p50約1.63〜1.66ms）では
readback削減効果を確認できなかった。Mac側サーバが旧コード継続だった
可能性があるため、次回は以下を厳守する。

1. Mac側で旧サーバを Ctrl+C で止める。
2. Mac側で最新zipを再展開する: `cd ~/Downloads && unzip -o m2-remote-gpu.zip && cd m2-remote-gpu`
3. Mac側でサーバを再起動し、バナー `1280x1024` を確認する:
   `python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window`
4. Windows側でも最新zipを再展開してから
   `py tools\bench3d.py 192.168.1.10 --frames 60 --cubes 100` を実行し、
   fps・ack p50/p95を記録する。削減前基準は fps99.84 / p50=1.575。

## 10. VK_SUBMIT実描画＋DXVK初期化到達確認

前提: Mac側・Windows側とも最新zipを再展開すること。Mac側は旧サーバを
Ctrl+Cで止めてから再起動する（§9と同じ。旧コード継続だと
VK_COMMANDSが無く失敗する）。

1. Mac: `cd ~/Downloads && unzip -o m2-remote-gpu.zip && cd m2-remote-gpu`
   → `python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window`
   バナー `1280x1024` を確認し、開いたままにする。
2. Windows: `cd C:\Users\User\Downloads` → `tar -xf m2-remote-gpu.zip`
   → `cd m2-remote-gpu` → `py tools\vk_submit_demo.py 192.168.1.10`
   **成功済み（2026-12-19）**: `Frame 1 presented in 258.18 ms`＋
   Macブラウザ1280x1024にオレンジ三角形（Frame 1）。再測時は同じ判定。
3. 続けてICD経路: Windowsで
   `set M2RG_MAC_HOST=192.168.1.10` →
   `py tests\test_icd_stub.py build-icd\m2rg_icd.dll`
   `HELLO_ACK ... features=0x7f` と `ICD direct probe passed` を確認。
   （プローブはsubmitしない。VK_SUBMIT実機確認はDXVK初期化の次段）
4. DXVK初期化到達（A/B比較）: 詳細手順は §11。DX12（VKD3D）は §12。

## 11. DXVK初期化A/B（stock vs fork）詳細手順

安全原則: システムDLL置換はしない。DLLはテスト用フォルダ内の
exe隣にだけ置く。アンチチート対象のゲームでは行わない。
管理者権限は使わない。終わったらDLLを削除する。

### 11.1 準備（両機械）

1. Mac（ターミナル、zsh）: 旧サーバを Ctrl+C で止め、最新zipを
   再展開して受信サーバを起動し、開いたままにする。
   ```sh
   cd ~/Downloads && unzip -o m2-remote-gpu.zip && cd ~/Downloads/m2-remote-gpu
   python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window
   ```
   成功判定: バナーに `1280x1024`、ブラウザにプレビュー画面。
   MacのIPは実測値 `192.168.1.10` を使う（変わっていたら
   別タブで `ipconfig getifaddr en0` を確認し、以下を読み替える）。
2. Windows（コマンドプロンプト、非管理者）: 最新zipを再展開する。
   ```bat
   cd /d C:\Users\User\Downloads
   tar -xf m2-remote-gpu.zip
   cd C:\Users\User\Downloads\m2-remote-gpu
   dir build-icd dxvk dxvk-fork\artifacts
   ```
   成功判定: `build-icd\m2rg_icd.dll`、`dxvk\d3d11.dll`、
   `dxvk-fork\artifacts\d3d11.dll` が見える。無ければzipが古い。
3. テスト対象を用意する。優先順位:
   (a) 自作DX11テスト `dx11_test`（ビルド済みexeがある場合）、
   (b) 小さいDX11ゲーム/ベンチのフォルダを丸ごと
   `C:\Users\User\Desktop\m2rg-ab-test\` へコピーしたもの。
   元のインストール先にはDLLを置かない。以下、exe名は
   `game.exe` と書くので実物に読み替える。
   ```bat
   mkdir C:\Users\User\Desktop\m2rg-ab-test\logs-stock
   mkdir C:\Users\User\Desktop\m2rg-ab-test\logs-fork
   ```

### 11.2 共通の環境変数（Windows、コマンドプロンプト）

**ランチャー経由タイトル（Assetto Corsa等）の注意（2026-12-20実機）:**
cmdでsetした環境変数は、SteamやランチャーGUIから起動した
プロセスには届かない。Assetto Corsa実機ログでは有効化拡張が
`VK_KHR_win32_surface` のみで `vkCreateInstance` 失敗＝
VK_DRIVER_FILESがacs.exeに届かずQuadro 600側ドライバへ
フォールバックした形だった。ランチャー自体を環境変数付きで
起動すること。専用スクリプトあり（子プロセスへ継承される）:

```bat
C:\Users\User\Downloads\m2-remote-gpu\tools\launch_dxvk_game.bat "D:\SteamLibrary\steamapps\common\assettocorsa\AssettoCorsa.exe"
```

事前にdxvk-forkのd3d11.dll/dxgi.dllをゲームexe隣へコピーし、
Mac受信サーバを起動しておく。判定: ログの
「Enabled instance extensions:」にVK_KHR_surface等が並び、
Mac側に接続が来ればICD経由。win32_surfaceのみなら未到達。

**旧ローダーの罠（2026-12-20実機で確定）:** 実機のVulkan
ローダーは1.3.204で、`VK_DRIVER_FILES` はローダー1.3.207以降
でしか効かず、旧ローダーは黙って無視する。bat初版は
VK_DRIVER_FILESしか設定しておらず、ランチャー経由でも同じ
失敗になった（vk_loader_probe.pyが成功していたのは旧名
`VK_ICD_FILENAMES` も併せて設定していたため）。batは両方
設定＋`VK_LOADER_DEBUG=all` で、ローダーデバッグ出力を
ゲームフォルダの `m2rg_launch.log` に残す。まだ
win32_surfaceのみなら、そのログを共有すること。

A/Bで同じcmdを使い回さず、各回新しいcmdを開いて以下を設定する
（変数の残留でA/B条件が混ざるのを防ぐ）。

```bat
cd /d C:\Users\User\Desktop\m2rg-ab-test
set VK_DRIVER_FILES=C:\Users\User\Downloads\m2-remote-gpu\build-icd\m2rg_icd.json
set VK_ICD_FILENAMES=C:\Users\User\Downloads\m2-remote-gpu\build-icd\m2rg_icd.json
set M2RG_MAC_HOST=192.168.1.10
set VK_LOADER_DEBUG=all
set DXVK_LOG_LEVEL=debug
```

### 11.3 A: stock（無改変DXVK、拒否ログ取得が目的）

```bat
copy /Y C:\Users\User\Downloads\m2-remote-gpu\dxvk\d3d11.dll C:\Users\User\Desktop\m2rg-ab-test\
copy /Y C:\Users\User\Downloads\m2-remote-gpu\dxvk\dxgi.dll C:\Users\User\Desktop\m2rg-ab-test\
set DXVK_LOG_PATH=C:\Users\User\Desktop\m2rg-ab-test\logs-stock
game.exe > logs-stock\stdout.txt 2>&1
echo exit=%ERRORLEVEL%
```

- 期待結果: 不足5項目（geometryShader等）のいずれかでデバイス
  拒否され、ゲームは起動失敗または終了する。これが正常なA結果。
- 判定行の探し方:
  ```bat
  findstr /I /C:"geometryShader" /C:"depth_clip" /C:"error" /C:"warn" logs-stock\*.log
  ```
- Mac側で起きること: HELLO_ACK まで進む場合があるが、フレームは
  来ないのが通常。Mac側ログの最後の行を控える。

### 11.4 B: fork（緩和版DXVK、初期化到達が目的）

新しいcmdを開き、§11.2 を再設定してからDLLだけ差し替える。

```bat
copy /Y C:\Users\User\Downloads\m2-remote-gpu\dxvk-fork\artifacts\d3d11.dll C:\Users\User\Desktop\m2rg-ab-test\
copy /Y C:\Users\User\Downloads\m2-remote-gpu\dxvk-fork\artifacts\dxgi.dll C:\Users\User\Desktop\m2rg-ab-test\
set DXVK_LOG_PATH=C:\Users\User\Desktop\m2rg-ab-test\logs-fork
game.exe > logs-fork\stdout.txt 2>&1
echo exit=%ERRORLEVEL%
```

- 成功判定（初期化到達）: 次のいずれかを確認できること。
  (1) DXVKログにデバイス名 `Apple M2 (M2RG stub)` が出て、
      拒否エラー無しに進む。
  (2) Mac側受信サーバのログに VK_SUBMIT 受信が出る。
  (3) Macブラウザの Frame 番号が増える（描画到達。ここまで
      行けば初期化を超えている）。
- 失敗時も、どこで止まったか（デバイス選択前 / vkCreateDevice /
  スワップチェーン / 初回submit）がログで分かれば成果になる。

### 11.5 ログ共有項目と後片付け

共有してほしいもの:
- `logs-stock\` と `logs-fork\` の中身全部（DXVKログ + stdout.txt）。
- Mac側受信サーバのログ（A実行時とB実行時を分けて）。
- ゲームが画面に何か出したか（真っ黒/エラー窓/何もなし）と
  `exit=` の値。

後片付け（Windows）:
```bat
del C:\Users\User\Desktop\m2rg-ab-test\d3d11.dll
del C:\Users\User\Desktop\m2rg-ab-test\dxgi.dll
```
cmdを閉じる（環境変数は消える）。Mac側は Ctrl+C でサーバ停止。

## 12. DX12初期化テスト（VKD3Dフォーク）詳細手順

前提: `vkd3d-fork\artifacts\` に `d3d12.dll` / `d3d12core.dll` が
あること。無ければこの節は飛ばし、「vkd3d artifacts無し」と
共有する（未ビルドの場合は手順だけ先行整備した状態）。
DXGIはDXVKフォーク版を共用する。安全原則は §11 と同じ
（アンチチート対象不可、システムDLL置換不可、終了後削除）。

### 12.1 準備

1. Mac（ターミナル、zsh）: §11.1 手順1と同じ受信サーバ起動。
   IPは `192.168.1.10`。
2. Windows（コマンドプロンプト、非管理者）:
   ```bat
   cd /d C:\Users\User\Downloads\m2-remote-gpu
   dir vkd3d-fork\artifacts
   mkdir C:\Users\User\Desktop\m2rg-dx12-test\logs-vkd3d
   ```
   成功判定: `d3d12.dll` と `d3d12core.dll` が見える。
3. 小さいDX12ゲーム/ベンチのフォルダを
   `C:\Users\User\Desktop\m2rg-dx12-test\` へコピーする
   （exe名は `game12.exe` と書くので実物に読み替える）。

### 12.2 実行（Windows、コマンドプロンプト）

```bat
cd /d C:\Users\User\Desktop\m2rg-dx12-test
copy /Y C:\Users\User\Downloads\m2-remote-gpu\vkd3d-fork\artifacts\d3d12.dll C:\Users\User\Desktop\m2rg-dx12-test\
copy /Y C:\Users\User\Downloads\m2-remote-gpu\vkd3d-fork\artifacts\d3d12core.dll C:\Users\User\Desktop\m2rg-dx12-test\
copy /Y C:\Users\User\Downloads\m2-remote-gpu\dxvk-fork\artifacts\dxgi.dll C:\Users\User\Desktop\m2rg-dx12-test\
set VK_DRIVER_FILES=C:\Users\User\Downloads\m2-remote-gpu\build-icd\m2rg_icd.json
set VK_ICD_FILENAMES=C:\Users\User\Downloads\m2-remote-gpu\build-icd\m2rg_icd.json
set M2RG_MAC_HOST=192.168.1.10
set VK_LOADER_DEBUG=all
set VKD3D_DEBUG=trace
set VKD3D_CONFIG=nodxr
set DXVK_LOG_LEVEL=debug
set DXVK_LOG_PATH=C:\Users\User\Desktop\m2rg-dx12-test\logs-vkd3d
game12.exe > logs-vkd3d\stdout.txt 2>&1
echo exit=%ERRORLEVEL%
```

- `VKD3D_CONFIG=nodxr` はレイトレーシング経路を最初から外すため。
  初期化到達が目的なので、まず無効化した条件で測る。
- 成功判定（初期化到達）: §11.4 と同じ3段階。
  (1) ログに `Apple M2 (M2RG stub)`、(2) Mac側にVK_SUBMIT受信、
  (3) MacブラウザのFrame増加。DX12は descriptor まわりの要求が
  厳しいため、(1) の手前で止まる可能性が高い。それでも
  「どの必須条件で止まったか」が分かれば再判定材料になる。
- 判定行の探し方:
  ```bat
  findstr /I /C:"descriptor" /C:"error" /C:"warn" /C:"Apple M2" logs-vkd3d\stdout.txt
  ```

### 12.3 ログ共有項目と後片付け

共有してほしいもの:
- `logs-vkd3d\` の中身全部（stdout.txt + DXVKログ）。
- Mac側受信サーバのログ。
- 画面の状態と `exit=` の値。

後片付け（Windows）:
```bat
del C:\Users\User\Desktop\m2rg-dx12-test\d3d12.dll
del C:\Users\User\Desktop\m2rg-dx12-test\d3d12core.dll
del C:\Users\User\Desktop\m2rg-dx12-test\dxgi.dll
```
cmdを閉じる。Mac側は Ctrl+C でサーバ停止。
