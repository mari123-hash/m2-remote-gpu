# 通信方式調査（M2 Remote GPU）

調査日: 2026-12-19（Web検索・ページ取得のみ、実機未検証）

対象: Windows旧型PC（Win10 / ASRock B75M-DGS / Xeon E3-1225 v2 / DDR3 6GB / Quadro 600 / USB 3.0 Type-A / GbE）でゲーム実行、GPU処理をMacBook Air M2 16GBに担当させる構成。制約: 予算0円、セキュリティ無効化なし、実験的カーネルドライバを実用環境に入れない。

表記: 出典あり / 数値からの算出 / 未検証の見立て / 今回確認できなかった事項。

## 結論（先に）

1. **USB 3.0直結は、現行制約下では成立しない。** MacはUSB接続時にCDC NCMデバイスとして振る舞うが、Apple実装は標準外（interrupt endpoint欠落）でWindows標準ドライバが起動に失敗する。これを直すapple-ncmのWindowsドライバは (a) Windows 11 x64 build 22000+専用でWin10対象外、(b) テスト署名の実験的カーネルドライバで、導入にはテスト署名モード等のセキュリティ緩和が必要。制約2つに同時に抵触する。
2. **Thunderbolt / USB4直結も成立しない。** B75M-DGS側にThunderbolt/USB4ポートがない（前提スペック）。増設カードは予算0円に反し、PCIeスロットもGPUで使用中。
3. **現実解はGbE（有線LAN）経由のIP通信のみ。** ただしMacBook Air M2にはRJ45がないため、直結にはUSB-C–EthernetアダプタがMac側に必要。手持ちがなければ予算0円では「既存LAN（ルーター/スイッチ経由、Mac側はWi-Fi含む）」が唯一の経路になる。アダプタ有無はで、要確認事項。
4. GbE実効は約940 Mbit/s上限。生フレームバッファ転送（1280×1024 RGBA 60fps = 約2.5 Gbit/s）は不可能で、**描画コマンド＋リソース差分を送り、Mac側で描画して（圧縮）映像を戻す、あるいは描画結果を圧縮して戻す**設計が必須。帯域の主戦場は「コマンド圧縮」と「戻り映像圧縮」。
5. トランスポートは、制御・リソース等の信頼性必須チャネルにTCP（TCP_NODELAY）、映像等の遅延優先チャネルに自前UDP（再送なし/限定再送）を分けるのが妥当。QUICは暗号化・輻輳制御のCPUコストと実装複雑度に対し、直結LANでは利点が薄い。

## 1. apple-ncm

出典: https://github.com/leewensong/apple-ncm

### 仕組み

- USB-CでMacとPCを繋ぐと、MacはUSBネットワークアダプタ（CDC NCM）として自身を提示する（ハードウェアID `USB\VID_05AC&PID_1905`）。Mac側はmacOS標準機能で `enN` インターフェースが作られ、追加ドライバ/アプリ不要（検証済み機種・OSの範囲内）。
- ただしAppleのNCM実装は非標準で、標準のCDC NCMが持つ制御インターフェースのinterrupt endpoint（リンク状態通知用）が欠落している。Linuxの `cdc_ncm` もWindows標準の `UsbNcm.sys` も、この欠落を理由にバインド/起動に失敗する（Windowsではデバイスマネージャでエラーになる）。
- apple-ncmはこの回避策: Linux向けはout-of-treeカーネルモジュールパッチ（Appleデバイスではinterrupt endpointチェックを省略しポーリング代替）、Windows向けはMicrosoftのオープンソースNCMドライバをフォークしたホストドライバ `AppleUsbNcm`。
- アドレスは双方リンクローカル `169.254.0.0/16` を自動取得し、ルーター/DHCP不要。

出典: 同リポジトリREADME、作者ブログ https://arewecooked.dev/blog/mac-to-pc-usb-c-networking 、配置ガイド https://github.com/leewensong/apple-ncm/blob/main/docs/DEPLOYMENT.zh-CN.md

### Windows 10対応

- 検証済みはWindows 11 x64 build 26200のみ。INFのマッチ条件自体が「x64 Windows 11 build 22000以上」で、Win10（build 19041–19045）は対象外。安定版Windows 11での互換性マトリクスすら未完了と明記されている。
- したがって本プロジェクトのWin10機では、現行リリースはそのままでは入らない。ソースからWin10向けに再ビルド/INF改変できるかは（ドライバモデル上の可否・要否は未調査）。仮に可能でも下記署名問題が残る。

### ドライバ署名 / セキュリティ

- 配布バイナリはWDKテスト証明書署名の「InternalTest」プロトタイプで、Microsoft生産署名ではない。デフォルトの零售Windowsではロードできず、テスト証明書の信頼＋テスト署名モード（TESTSIGNING）等の隔離テスト環境準備が必要。リリースノートは「主力機でSecure Bootを切ったりTESTSIGNINGを有効化したりするな」と明記。
- ビルドも `-PrototypeWithoutSpectre` でSpectre緩和ライブラリを回避した「配布不可」バイナリ。
- 本プロジェクト制約「セキュリティ無効化なし」「実験的カーネルドライバを実用環境に入れない」に正面から反する。**採用不可**（隔離した別環境での実験なら別だが、Win10非対応の壁も残る）。
- 正規ルートはEV証明書＋Microsoft Hardware Dev Center経由の生産署名（HLK/WHCP等）で、個人・予算0円では現実的でない。参考: https://learn.microsoft.com/windows-hardware/drivers/dashboard/code-signing-reqs

### 実効速度

- USB-C to USB-C（SuperSpeed）: 1 GiBメモリTCPテストで約5.65–5.75 Gbit/s、双方向ping約1 ms、SMB実コピー約200–300 MB/s。
- USB-A to USB-C（作者のケーブル）: 列挙・転送はできたがUSB 2.0 High-Speed（480 Mbit/s）にフォールバックし、SMB約50 MB/s。SuperSpeed対応を明示したA-to-CケーブルでのUSB 3.x検証は未了と明記。
- 本プロジェクトはWindows側がUSB 3.0 Type-Aのため、仮にドライバ問題が解決しても「A-to-CケーブルでSuperSpeedが張れるか」が未検証の関門になる。張れれば理論上限5 Gbit/s級、張れなければ480 Mbit/s級でGbE以下。

### ライセンス

- Windowsドライバ部（同梱DMF含む）: MIT。Linux部: BSD-2-Clause / GPL-2.0 デュアル。出典: https://github.com/leewensong/apple-ncm/blob/main/docs/LICENSES.md
- ライセンス自体は流用に寛容だが、上記の署名・OS対応が障壁。

## 2. LiveRender

出典: https://github.com/llfjfz/LiveRender

### 仕組み

- 「圧縮グラフィックスストリーミングによるクラウドゲーミング」研究システム（華中科技大学、ACM Multimedia 2014論文）。映像を送るのではなく、グラフィックスコマンド列を圧縮して送りクライアント側で描画する系統と位置づけられる（論文タイトル・READMEより。詳細な圧縮方式は、論文本文未取得）。
- 構成: `game_server`（DLL、ゲームプロセス側）、`loader`（ゲームプロセスとネットワーク初期化）、`game_client`（SDL2使用）、`utility`。サーバ側ファイル（`game_server.dll`、`loader.exe`等）をゲームexeと同じフォルダに置いて `loader.exe` を実行し、クライアントからIP指定で接続する。
- 対応API: DirectX SDK 9.0c（Jun 2010）前提、Visual Studio 2010、Windows x86（32bit）向けプリコンパイル。テスト事例はTrine、CastleStorm、Shadowrun Returns、Unity Angry Bots等（いずれもDX9時代のタイトル）。

### 本プロジェクトへの当てはまり

- 「コマンドを送って相手側で描画」は本プロジェクトの方向性（APIリモーティング）と同系統で、設計の参考にはなる。
- しかし実装は2014年・DX9・x86・Windows同士前提で、Mac（Metal）側レンダラは存在しない。DX10/11/12・Vulkan対応もない。そのまま使える部品はほぼなく、参考資料止まり。
- 性能数値（帯域・fps・遅延）はREADMEに記載なし。論文の評価値は未取得。

### ライセンス

- リポジトリルートにLICENSEファイルが確認できない（ルートファイル一覧: Release / game_client / game_server / loader / utility / README.md / cloud_game_final.sln / description_develop.txt）。READMEにもライセンス条項なし。
- ライセンス表示がないコードは原則「全権利留保」で、コピー・改変・再配布の許諾がないと扱うべき。**コード流用は不可、考え方の参考のみ。**

## 3. USB CDC-NCM / ECM / RNDIS と Mac–Windows間USBネットワーク

- CDC NCM（Network Control Model）: USB上でEthernetフレームを運ぶ標準クラス。複数フレームを1転送に集約（aggregation）でき高速向き。Macが提示するのはこれ（ただし前述の非標準実装）。
- CDC ECM（Ethernet Control Model）: より古い単純な方式。1フレーム=1転送が基本で集約なし。Windowsには標準のECMクラスドライバが事実上なく（一般論、公式出典未取得）、Mac側もこの方式でデバイス提示はしないため、本件では無関係。
- RNDIS: Microsoft独自のUSBネットワーク方式。Windowsは標準対応するが、MacはRNDISデバイスとして振る舞わない（提示するのはNCM）。よってRNDIS経由のMac–Windows直結は成立しない。
- Apple純正ドライバ（iTunes / Apple Devices同梱）: iPhoneのUSBテザリング等で使われるApple Mobile Device系ドライバはiOSデバイス向けで、Macの `VID_05AC&PID_1905` にバインドしてネットワーク化するものではない、というのがapple-ncmが存在する理由そのもの（標準ドライバでは動かないため自作した）。iTunes同梱ドライバでMacがネットワーク化できるという情報は今回確認できなかった。
- 結論: ソフトウェアだけでUSB直結を成立させる正規の道は現時点で確認できない。

## 4. USB直結ケーブル方式（host-to-host bridge chip）

- 両端がUSBホスト同士のため、単なるA-to-A / A-to-Cケーブルでは通信できない（電源衝突の危険もあり、apple-ncm配置ガイドも非推奨を明記）。成立させるには、ケーブル内にブリッジLSI（例: Prolific PL25A1/PL27A1系とされる製品群）を内蔵し、両ホストから見てそれぞれUSBデバイスとして振る舞う「リンクケーブル」が必要。
- 問題点:
- 購入が必要で予算0円に反する（手持ちがあれば別。その有無は）。
- 多くの製品は専用ファイル転送ソフト前提の独自プロトコルで、汎用NIC（IP通信）として使えるかは製品依存。macOS用ドライバ/ソフトの有無も製品依存で、今回個別製品の確認はできていない。
- 速度はUSB 2.0世代品が多く、USB 3.0世代品でも実効は製品次第。
- 結論: 予算制約下では候補外。手持ちリンクケーブルがある場合のみ再検討。

## 5. Thunderbolt / USB4

- MacBook Air M2側はThunderbolt/USB4ポートを持つが、Windows側B75M-DGSにはThunderboltもUSB4もない（前提スペック: USB 3.0 Type-AとGbE）。IP over Thunderbolt等の高速直結は物理的に不可能。
- 増設カードは (a) 購入費、(b) PCIeスロット（GPU使用中）、(c) B75世代でのThunderbolt増設の互換性、の三重苦で予算0円では不可。
- 結論: 候補外。USB-Cケーブルで繋いでも、Windows側Type-AではUSB 3.0としてしか張れず、しかも前述のNCMドライバ問題に帰着する。

## 6. GbE直結（および既存LAN経由）の現実

### 前提の確認事項

- MacBook Air M2にRJ45はない。直結にはUSB-C–Ethernetアダプタ（手持ち）が必要。
- アダプタがない場合、経路は既存LAN: Windows有線–ルーター/スイッチ–Mac Wi-Fi、等。Wi-Fi区間が帯域・ジッタの支配要因になる。
- Windows側有線LANの実速度が疑わしいという前提メモがあるため、まずiperf3等での実測が必須（下記は理論値）。

### 帯域

- GbEリンク1 Gbit/s、Ethernet/IP/TCPオーバーヘッドを引いたTCP実効は約940 Mbit/s（約117 MB/s）が上限目安。UDPでも大差なし（約950 Mbit/s級）。
- フレームバッファ生転送との比較:
- 1280×1024 RGBA: 5.24 MB/frame → 60fpsで約2.52 Gbit/s（GbEの約2.7倍、不可）。30fpsでも約1.26 Gbit/sで不可。
- 1920×1080 RGBA: 8.29 MB/frame → 60fpsで約3.98 Gbit/s（不可）。
- 逆にGbE 940 Mbit/sで生転送できるのは1280×1024で約22fps、1920×1080で約14fpsが上限。
- したがって、(a) コマンド＋差分リソースを送ってMacで描画し、表示もMac側で行う（画面はMac、入力をWindowsへ戻す）か、(b) Mac描画結果を映像圧縮（H.264/HEVC等）してWindowsへ戻す、のどちらか（または併用）が必須。圧縮映像なら数十Mbit/s級で収まるのが通例だが、エンコード遅延と画質劣化が代償。
- テクスチャ等の初回アップロードは一括転送で済むが、毎フレームの頂点/定数バッファ更新量が帯域を決める。ゲーム依存で、PoCで実測すべき項目。

### レイテンシ

- 直結ケーブル1本なら伝搬遅延は無視できる。1500バイトフレームの送出時間は1 Gbit/sで12 µs、ジャンボフレーム9000バイトで72 µs。帯域を埋める大きな転送と小さな制御パケットが同居すると、キューイングで制御側が待たされる（バッファブロート）。チャネル分離と優先度設計が重要。
- ping往復は直結で0.2–1 ms級と見込まれる。60fpsのフレーム時間16.7 msに対し、ネットワーク往復自体は小さい。支配的なのは「コマンドを1フレーム分溜めてから送る/描画完了を待つ」同期設計と、映像圧縮を使う場合のエンコード/デコード遅延。
- ジャンボフレーム（MTU 9000）はCPU負荷とオーバーヘッド削減に効くが、Mac側アダプタ・経路機器の対応が前提で、送出時間増とのトレードオフ。直結なら試す価値あり。

### TCP vs UDP / QUIC

- TCP: 信頼性・順序保証が無料で付く。制御、リソース転送、シェーダ等の「欠けたら壊れる」チャネル向き。`TCP_NODELAY` でNagle遅延を切り、大きな書き込みにまとめる。欠点はhead-of-line blocking（1パケット喪失で後続が止まる）が、直結LANでは喪失率が極低く問題になりにくい。
- UDP（自前）: 映像フレームや毎フレーム更新される状態など「古いデータは捨ててよい」チャネル向き。シーケンス番号、断片化、限定再送/前方誤り訂正は自前実装になる。受信バッファとペーシングを誤ると自滅する。
- QUIC: UDP上で多重ストリーム・暗号化・輻輳制御を提供するが、直結LANでは暗号化と輻輳制御のCPUコスト（Xeon E3-1225 v2は古い4コア）が無駄になりやすく、実装/ライブラリ選定も重い。利点（NAT越え、接続マイグレーション、0-RTT）は本件で不要。**第一候補にしない。**
- 推奨構成: TCP 1本（制御＋信頼性チャネル、必要なら複数接続で分離）＋UDP 1本（遅延優先チャネル）。まずTCPのみでPoCし、遅延が問題化したらUDPを足す。

### ゼロコピー

- ネットワーク越しではカーネルバッファへのコピーは避けられない。「ゼロコピー」の現実解はコピー回数の削減: (a) コマンド列を最初から送信バッファ（連続メモリ）に直接シリアライズし、中間コピーを作らない、(b) `sendmsg`/ベクタI/Oでヘッダ＋ペイロードを1回で送る、(c) 大きなリソースは `sendfile` 系やメモリマップ＋直接送信を検討、(d) 受信側は受信バッファをそのままGPUアップロード元に使う（Metal側のバッファ共有可否は別調査）。
- 小さなパケットを大量に送る設計は、コピー以前にシステムコールと割り込みのオーバーヘッドで死ぬ。1フレーム分を1〜数回の大きな送信にまとめることが最優先。NCMのaggregationが速い理由も同じ原理。
- Windows側はWinsockの登録I/O（RIO）等もあるが、PoC段階では通常ソケット＋バッチ送信で十分な見込み。

## 7. 制約下で可能なこと / 不可能なこと

| 方式 | 可否 | 理由 |
|---|---|---|
| USB 3.0直結（apple-ncm） | 不可 | Win10非対応＋テスト署名実験ドライバで制約抵触 |
| USB直結（Apple純正/iTunesドライバ） | 不可（見込み） | MacのNCM提示を扱える純正ドライバが確認できない |
| USBリンクケーブル（ブリッジLSI） | 不可 | 購入が必要。手持ち＋macOS対応品なら再検討 |
| Thunderbolt/USB4直結 | 不可 | Windows側にポートなし、増設は予算外 |
| GbE直結 | 条件付き可 | Mac側USB-C–Ethernetアダプタの手持ちが前提 |
| 既存LAN経由（Mac Wi-Fi含む） | 可 | 予算0円で今すぐ可能。Wi-Fi区間が性能上限 |
| TCP/UDP上の自前プロトコル | 可 | ユーザーモードのみ、カーネルドライバ不要 |

## 8. 未検証・未確認事項

1. Mac側USB-C–Ethernetアダプタ、USBリンクケーブル、SuperSpeed対応A-to-Cケーブルの手持ち有無。
2. Windows側GbEの実効速度・安定性（iperf3実測）、Mac–Windows間のping/ジッタ（直結・LAN経由・Wi-Fi経由の各経路）。
3. apple-ncmをWin10向けに再ビルドできるか（署名問題があるため優先度低）。
4. LiveRender論文の性能評価値と圧縮方式の詳細（参考資料として）。
5. ブリッジLSI製品（PL27A1等）の正確な仕様とmacOS対応状況（予算制約が緩んだ場合のみ）。
6. 対象ゲームの毎フレーム・コマンド/バッファ更新量（帯域設計の前提、PoCで実測）。
7. macOS側で提示されるNCMデバイスの挙動がM2 MacBook Air＋現行macOSでも同じか（apple-ncm検証機種は不明）。

## 出典

- apple-ncm リポジトリ: https://github.com/leewensong/apple-ncm
- apple-ncm 配置・互換性ガイド: https://github.com/leewensong/apple-ncm/blob/main/docs/DEPLOYMENT.zh-CN.md
- apple-ncm ライセンス対応表: https://github.com/leewensong/apple-ncm/blob/main/docs/LICENSES.md
- apple-ncm リリース（テスト署名の制限明記）: https://github.com/leewensong/apple-ncm/releases
- 作者ブログ（欠落endpointの解説）: https://arewecooked.dev/blog/mac-to-pc-usb-c-networking
- LiveRender リポジトリ: https://github.com/llfjfz/LiveRender
- Microsoft ドライバコード署名要件: https://learn.microsoft.com/windows-hardware/drivers/dashboard/code-signing-reqs

※ GbE実効値・フレームバッファ量・送出時間は本文中のであり外部出典ではない。TCP/UDP/QUIC・ゼロコピーの提言は（設計判断）で、実測で裏付けること。
