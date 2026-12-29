# Issue 129 の CPU 交点属性

`Scene::resolvePathHit` は最終交点だけを解決し、シーンに色・法線テクスチャがない場合はUVを計算しない。通常の完全なHitはUVを公開するため省略しない。透過マスクがあるシーンでは候補時点のUVが必要で、既存実装は完全なHitにフォールバックする。指摘の `primitive` の位置は移動済みで、`primitives[h.primitive]` を参照している。

RTX 4070 Ti搭載機の Intel Core i7-13700KF、Windows、MSVC Release、1 worker、64×64、32 spp、深度6、5 seed。各seedで通常→遅延→遅延→通常の順に実行し、開始前にウォームアップ。画像は各4枚のPFM SHA-256が全て一致。表は各条件10回の render_ms 中央値、比は各seedの各方式2回の平均から求めた比の中央値。初期化や保存は除く。

|シーン|影方式|通常 ms|遅延 ms|遅延/通常|
|---|---|---:|---:|---:|
|Cornell|通常|199.303|187.239|0.926|
|Cornell|eager|212.419|201.039|0.945|
|many_lights|通常|256.448|251.504|0.980|
|many_lights|eager|269.206|261.938|0.976|
|specular|通常|196.153|181.543|0.923|
|specular|eager|203.739|191.315|0.938|

この比較はUV省略に加え候補ヒットの属性解決全体を遅らせる。UVだけの速度差とはいえない。小シーン、単一CPU、少数試行のため既定は変更せず、`--defer-hit` を選択する。画像一致は上記3シーンのみ。テクスチャ、法線マップ、AOVや透過マスクについては既存のテストに加え、別途実画像比較が必要。GPU側の候補は未測定。

`python experiments/renderer-performance/cpu_uv_audit.py out/backlog-release/Release/rt_render.exe > results.json` で再測定できる。元データは [cpu-uv-129.json](measurements/cpu-uv-129.json)。

## Kitchen での材質別UV判定

Kitchen の small.rt は320×180、アルベドマップ指定18件。CPU Release、12 workers、SAH 16 bins、AVX2、8 spp、深度6。101と202の2 seedで方式の順を反転し、各プロセスのウォームアップ1回後に常駐5回。表は10回の中央値（ms）。構築・保存は含まない。比較対象は同じシード・影設定のPFMハッシュとレイ数。

|影|完全なHit|--defer-hit|--material-uv|
|---|---:|---:|---:|
|通常|323.46|330.12|330.26|
|eager|382.42|370.21|350.05|

新しい --material-uv は遅延解決に加えてマップのない材質のUVを省く。全体の色・法線マップ、材質個別の色マップ、布仕上げとディテール指定は計算を維持し、透過マスクは従来の完全な交点判定を使う。完全なHitの resolved_uvs=0 はカウンタの対象外。seed 101 の解決回数は 2,592,058→525,988（79.7%減）。通常影では時間短縮に結びつかず、eagerでも通常影の完全なHitを上回れなかったため実験用に限定。シードと実行順の影響は分離できない。

別系列の通常影・遅延解決でキャッシュを比較した。なし338.95 ms、--cache-faces 330.87 ms、--cache-light-geometry 337.31 ms、両方329.33 ms、両方＋材質別329.24 ms。最後の方式はキャッシュなしに対して seed 101 では322.7→329.3 ms、202では347.6→329.2 ms。順位が逆転し安定した改善とは判断できない。両系列の計22出力は各seed内でPFMハッシュ一致、影設定ごとに一次・バウンス・影・省略のカウンタも一致。

[測定値](measurements/kitchen-uv-129.json) の再現には次のコマンドを使う。キャッシュの系列は末尾に --cache を付ける。

    python experiments/renderer-performance/kitchen_uv.py out/backlog-release/Release/rt_render.exe out/interiors/kitchen/small.rt

## DXR ゼロ寄与の影レイを残す費用

RTX 4070 Ti、621.47、Release。experiments/renderer-performance/kitchen_shadow.py に rt_dxr.exe と Kitchen small.rt（kshadow、320×180、compact mesh）を渡す。他は scenes/名前.rt と一辺のサイズを渡し static-no-stats を使う。32 spp、深度6、統計無効。seed 101/202/303 で OFF→ON→ON→OFF、次は逆順、最後は元の順。各起動の常駐17回（他は31回）から冒頭2回を除外。GPU dispatch のみで AS 構築、初期化、転送を含まない。[生データ](measurements/shadow-129.json)。

各列は起動別中央値の中央値 / 全フレーム P95 (ms)。差は seed 内の起動中央値の平均差を3組で平均、± は自由度2の t による参考95%区間の半幅。負荷の時間相関、クロック・温度は未補正。0.1 ms の差を安定して判別できない。

|条件|既定|eager|ON − OFF|
|---|---:|---:|---:|
|kshadow|10.890 / 13.392|11.629 / 14.151|+0.547 ± 0.273|
|cornell-256|4.990 / 6.208|5.797 / 7.087|+0.902 ± 0.526|
|cornell-512|19.279 / 20.381|21.953 / 23.317|+2.693 ± 0.345|
|many_lights-256|4.507 / 5.618|5.465 / 6.430|+0.903 ± 0.239|
|many_lights-512|16.618 / 17.589|19.452 / 20.902|+2.878 ± 0.892|
|specular-256|5.261 / 6.431|5.765 / 7.025|+0.527 ± 0.315|
|specular-512|20.256 / 21.439|22.213 / 23.722|+2.025 ± 0.147|

全84出力で同一条件・seed 内の PFM SHA256 一致。Kitchen で eager は遅く、既定のゼロ寄与省略を維持。GPU の UV は再利用データ出力や布評価にも使うので一律除去は保留。sub1 の先頭 6f67e24c は立体角の数値安定性で今回の交差列・影レイ切替とは別。未精査の範囲は参照記録を進めていない。
