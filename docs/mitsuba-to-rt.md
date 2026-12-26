# Mitsuba 3 XML の読み込み

`tools/mitsuba_to_rt.py` は Mitsuba 3 XML の限定された構文を、CPU と DXR が共通に読む `.rt` シーンへ変換します。Python 標準ライブラリのみを使います。

```powershell
python tools/mitsuba_to_rt.py scene.xml converted/scene.rt
.\build\rt_render.exe converted/scene.rt out/cpu.pfm 32 42 6
.\build\rt_dxr.exe converted/scene.rt out/dxr.pfm 32 42 6 --no-stats
```

入力と出力は別ファイルにします。出力済みの場合は拒否し、意図して置き換える場合に限り `--force` を付けます。OBJ の参照先は XML を基準に解決し、出力先からの相対パスへ変換します。OBJ は別途必要で、パスに空白や `#` を含められません。

対応範囲:

- `perspective` カメラ: `to_world` は単一の `lookat`、画角は `fov` または `focal_length`（例 `50mm`）。どちらも省略した場合はMitsubaの既定値 `50mm` を使います。焦点距離はMitsubaの35mm判対角に基づいて水平画角へ変換します。`fov_axis` は `x`、`y`、`diagonal`、`smaller`、`larger` に対応し、画像縦横比に基づいて `.rt` の水平画角へ変換します。film はサイズと `box` フィルタを明示した `hdrfilm`。サンプラーは `independent` に対応します。
- `sphere`、`rectangle`、`cube`、`obj`。形状変換は `translate`、`scale`、`rotate`、行優先の affine `matrix`。球は一様スケールと直交変換に限ります。立方体は6つの平行四辺形に変換し、特異または左右反転の変換は拒否します。
- 定数値の `diffuse` BSDF、単一の `diffuse` を含む `twosided` BSDF、共有 BSDF の `ref`、面の定数放射 `area` emitter、定数環境光。球の emitter は変換先が未対応です。`twosided` に二つの異なるBSDFを指定する形式は未対応です。
- `path` integrator の `max_depth` と `rr_depth` は整数として検証しますが、出力に引き継がれません。independent sampler の `sample_count` も同様です。サンプル数や最大深度は出力後のレンダラーコマンドで指定します。

対応しない要素・パラメータは黙って捨てずにエラーにします。具体的にはスペクトル、テクスチャ、複雑な BSDF、ボリューム、instancing、変形、カメラ行列、XML include や変数展開には対応していません。実際の画像一致はフィルタやサンプリング、変換先のレンダラーの対応範囲にも依存します。

変換先の diffuse 面は両面で交差・散乱するため、Mitsuba の片面 diffuse を裏側から見る場面は一致しません。またカメラの near/far clip、サンプラーやロシアンルーレットなどの設定・実装も一致させていません。比較時はこれらの差を含む近似として扱ってください。

形式の基準: [Mitsuba 3 の shapes](https://mitsuba.readthedocs.io/en/latest/src/generated/plugins_shapes.html)、[sensors](https://mitsuba.readthedocs.io/en/stable/src/generated/plugins_sensors.html)。

テスト: `python tests/mitsuba_to_rt_cli.py build/rt_render.exe`。DXR 実機では `python tests/mitsuba_to_rt_cli.py build/rt_dxr.exe --dxr`。
