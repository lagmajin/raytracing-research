# Classroom の材質と開口の比較

[前回の環境と入力](classroom-detail.md)で Windows、RTX 4070 Ti、Vulkan Release、1920×1080、64 spp、4バウンス、Standard、CUDA OIDN 2.5.1。Blender 4.3 Cycles 64 spp との表示 RGB RMSE（0–255）。[実測列](measurements/classroom-cycles.json)の常駐 batch 2–4 の中央値。初回構築、転送、保存、フィルタは描画時間に含めない。別計測した CUDA フィルタは末尾3回の中央値。

|条件|描画 ms|CUDA ms|全景|机|右窓|
|---|---:|---:|---:|---:|---:|
|旧 .nodes を同じバイナリで再生|1175.06|13.98|31.555|27.110|53.307|
|材質のみ|1292.89|14.59|31.635|26.367|53.368|
|材質と開口|1288.70|14.29|27.487|26.398|25.301|

左上原点で机 [60,1040)×[670,980)、窓 [1560,1920)×[0,640)。同じ視点での比較で、机には床も含む。材質単独は全景で微悪化。開口の有無による数 ms の差はばらつきの範囲。試作時に右窓のカメラ可視性を残した場合の窓 RMSE は約54で、改善は主に直接見える背景の扱いによる。壁、扉、天井、木の色と反射に差が残る。既定は変更しない。

```
python experiments/renderer-performance/check_blender_surface.py
python experiments/renderer-performance/blender_geometry.py main.blend scene.rt --cycles-room --cycles-nodes --openings
python experiments/renderer-performance/classroom_vk.py scene.rt scene.png --standard --gpu-nodes --frames 64 --bounces 4 --resolve cuda
```

材質のみは --openings を外す。旧形式は変換時に --cycles-nodes を --gpu-nodes に変更。出力名は分ける。

- [Cycles noise](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/kernel/svm/noise.h) と [hash](https://github.com/blender/blender/blob/v4.3.0/intern/cycles/util/hash.h) を参照した3次元スカラー fBM と勾配。ワールド座標を使用し、歪み、全次元、任意グラフ、ビット一致は未対応。
- 連結 ColorRamp は Blender 側で256点に合成し GPU で補間。段差は丸まる。粗さ画像は128²の輝度を UV 補間し、金属の GGX 幅はマップ時に下限0.015。異方性は投影軸と回転を使い、旧木材と金属には推定値を使用。評価のみ異方性で抽選は等方のまま。
- Classroom の2枚の YZ 開口から環境光を許可し、右窓を拡散方向の最大18%に混合して MIS の PDF に反映。カメラ非表示の発光面は直接の背景を黒 RGB とし間接光を保持。透明フィルムの合成や汎用的な窓追跡とは異なる。追加の板ガラスは使用していない。
- rendering-research-sub1 は記録済み a264c746 のまま。Issue 22 の残余網復元は材質比較への適用を保留。
