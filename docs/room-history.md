# 室内プレビューを実行履歴で選ぶ

Windows Release、RTX 4070 Ti、Vulkan と DXR 1.2、静止画。各バックエンドの旧版を基準にする。元の室内シーンの plastic / roughplastic を varnish に変換し、3840×2160・1 sppを線形2×2平均、1920×1080・4 spp相当。DXR 深度3、Vulkan 間接1段、面光源2標本。両APIの光輸送は同一ではない。Vulkan は既存の [roomtrim](room-trim.md) の影端点近似も引き継ぐ。

## 実行

既存の DXR ビルドで rt_room_dxr と rt_dxr、Vulkan で rt_projected_vk と rt_nri_vk_gbuffer_probe を作る。Python、NumPy、Pillow、単一 NVIDIA GPU と nvidia-smi が必要。out/interiors に変換済みの両室と元 XML を置く。

```
python experiments/renderer-performance/room_history.py bathroom dxr --train
python experiments/renderer-performance/room_history.py kitchen vulkan
python experiments/renderer-performance/room_history.py bathroom dxr --exact
python experiments/renderer-performance/check_room_history.py
python experiments/renderer-performance/room_instructions.py
```

room_history.py 内の選択機能。単独の実行ファイルの既定は変えない。初回は基準、候補、候補、基準の4起動。再利用時は1起動。履歴は out/transport/shutter のローカル JSON。シーン、OBJ・テクスチャのサイズと更新時刻、GPU UUID、ドライバー、実行ファイル、シェーダー、スクリプトをキーにする。同サイズ同時刻で素材を置換した場合は --train で更新する。同一室・APIの並行実行は非対応。

各起動内で先頭2点を除いた常駐時間の中央値を計算。両順序で2%超の短縮、各方式内で2回とも同じ線形HDRハッシュ、線形RGB最大絶対差0.0002以下、RMSE 0.000001以下、表示差1階調以下を要求。--exact はさらに基準とのハッシュ一致を要求する。再利用時にも出力ハッシュを照合し、不一致なら履歴を破棄して基準を再描画する。GPU内の動的分岐やフレームごとの学習は行わない。

## 計測

[4起動のデータ](measurements/room-history.json)。DXR は各32回の dispatch、Vulkan は6フレーム×9バッチ。各方式の2起動の中央値を平均。AS構築・転送・縮小・表示・履歴構築を除く。訓練の子プロセス合計はDXR約9〜11秒、Vulkan約20〜28秒で、単発用途には高価。

|API・部屋|基準 ms|候補 ms|線形RMSE|表示差画素|選択|
|---|---:|---:|---:|---:|---|
|DXR Bathroom|13.541|5.987|3.92e-7|2|候補|
|DXR Kitchen|12.313|5.394|1.56e-7|3|候補|
|Vulkan Bathroom|4.170|4.127|1.47e-4|6|基準|
|Vulkan Kitchen|7.367|6.888|0|0|候補|

Vulkan Bathroom は最大47階調ずれた。Kitchen は別試行で6.858→6.838 msと選択閾値未満。追加の[同一常駐リソース交互測定](measurements/history-paired.json)は21バッチから先頭2組と最後の単独計測を除く18組。6.980→6.787 ms、組別短縮率中央値2.55%、17組で短縮、線形ハッシュ一致。絶対速度の保証はできない。

## 命令とメモリ

DXR は通常の室内Beautyに限定し、標本数・深度と無効な計測・経路制御を定数にした。ホストでも実際の定数を検査。dxc -dumpbin で DXIL は209348→85684 B、静的 alloca は13→0、対象配列の32ビット要素は50→0。ドライバー最終命令や動的アクセス数は未確認。

Vulkan は累積不要の単一光源にも定数化を広げ、8ワークグループ幅の短い行で画素を処理。診断は別起動。room_shutter.native の stats=True、ray_only=True で取得。[汎用 spirv-opt -O](measurements/room-history-stats.json) はKitchenで72→80レジスタになり見送り。[単一フレーム特殊化](measurements/room-profile-stats.json)と[最終候補](measurements/room-strip-stats.json)はBathroom 80、Kitchen 72で基準と同じ。ドライバーの内部表現0件、Local Memory Sizeは約2^36の異常値。SASSも物理スピル削減も未確認。room_instructions.py --sass は別途取得したアドレス付き逆アセンブルの LDL/STL 静的集計用で、配列アクセスとスピルを区別しない。

[サブ研究104・105](https://github.com/lagmajin/rendering-research-sub1/tree/3fdd75b/experiments/rendering)、最適化27・28、証明30・31を確認。小口の計画費と相関のある候補の停止判断が課題。今回の候補は一つで、履歴の再利用時は比較を省き、訓練時は両順序を測る。転送スケジュールや未知費用の上界保証は未移植。CPU版の別試験は[PGOとキャッシュ](cpu-pgo-motion.md)を参照。
