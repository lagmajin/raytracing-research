# DXR 影交差の stage ablation

RTX 3060 上で、動的 no-stats、静的 no-stats、影交差をコンパイル時に除いた ablation を比較した。影交差なし shader は各 surface direct-light sample を遮蔽チェックなしに可視として加算し、BVH traversal を行わない。これは意図的に biased な stage ablation で、出力画像は**画質・MSE比較に使わない**。記録した ablation image delta は変化量の確認だけを目的とする。

## 条件と結果

Windows x64、RTX 3060 12 GiB、driver 610.88、DXR 1.1 inline、DXC 1.8.2505.32、cs_6_5/O3。Cornell と36灯 many_lights、64² / 256² / 512²、32 spp、深度6、camera strata、seed 317/541/809/1009/1327。各 seed で3 modeを順序交替し、各プロセス内で11回 resident dispatch。全レンダーは `--no-stats`。shadow ablation は追加で `--static-no-stats --ablate-no-shadow-traversal` を指定する。時間表は全 seed・resident repetition のpaired ratios中央値。生JSONには各 dispatch timestamp、提出壁時間、PSO / AS / process時間と画像差を保存。

|scene|size|dynamic no-stats ms|static no-stats ms|shadow ablation ms|static / dynamic|ablation / static|
|---|---:|---:|---:|---:|---:|---:|
|Cornell|64|1.281|1.240|0.905|0.968|0.727|
|Cornell|256|7.088|7.031|5.121|0.962|0.735|
|Cornell|512|26.761|25.854|19.166|0.963|0.744|
|36灯|64|1.264|1.221|0.887|0.967|0.726|
|36灯|256|5.131|4.810|3.287|0.939|0.738|
|36灯|512|19.180|17.859|13.313|0.938|0.726|

static no-stats と dynamic no-stats は全30 seed / resolution組で画素が完全一致。DXIL は dynamic 73,032 B、static 71,632 B、ablation 69,844 B。ablation の静的 no-stats dispatch 比は0.726〜0.744で、現在の shader / GPU では shadow visibility stage と関連する制御を外すとdispatchが約25.6〜27.4%短い。これは純粋な BVH交差命令の単独時間ではなく、分岐、依存関係、shader occupancy変更を含む上限推定。実際に不偏な高速化でこの全量を得られるわけではない。

ablation 画像の static 版からの absolute RGB RMSE中央値は Cornell 0.0570〜0.0579、many_lights 0.0432〜0.0457。これは画質指標ではない。見えない光源の直接寄与を加えるため通常のレンダリング結果ではないことを示す診断値。

## 検証と再現

Release DXR build 成功。静的 ablation option は `--no-stats --static-no-stats` がないと拒否される。benchmark は mode metadata を照合し、dynamic/static の画像完全一致を各 seed で検査する。再現には RTX 3060 用 Release build と固定 DXC を用意し、次を実行する。

```powershell
./.venv/Scripts/python.exe tools/bench_dxr_shadow_stage_ablation.py
```

[全30条件の生データ](measurements/dxr3060-shadow-stage-raw.json)と[集計](measurements/dxr3060-shadow-stage-summary.json)。
