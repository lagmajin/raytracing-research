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
