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
