# 画素内の対偶法と影レイ省略

computational-finance-cg の反対称変数を画素内の位置だけに適用した。CPU の --antithetic-camera は交互に (u,v) と (1−u,1−v) を使う。奇数 spp の最後は通常抽選。乱数は開区間の等間隔の中点なので鏡映で分布が保たれる。後続の散乱は通常の乱数列を進める。各寄与の分散 V、共分散 C ならペア平均の分散は (V+C)/2。正の相関で悪化するため既定は無効。[反例と検証](https://github.com/lagmajin/computational-finance-cg/pull/2)。

64²、32 spp、深度 8、seed 42–50。CPU 描画時間中央値と、独立な Mitsuba 3 参照 2 枚（各 4096 spp）への差の積から求めた平均 MSE。影の閾値は 0.5。

|方式|Cornell ms|MSE|霧 ms|MSE|
|---|---:|---:|---:|---:|
|通常|244.37|0.010910|346.71|0.025885|
|影のみ|218.03|0.012362|281.57|0.026305|
|対偶のみ|278.66|0.002949|362.68|0.025369|
|併用|212.99|0.004393|282.05|0.025866|

Cornell では対偶のみが最小誤差。併用で影レイは平均 384053 本から 70264 本に減るが誤差が増す。霧では影のみと併用の差が小さい。固定 spp の比較で同一画質の高速化や GPU 効果は未検証。

[生データ](measurements/camera-pair.json)。[参照生成](direct-budget.md)後に次を実行する。

~~~powershell
.\.venv\Scripts\python.exe tools/benchmark_shadow_roulette.py --pair-camera --taus 0.5 --spp 32 --repeats 9 --reference-dir out/direct_budget_refs --report out/camera-pair.json
~~~
