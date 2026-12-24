# RTX 3060 の静的 no-stats shader

DXR shader に opt-in の `--static-no-stats` を追加した。
`--no-stats --static-no-stats` を同時に指定すると、DXIL 生成時に統計収集と
wave 集約の分岐を取り除く。通常の `--no-stats` は実行時フラグで分岐を止める。
統計を有効にしたままの指定や、wave stats、特殊化、媒体、履歴、raygen、
formula、probe、複数レーンなどとの組み合わせは拒否する。
標準フラグの transport と shadow sampling は維持する。

Windows x64、RTX 3060 12 GiB、NVIDIA 610.88、DXR 1.1 inline、
DXC 1.8.2505.32、cs_6_5/O3。初期比較は Cornell と36灯の128²、32 spp、
深度6、カメラ層化、seed 1543/1741/1931/2129/2333、各15回。
動的/静的のシーン中央値は Cornell 2.616/2.532 ms、36灯 1.632/1.554 ms。
seed ごとのペア比中央値は GPU 0.964/0.953、提出壁0.961/0.954。
全画像は全モードで byte 一致。
動的・静的 no-stats の shader は
73,032 B / 71,632 B。
ここでは no-stats で counter 値を比較できないため、意味の確認は画像、
同じ transport フラグ、静的版の DXIL サイズで行った。
独立確認は 256² と512²、Cornell と36灯は6 seed、specularは6 seed、常駐15回。
dispatch / wall 比は各 seed 内の常駐 trial 対比を計算し、その seed 間中央値。時間欄は seed の中央値をさらにまとめた値。

|場面|辺長|動的 GPU ms|静的 GPU ms|GPU 比|提出壁比|
|---|---:|---:|---:|---:|---:|
|cornell|256|6.878|6.606|0.9614|0.9695|
|cornell|512|27.001|25.941|0.9636|0.9562|
|many_lights|256|4.741|4.431|0.9372|0.9370|
|many_lights|512|19.565|18.136|0.9643|0.9568|
|specular|256|8.056|6.941|0.9529|0.9535|
|specular|512|29.002|27.631|0.9571|0.9566|

追加36条件でも画像は byte 一致。静的版の GPU dispatch は動的 no-stats より
約3.6〜6.3%短い範囲だった。常駐測定の差で、プロセス全体では PSO 作成や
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
