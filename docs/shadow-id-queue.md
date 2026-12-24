# 光源 ID の影レイキュー

[比較ソート](stream-sort.md)の前処理費を避ける案として、影レイ生成時にサンプル済みの光源 ID を記録し、光源ごとの小さな FIFO へ逐次集約する専用 probe を作った。キュー幅は4/8、flush 窓は256/4096/全入力。tail flush と元順 scatter を含め、キー計算やソートはしない。計時外の計測用 hook で取得した ID を各光源の Embree emitter index に対応付ける。標準 renderer の変更はない。

Windows x64、Core i5-13600KF、MSVC Release、AVX2、Embree 4.5、1 thread。既存 7 scene、8 spp、深度6。many_lights は grid light sampling、他は power sampling。scene ごとに seed 601/709/811、各 method 8 回をランダム順に交互計測。元順 Embree width 8 incoherent を比の基準とする。配列確保は時間外、queue に詰める処理、trace、visibility scatter は時間内。全方式の可視性を元順 Embree と照合し不一致0。CPU 版基準とも不一致0。

|場面|元順 width8 ms|最良 ID queue|準備 / trace / scatter / 総 ms|元順 / queue|
|---|---:|---|---:|---:|
|grid|3.923|width8、窓86125|0.773 / 3.914 / 0.155 / 4.968|0.808|
|layers|5.675|width8、窓4096|0.545 / 5.639 / 0.140 / 6.348|0.904|
|Cornell|3.045|width8、窓256|0.652 / 3.049 / 0.165 / 3.863|0.795|
|many_lights|1.772|width8、窓46314|0.327 / 1.803 / 0.070 / 2.195|0.809|
|rough|3.078|width8、窓256|0.488 / 3.041 / 0.119 / 3.702|0.842|
|specular|2.674|width8、窓4096|0.380 / 2.653 / 0.109 / 3.173|0.845|
|triangles|0.248|width8、窓4096|0.078 / 0.245 / 0.019 / 0.345|0.724|

queue の入力 fill は 99.7〜100% で、padding をほぼ避けた。それでも局所的に似た光源方向が交差を速める効果は、逐次 enqueue と scatter の費用を回収しない。今回の全 scene で元順より遅く、既定への採用は見送る。計時は Embree の再生であり、積分器全体の時間ではない。

[集計](measurements/shadow-id-summary.json) と [全試行](measurements/shadow-id-raw.json.gz)。7 scene を再現するには既存 Embree 4.5 SDK と Python/NumPy を用意し、[stream-sort](stream-sort.md) の CMake build に `rt_shadow_id` target を追加して `tools/bench_shadow_id.py` を実行する。
