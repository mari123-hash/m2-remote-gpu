# ICD → Mac TCP 接続と VK_SUBMIT

仮想 Vulkan ICD（`icd/m2rg_icd.c`）は `vkCreateInstance` で Mac 受信サーバへ
TCP 接続し、HELLO / HELLO_ACK で能力を交渉する。VK_COMMANDS（64）が有効なら
`vkQueueSubmit` / `vkQueueSubmit2` で [転送用の記録列](cmdbuf-recording.md) を送る。
旧サーバとの接続ではローカル記録を継続する。`vkDestroyInstance` で SHUTDOWN を送って閉じる。

## 環境変数

| 変数 | 意味 |
|---|---|
| `M2RG_MAC_HOST` | Mac の IPv4 アドレス（例 `192.168.1.10`）。**未設定・空なら一切接続せず、ログも出さない** |
| `M2RG_MAC_PORT` | 任意。既定 `47610`。1〜65535 の十進数のみ |

- ホスト名は未対応（IPv4 ドット表記のみ）。DNS 解決で列挙が止まる
  事故を避けるための意図的な制限で、不正値はログを出して接続しない。
- 接続タイムアウト 2 秒、接続後の HELLO 送受信は全体で 2 秒の
  デッドライン（1 バイトずつ返してくる相手でも伸びない）。Mac が
  居ない／ファイアウォールで落とされる場合でも `vkCreateInstance` が
  最大で約 4 秒遅れるだけ。
- **失敗してもインスタンス生成は成功する**（列挙を壊さない）。
  接続は成功したインスタンス生成ごとに 1 回試みる。複数インスタンスを
  同時に作ると接続も複数張るが、Mac 側は単一セッション前提なので
  2 本目以降は HELLO_ACK が返らずタイムアウトして諦める（これも成功扱い）。

## ログ

結果は 1 行でデバッグ出力する。Windows では `OutputDebugStringA`
（DebugView 等で確認）と、標準エラーが有効な場合（コンソール実行）は
そちらにも書く。Linux/macOS は標準エラー。

成功:

```
[m2rg-icd] HELLO_ACK host=192.168.1.10:47610 version=1 max_payload=1048576 features=0x3f
```

失敗（stage は `env-host` / `env-port` / `env-host-ipv4` / `connect` /
`send-hello` / `recv-ack` / `validate-ack` 等、error は
WSAGetLastError または errno、0 は EOF、-1 は検証・動的ロード失敗）:

```
[m2rg-icd] tcp HELLO failed stage=connect host=192.168.1.10:47610 error=10061; continuing without Mac connection
```

サーバが ERROR フレームを返した場合はその文面（印字可能 ASCII に
サニタイズ、最大 96 文字）も出す。

## ワイヤ形式

`src/m2rg/protocol.py` と同一。18 バイトのビッグエンディアン
プレフィックス（`"M2RG"`、version=1、type、sequence uint64、
payload 長 uint32）＋ プレフィックスと payload に対する CRC32
（zlib 互換）＋ payload。

- HELLO（type=1、sequence=1）: payload は Capabilities 13 バイト
  （version=1、max_payload=1MiB、features=0x7f =
  TRIANGLE|TEXTURE|INDEXED_DRAW|FENCE|TEXTURED_PIPELINE|UNIFORM_BUFFER|VK_COMMANDS）。
- HELLO_ACK（type=2）: sequence 一致、CRC、Capabilities 形式
  （version=1、256<=max_payload<=提示値、TRIANGLE 必須、提示外
  features 無し。`Capabilities.negotiate()` 相当）を検証してから
  接続を保持する。
  payload 上限は 1024 バイトとして扱い、それ以上は検証失敗。
- HELLO 以降、送信フレームごとに sequence を 1 増やす。COMMAND_BATCH（5）は
  `commands.py` のビッグエンディアン形式。BUFFER_UPLOAD（6）は upload ID と
  オフセット（各 u64）を含めて最大 64 KiB、かつ交渉した上限以内。
- VK_SUBMIT（12）は同じ submit 呼び出しの記録を順番に連結する。EndRenderPass
  または EndRendering があれば、同じ sequence の PRESENT（8、u64 フレーム番号）
  または ERROR（10）を待つ。送信は各フレーム、応答はヘッダと本体を合わせて
  それぞれ 2 秒が期限。通信失敗時は接続を閉じてローカル処理を継続する。
  結果は `[m2rg-icd] VK_SUBMIT` で始まる行に出力する。
- SHUTDOWN（9、payload 空）は `vkDestroyInstance` 時に送る。

### submit 時 setup 転送（descriptor / texture / pipeline flags）

VK_SUBMIT 本体の前に、参照リソースを COMMAND_BATCH / BUFFER_UPLOAD /
TEXTURE_UPLOAD（7）で setup 転送する。

- パイプライン: シェーダ＋ `CreateGraphicsPipeline`。flags は作成時に
  導出する（set 0 binding 0 の uniform buffer → UNIFORM_MVP=2、binding 1
  の combined/sampled image → TEXTURED=1、render pass / dynamic
  rendering の depth attachment → DEPTH=4。stride が pos2(+z)(+uv2) を
  運べない場合は該当 flag を落とす）。
- `vkCmdBindDescriptorSets`（graphics、firstSet=0）: set が参照する
  uniform buffer と image を転送し、set 内容が変わっていれば
  `DefineDescriptorSet`（commands.py opcode 22、entry は
  binding/type/element/resource/offset/range/sampler、resource は
  image/buffer ハンドルへ解決済み）を送る。受信側
  `vk_commands.translate` が binding 0 uniform →
  `BindUniformBufferRange`（dynamic offset 加算）、binding 1 sampled →
  `BindTexture` へ変換し、それ以外は skip＋ログ。
- テクスチャ: RGBA8/BGRA8（UNORM/SRGB、base mip・先頭 layer のみ）。
  画素源は直近の `vkCmdCopyBufferToImage`（wire opcode 20、全画面
  1 region のみ追跡）の staging buffer、無ければ image 自身の
  map window、無ければゼロ。未対応 format/shape は setup 失敗として
  ログし、その submit は送らない（セッションは維持）。
- sampler の filter/address は ICD 内に保持するが未転送（受信側は
  nearest/clamp 固定）。push descriptor は未対応。

Linux `.so` → software 受信サーバの通しテスト（テクスチャ三角形の
画素確認、descriptor 更新後の再 define、flags 導出）で検証済み。
Windows 実機＋Mac 実機での descriptor 経由描画は未検証。

## Windows freestanding での動的ロード

クロスビルド DLL（clang + ld.lld、`M2RG_FREESTANDING`）には import
DLL が一切無いため、通常の Winsock リンクはできない。代わりに:

1. PEB（`gs:0x60`）→ `Ldr.InMemoryOrderModuleList` を辿り、
   `kernel32.dll` のベースアドレスを名前で探す。
2. PE エクスポート表を解析して `LoadLibraryA` / `GetProcAddress` /
   `GetEnvironmentVariableA` / `OutputDebugStringA` / `GetStdHandle` /
   `WriteFile` / `GetTickCount64` を解決する。現代の kernel32 は多くの API を
   KernelBase.dll へフォワードしているため、エクスポート RVA が
   エクスポートディレクトリ内を指す（＝フォワーダ文字列）場合は
   `KernelBase.dll` 側の実体を引く。
3. `LoadLibraryA("ws2_32.dll")` して `WSAStartup` / `socket` /
   `connect` / `send` / `recv` / `closesocket` / `setsockopt` /
   `getsockopt` / `ioctlsocket` / `select` / `WSAGetLastError` を
   `GetProcAddress` で解決する。`WSAStartup` はプロセス内 1 回だけ
   行い、`WSACleanup` は呼ばない。

通常ビルド（MSVC / MinGW）では kernel32 の 6 関数は通常の import
（kernel32 は既定リンク集合にある）になり、ws2_32 だけが動的ロード
のままなので、ws2_32 の import ライブラリはどのビルドでも不要。
Linux/macOS は POSIX ソケットで同等動作する（libc のみ）。
freestanding の Linux `.so` はハンドル割当だけ固定プールで、
ソケット/stdio は libc を使う点に注意（完全 import 無しなのは
Windows DLL のみ）。

解決結果は静的キャッシュするがロックは無い。`vkCreateInstance` を
並行に呼ぶと解決を二重に行う可能性がある（同じポインタを書き、
LoadLibrary/WSAStartup の参照カウントが増えるだけで実害は無い
想定だが未検証）。成功フラグは解決完了後にだけ立てる。

## ビルド

Windows x64 DLL のクロスビルド（手順は従来どおり、手順を
`tools/build_icd.py` に明示した）:

```sh
python3 tools/build_icd.py --cross-windows   # build-icd/m2rg_icd.dll + .json
```

DLL はこのマシンでは実行できないためプローブは行わない。通常ビルド
（実機 MSVC/MinGW、Linux、macOS）は従来どおり:

```sh
python3 tools/build_icd.py                   # ビルド+マニフェスト+直接プローブ
```

## 実機手順（Windows → Mac）

1. Mac 側で受信サーバを起動しておく（例:
   `python3 tools/lan_triangle.py serve --renderer vulkan`。
   `listening on 0.0.0.0:47610 ...` が出れば待ち受け中）。
   Mac の IP は `ipconfig getifaddr en0` 等で確認。
2. Windows 側コマンドプロンプトでプロジェクト直下へ移動し、
   環境変数を設定して直接プローブを実行する:

   ```bat
   set M2RG_MAC_HOST=192.168.1.10
   py tests\test_icd_stub.py build-icd\m2rg_icd.dll
   ```

   `ICD direct probe passed` に加えて標準エラーへ
   `[m2rg-icd] HELLO_ACK host=192.168.1.10:47610 ...` が出れば
   ICD→Mac 接続成功。プローブはインスタンスを 1 回作って破棄する
   ので、Mac 側セッションは SHUTDOWN で正常終了する。
3. 接続できない場合は `stage=` と `error=` を見る。`error=10061`
   は接続拒否（Mac 側サーバ未起動／ポート違い）、`error=10060` は
   タイムアウト（IP 違い／ファイアウォール）。環境変数を消せば
   （`set M2RG_MAC_HOST=`）従来どおり無接続で列挙だけ行う。

Vulkan ローダー経由（`VK_DRIVER_FILES`）でも同じく、ローダーが
インスタンスを作る時点で接続を試みる。ログは DebugView でも確認できる。

## 検証状況

- 検証済み（このマシン）: Linux 通常 `.so` と freestanding `.so` で
  直接 ABI プローブ通過。実 `m2rg.server.serve` 相手の HELLO_ACK、
  閉ポート・不正環境変数でもインスタンス生成成功、未設定時に
  無接続・無ログ（`tests/test_icd_tcp.py`）。
- 検証済み: クロスビルド DLL が PE32+ x86-64、export 294 件（ICD拡充後、再クロスビルド済み）
  （`vk_icd*` 含む）、import DLL 無し。
- **実機検証済み（2026-12-19）**: Windows 実機で M2RG_MAC_HOST 設定＋
  Mac 受信サーバ起動状態で直接プローブ実行し、
  `[m2rg-icd] HELLO_ACK host=192.168.1.10:47610 version=1
  max_payload=1048576 features=0x3f` と ICD direct probe passed を確認。
  PEB 経由解決・ws2_32 動的ロード・実機から Mac への HELLO_ACK が通った。
- **未検証**: MSVC/MinGW 通常ビルドのリンク、ローダー経由列挙時の接続。
