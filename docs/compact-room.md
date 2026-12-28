# フルレイ描画の添付画像と空間 MIS の再利用

追試では[同じコマンド内での交互測定](resident-room.md)を行った。

基準は 108e837。Windows Release、静止カメラ。個別の計測値と SHA-256 は [JSON](measurements/compact-room.json) に収録。時間は ms で短縮率が負の場合は悪化。

|方式|部屋|従来|変更後|短縮率|
|---|---|---:|---:|---:|
|CPU|Bathroom|5137.992|5061.447|1.49%|
|CPU|Kitchen|6747.697|6640.622|1.59%|
|Vulkan 4 spp|Bathroom|12.821|7.333|42.80%|
|Vulkan 4 spp|Kitchen|19.318|14.927|22.73%|
|Vulkan 32 spp|Bathroom|258.966|317.538|−22.62%|
|Vulkan 32 spp|Kitchen|343.000|304.689|11.17%|

全条件で変更前後のハッシュが一致。Bathroom 4 spp の従来側は18.39と7.25 ms。最速値では変更後の7.28 msとほぼ同じで、平均の改善を再現性のある高速化とは判断できない。32 spp では悪化もあり、省メモリ目的のオプションに限定する。

## Vulkan

RTX 4070 Ti で同一実行ファイルの通常、--ray-only、--ray-only、通常の順で比較。両方とも --direct-mode full-ray を使う。3840×2160 の線形 RGB を 2×2 平均して 1920×1080 にした。4 spp は深度3、常駐12回の GPU workload を12で割った値。32 spp は深度6、GPU 内で8回累積した合計。初期化、AS 構築、最終読み戻し、CPU 縮小は含まない。wall_s はプロセス単位。2試行ずつなので小差から速度の優劣は確定できない。

ラスタ用画像のデバイスメモリ確保量は 668,467,200 → 1,024 バイト（約637.5 MiB 削減）。画像ごとの Vulkan メモリ要件の合計で、全体のピーク VRAM とは異なる。深度とラスタ用パイプラインを作らず、記述子用に型別の 1×1 画像を残す。画面寸法は出力から取得。履歴、ガイド、画面空間キャッシュ等の併用は拒否。旧 SPIR-V は SpecId 90 の有無で検出する。初回にフルレイ分岐を特殊化すると Kitchen 4 spp でハッシュ不一致。原因未確定のため動的分岐を維持した。比較では縮小前の float32 RGB 全体を照合。

## CPU

i7-13700KF、AVX2、8ワーカー、1920×1080、1 spp、深度4、seed 42、spatial。変更後、前、前、後の各3回を平均。スレッドごとに確保容量だけを使い回し、逆 MIS では直前の頂点が生成した分布のうち実際に当たった光源の確率を参照する。単一光源では選択確率1。乱数消費を維持。重み評価は Bathroom 5,228,483 → 0、Kitchen 23,313,652 → 23,074,440。PFM 全体を照合。Bathroom の変更後は 4369〜5873 ms と変動が大きい。

サブ研究 84〜86 の保持と再計算の議論を参考にした。逐次光路の次の頂点までに消費できるため、一般の証明 DAG 分割は導入していない。光路が混在する Wavefront ではワーカー単位で同じ分布を共有できない。

## 再測定

room_shutter.py の入力と Release ビルド、更新済み roomhq.spv を準備し、リポジトリ直下から実行。CPU の比較用実行ファイルは各版の rt_render を指定する。

```powershell
$script = 'experiments/renderer-performance/compact_room.py'
New-Item -ItemType Directory -Force out/compactroom
python $script cpu --before out/compactroom/before.exe --after out/compactroom/after.exe > out/compactroom/cpu.jsonl
python $script vk > out/compactroom/vk.jsonl
python $script report
```
