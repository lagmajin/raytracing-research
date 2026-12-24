# RTX 3060 の静的 no-stats shader

DXR shader に opt-in の `--static-no-stats` を追加した。
`--no-stats --static-no-stats` を同時に指定すると、DXIL 生成時に統計収集と
wave 集約の分岐を取り除く。通常の `--no-stats` は実行時フラグで分岐を止める。
統計を有効にしたままの指定や、wave stats、特殊化、媒体、履歴、raygen、
formula、probe、複数レーンなどとの組み合わせは拒否する。
標準フラグの transport と shadow sampling は維持する。

Windows x64、RTX 3060 12 GiB、NVIDIA 610.88、DXR 1.1 inline、
DXC 1.8.2505.32、cs_6_5/O3。Cornell と36灯、64/256/512²、32 spp、深度6、カメラ層化。初期比較は各シーン3 seed、常駐7回。
後続の独立追試は Cornell、36灯、specular を128²で5 seed、常駐15回。
動的/静的のシーン中央値は Cornell 2.619/2.523 ms、36灯 1.644/1.560 ms、
specular 2.769/2.692 ms。ペア比中央値は GPU 0.964/0.949/0.971、
提出壁0.966/0.974/0.970。画像は全モードで byte 一致。
動的・静的 no-stats の shader は
73,032 B / 71,632 B。
ここでは no-stats で counter 値を比較できないため、意味の確認は画像、
同じ transport フラグ、静的版の DXIL サイズで行った。
独立確認は 256² と512²、Cornell と36灯は6 seed、specularは6 seed、常駐15回。
比は条件内で各 seed の GPU 時間中央値を取り、その比の中央値。

|場面|辺長|動的 GPU ms|静的 GPU ms|GPU 比|提出壁比|
|---|---:|---:|---:|---:|---:|
|cornell|256|6.878|6.606|0.9619|0.9639|
|cornell|512|27.001|25.941|0.9668|0.9581|
|many_lights|256|4.741|4.431|0.9348|0.9305|
|many_lights|512|19.565|18.136|0.9315|0.9393|
|specular|256|8.056|6.941|0.8635|0.8945|
|specular|512|29.002|27.631|0.9584|0.9605|

追加36条件でも画像は byte 一致。静的版の GPU dispatch は動的 no-stats より
約3.2〜6.5%短い範囲だった。常駐測定の差で、プロセス全体では PSO 作成や
シーン構築の揺れが大きい。初回 shader の PSO 作成時間は、コンパイル後の
driver cache とパイプライン状態に影響される。初回を含む process wall は
スクリプトの JSON に記録したが、ここから汎用的な起動時間短縮を主張しない。
他の GPU、driver、compiler での確認が必要。既定にはせず opt-in とした。

## 再現

Release の DXR ビルド後に実行する。固定 DXC と RTX 3060 の構築は
[DXR 検証手順](dxr-3060.md)にある。

~~~powershell
./.venv/Scripts/python.exe tools/bench_dxr_static_stats_3060.py
./.venv/Scripts/python.exe tools/bench_dxr_static_stats_3060.py --out out/dxr3060-static-stats-confirm --scenes cornell many_lights specular --sizes 256 512 --seeds 503 607 701 809 907 1009 --repeats 15
~~~

[初回測定](measurements/dxr3060-static-stats.json)と
[確認測定](measurements/dxr3060-static-stats-confirm.json)に全時間と画像差を記録した。
