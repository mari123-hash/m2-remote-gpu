# Cyberpunk 2077 動作可否 判定（2026-12-19, Phase 0）

方針: 「さっさと Cyberpunk 動かすとこまでいきたい。無理そうならわりとすぐあきらめる」
（悠雅, 2026-12-19）に基づき、決定的ボトルネックから先に判定する。

## 判定: 現構成では「無理」に近い（条件付きで再判定の余地あり）

Cyberpunk 2077 は DirectX 12 必須（DX11 フォールバックなし）。以下の3点が
それぞれ単独で致命的になり得る。根拠の詳細は各調査文書を参照。

### 1. DX12 経路（VKD3D-Proton → Vulkan → Mac）が機能要件で詰まる見込み
- VKD3D-Proton の硬い必須条件: Vulkan 1.3、descriptor indexing で
  UpdateAfterBind 100万個以上＋ほぼ全機能、`VK_EXT_robustness2`、
  `VK_KHR_push_descriptor` 等 [事実: research-graphics-stack.md §2]。
- Mac 側 MoltenVK は descriptor indexing 拡張自体は持つが、上限が
  100万に届くか未検証で、Metal argument buffer の制約から届かない
  可能性が高い [推測・要実測]。transform feedback / mesh shader /
  mutable descriptor / descriptor buffer / Vulkan RT は無い [事実]。
- Khronos は MoltenVK を deprecated とし Apple Silicon では
  KosmicKrisp（Mesa系）を推奨 [事実]。KosmicKrisp が上記上限を
  満たすかは未検証で、**ここが唯一の再判定ポイント**。
  Mac 実機で `vulkaninfo` を取るだけで白黒つく（下記手順）。
- 申告を盛って descriptor を自前エミュレーションする道は原理上あるが、
  それは「Vulkan シリアライズ」ではなく descriptor モデルの再実装で、
  個人研究の工数を大きく超える。

### 2. 通信: USB 直結は制約下で不成立、GbE では映像返送が不可能
- apple-ncm の Windows ドライバは Win11 専用＋テスト署名の実験的
  カーネルドライバで、Win10 非対応・セキュリティ緩和必須。
  本プロジェクトの制約（Win10 / セキュリティ無効化しない /
  実験的ドライバを入れない）に同時抵触 [事実: research-transport.md]。
- 現実解は GbE/LAN の IP 通信のみ（実効上限 約940Mbit/s）。
  1280×1024 RGBA 無圧縮 60fps 返送は約2.5Gbit/s で不可能。
  → 表示は Mac 側、または圧縮映像返送が必須。コマンド転送自体は
  旧作級なら数十〜数百Mbit/s に収まる見込みだが、DX12 AAA の
  動的バッファ更新・テクスチャストリーミング・同期往復
  （フェンス/読み戻し）まで含めると GbE は厳しい [推定]。

### 3. ホスト CPU/RAM 自体が Cyberpunk 2077 の最低要件未満
- Xeon E3-1225 v2（Ivy Bridge 世代 4C/4T）＋ DDR3 6GB は、
  GPU を完璧に M2 へ逃がせても、ゲーム本体の CPU 処理・物理・
  ストリーミングで最低要件を下回る。GPU 問題以前にホストが律速。
- M2 GPU 自体も Cyberpunk 2077 に対しては最低設定・低解像度で
  ようやく、という級であり、リモーティングのオーバーヘッドを
  上乗せする余裕は小さい [推定]。

## 結論と推奨
- **Cyberpunk 2077 を最終目標に据えた開発は、現構成・制約下では
  早期にあきらめるのが妥当。** 上記1〜3のうち1つでも解消しない限り
  成立しない。
- ただし以下は成立見込みが残る:
  - Vulkan ネイティブ / 自作ベンチの三角形〜3D（見込み: 高）
  - DX9（Garry's Mod 等）/ DX11（Assetto Corsa 等）を DXVK 経由で
    対象を絞って（見込み: 中。transform feedback 必須条件の緩和
    フォーク or KosmicKrisp 検証が前提）
- 再判定の最安テスト（Mac 実機、30分級）:
  1. macOS バージョン確認（KosmicKrisp は macOS 26+ 前提とされる）
  2. Vulkan SDK / KosmicKrisp・MoltenVK を入れ `vulkaninfo` で
     maxUpdateAfterBindDescriptors 等の上限、transform feedback、
     geometry shader、push constant 上限を実測
  3. 上限が VKD3D 必須条件を満たせば DX12 経路を再判定。
     満たさなければ Cyberpunk は正式に目標から外す。

## 未検証
- KosmicKrisp の詳細機能・上限（実機 vulkaninfo 待ち）
- Windows 側 GbE 実効速度（iperf3 実測待ち）
- Mac 側 USB-C–Ethernet アダプタの手持ち有無
