# DXR CLAS 常駐描画と実測選定

Windows、RTX 4070 Ti、621.47、Agility Preview 722 Release。前回の[シーン条件](dxr-combo.md)と同じ 2 spp、seed 42、深度4。Kitchen は静止 1920×1080。dynamic と tiled は 512² で 128² 個の球の半数を 1/256 平行移動した状態と元の状態で交互に描く。tiled は壁に6048面を追加。

```
cmake --build out/build722 --config Release --target rt_dxr_agility
python experiments/renderer-performance/dxr_mixed.py 1 --combo
python experiments/renderer-performance/dxr_resident.py
python experiments/renderer-performance/dxr_resident.py --replay
```

- 実行ファイルの `--clas-frames N` は 2〜32、通常の統計付きインライン描画に限定。初回描画・読み戻し後、AS、PSO、出力を保持して N 回を一括投入。毎回同じ seed を使い最終画像だけを追加転送。動的時は通常 TLAS を同じ領域に再構築するか、PTLAS をその場で更新。各時刻は GPU timestamp。resident_ms はカウンタ初期化とバリア込み、clas_update_ms は更新区間。gpu_dispatch_ms は初回のみ。
- Python 側は3場面のオフライン選定。16回の先頭2回を除き、各回の更新＋描画の中央値を比較。基準から3%超短縮、P95悪化10%以内、DXGI ローカル観測最大値の増加5 MiB以内、通常 CLAS 単発との線形 RGB 差ゼロを要求。上位2候補まで順序を逆転した2対でも同条件を要求する。選択後に改めて描画。replay はローカルの方式名から再実行し画質不一致時は通常版へ戻す。機器・ドライバ・シーンを変えたら参照と選定をやり直す。既定動作は変更しない。
- base は通常 CLAS、pos は三角形頂点直接取得、args は GPU 引数生成、move は CLAS 移設、tr は PTLAS 区画移動。各候補は別プロセス。計測内でのみ常駐し、起動・初回構築・最終コピーと選定自体は中央値に含めない。構築列は初回 GPU AS 時間。P95 は14個の記述統計に限る。中間画像の画質や実時間の表示性能は未検証。

[各試行の時系列とプロセス秒数](measurements/dxr-resident.json)

|場面|段階|方式|中央値 ms|P95 ms|構築 ms|MiB|変化画素|
|---|---|---|---:|---:|---:|---:|---:|
|dynamic|pilot|base|1.3778|1.8161|0.384|90.086|0|
|dynamic|pilot|pos|1.3143|1.7515|0.413|90.086|0|
|dynamic|pilot|args|1.4403|1.6686|0.414|90.090|0|
|dynamic|pilot|move|1.4372|1.7748|0.417|90.098|0|
|dynamic|pilot|args-move|1.4966|1.7516|0.434|90.102|0|
|dynamic|pilot|move-pos|1.3128|1.6838|0.430|90.098|0|
|dynamic|pilot|args-move-pos|1.4316|1.6708|0.429|90.102|0|
|dynamic|pilot|tr|1.3665|1.6941|0.574|156.336|0|
|dynamic|pilot|tr-pos|1.3128|1.6737|0.599|156.336|0|
|dynamic|pilot|tr-args-pos|1.3112|1.7153|0.557|156.340|0|
|dynamic|pilot|tr-move-pos|1.3087|1.7759|0.541|156.348|0|
|dynamic|check1|move-pos|1.3148|1.7354|0.414|90.098|0|
|dynamic|check1|base|1.4899|1.7063|0.599|90.086|0|
|dynamic|check2|base|1.3788|1.8870|0.392|90.086|0|
|dynamic|check2|move-pos|1.3691|1.6666|0.415|90.098|0|
|dynamic|check1|pos|1.3164|1.7254|0.395|90.086|0|
|dynamic|check1|base|1.5002|1.7359|0.412|90.086|0|
|dynamic|check2|base|1.3798|1.7390|0.404|90.086|0|
|dynamic|check2|pos|1.3696|1.7858|0.414|90.086|0|
|dynamic|selected|base|1.3773|1.7545|0.412|90.086|0|
|dynamic|replay|base|1.4950|1.7397|0.420|90.086|0|
|tiled|pilot|base|1.5222|1.7557|0.488|90.688|0|
|tiled|pilot|pos|1.3317|1.7883|0.496|90.688|0|
|tiled|pilot|args|1.4008|1.8284|0.496|90.699|0|
|tiled|pilot|move|1.3993|1.9037|0.490|91.258|0|
|tiled|pilot|args-move|1.4607|1.8340|0.499|91.270|0|
|tiled|pilot|move-pos|1.3824|1.7869|0.489|91.258|0|
|tiled|pilot|args-move-pos|1.4433|1.7098|0.512|91.270|0|
|tiled|pilot|tr|1.3803|2.0194|0.706|156.938|0|
|tiled|pilot|tr-pos|1.3220|1.6340|0.657|156.938|0|
|tiled|pilot|tr-args-pos|1.3210|1.7793|0.680|156.949|0|
|tiled|pilot|tr-move-pos|1.3235|1.6164|0.657|157.508|0|
|tiled|check1|pos|1.4280|1.6742|0.489|90.688|0|
|tiled|check1|base|1.5109|1.8095|0.489|90.688|0|
|tiled|check2|base|1.3983|1.8355|0.499|90.688|0|
|tiled|check2|pos|1.3312|1.7976|0.519|90.688|0|
|tiled|selected|pos|1.3875|1.7983|0.728|90.688|0|
|tiled|replay|pos|1.4479|1.7095|0.725|90.688|0|
|kitchen|pilot|base|17.1899|18.4507|22.046|658.504|0|
|kitchen|pilot|pos|18.3245|19.1528|24.487|658.504|0|
|kitchen|pilot|args|16.6999|19.0045|19.021|661.129|0|
|kitchen|pilot|move|17.2329|17.9538|21.472|798.066|0|
|kitchen|pilot|args-move|16.6789|17.6268|19.382|800.691|0|
|kitchen|pilot|move-pos|17.3471|18.0830|18.745|798.066|0|
|kitchen|pilot|args-move-pos|17.0742|18.2512|17.981|800.691|0|
|kitchen|check1|base|17.0824|18.2267|17.559|658.504|0|
|kitchen|selected|base|17.3860|18.1052|21.036|658.504|0|
|kitchen|replay|base|17.1822|18.2770|19.034|658.504|0|

## 判断

- tiled の pos は独立2対で約5.5%と4.8%短縮し採用。dynamic は再試験で3%を割り、Kitchen も通常版を維持した。Kitchen の args-move は約3%弱の改善と引き換えに約142 MiB増える。単発の差を恒常的な性能差とは見なさない。
- tiled で pos に tr を追加した時の使用量を追加測定。2/8/16/32回一括で 96.56/122.44/156.94/225.94 MiB。通常 TLAS はすべて90.69 MiB。最終 PFM は全て一致。明示スクラッチを再利用しても一括回数とともに約4.31 MiB/回増加。内部割当の帰属や解放後の挙動は未特定。連続時の自動採用を見送った。
- sub1 の先頭は 340dba61。MG-CG の研究は今回の処理に適用していない。

[後続検証と修正。PTLASのメモリ増加と三角形専用カーネル](dxr-scratch.md)
