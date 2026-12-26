# Light Mix: 光源別レイヤーとキーフレーム

`rt_light_mix` は光源別の寄与を1回のCPU描画で保持し、`light_mix_compose.py` は描画後の強度・RGB色・キーフレームを線形のまま合成する。通常レンダラーの既定経路とは別プログラム。光源ごとにunit white `(1,1,1)` を使って表面パスを描き、各光源へ到達した寄与（直接照明と経路上の発光ヒット）を分ける。発光材質の元RGBは別に保存するため、元が黒い色成分にも後から値を与えられる。環境光は `environment.pfm`、unlit材質などの残余は `remainder.pfm` に分ける。

DXRも1回の描画で同形式のレイヤーを出力でき、同じ合成ツールを使える。`--light-mix` では出力引数にまだ存在しないディレクトリを渡す。4灯の固定制限はなく、複数面からなる1光源は面ごとにレイヤーを持つ。CPU・DXRとも固定の `photometry` 配光を各レイヤーに反映でき、描画後は光源のRGBと強度を変更できる。配光そのものを変更する場合は再描画が必要。

```powershell
cmake --build build --target rt_dxr
build/rt_dxr.exe scenes/cornell.rt out/my-dxr-light-mix 64 217 6 --light-mix
python tools/light_mix_compose.py out/my-dxr-light-mix out/dxr-original.pfm
```

```powershell
cmake --build build --target rt_light_mix
build/rt_light_mix.exe scenes/cornell.rt out/my-light-mix 64 217 6
python tools/light_mix_compose.py out/my-light-mix out/original.pfm
```

出力ディレクトリは存在しないものを指定する。`manifest.json` は光源primitiveの順序、object名、元の絶対RGB、各 `light_0000.pfm` 等への相対パスを記録する。`beauty.pfm` は元RGBによる合成、`environment.pfm` は元の環境光色を含む寄与、`remainder.pfm` は光源と環境光以外の残余。新しい出力は `rt-light-mix-v2` 形式で、合成ツールは環境光が残余に含まれる旧 `rt-light-mix-v1` も読み込める。出力と入力layerは線形RGB float32 PFMで、各レイヤーは1光源の単位白色に対する応答。元のRGBを掛けてから合成するので、単なる倍率ではなく**発光の絶対RGB**を設定する。1つのobject名を持つ複数primitiveをまとめる場合、次の `objects` を使える。

```json
{
  "objects": {
    "key_light": [12, 8, 5],
    "fill_light": [2, 4, 9]
  },
  "remainder": [1, 1, 1]
}
```

`remainder` は残余に掛けるRGB倍率。v2では `environment` で環境光だけのRGB倍率も指定できる。省略時は従来の設定との互換性のため `remainder` と同じ倍率を使う。v1では環境光が分離されていないため `environment` の指定はエラーになる。`lights` に光源primitive順の全RGB配列を与えることもでき、両方があれば `objects` の指定を優先する。名前のない光源はインデックス配列で設定する。

```json
{"environment": [0.2, 0.3, 0.8], "remainder": [1, 1, 1]}
```

環境光の倍率はキーフレームでも補間できる。環境レイヤーには元の環境光の色が入っているため、元がゼロの色成分を倍率で復元することはできない。環境マップの変更や回転には再描画が必要。

多数の面の一部だけを変更する場合、`light_overrides` にmanifestの0始まりindexを文字列キーとして指定できる。値は絶対RGBで、`lights` と `objects` を適用した後に各面を上書きする。`light_intensity_overrides` は `light_intensity` 配列の個別要素を上書きする倍率で、`object_intensity` やtintとは引き続き掛け合わせる。どちらも省略した面は元の値を使う。indexは `"0"` のような先頭ゼロなしの10進文字列で、範囲外はエラー。キーフレームでも指定でき、各フレームで値を解決してから既存の方法で補間する。

```json
{"objects": {"key_light": [12, 8, 5]}, "light_overrides": {"3": [3, 5, 9]}, "light_intensity_overrides": {"3": 0.5}}
```

`object_tint` は名前ごとのRGB倍率、`light_tint` はprimitive順のRGB倍率を指定する。`light_tint_overrides` には `{"3": [1, 0.7, 0.4]}` のように個別の面だけ指定でき、`light_tint` 配列より優先する。indexは先頭ゼロなしの10進文字列で、指定しない面は配列の値、配列もなければ `[1,1,1]` を使う。既存の発光RGB（または `objects` / `lights` の絶対指定）にそれぞれ成分ごとに掛かり、同名の複数面それぞれの元色を基準に調整する。同じ倍率が正なら各色成分について面同士の比は保たれるが、色成分ごとに異なる倍率を使うと各面の色相は変わる。オブジェクトと個別面の倍率は乗算する。倍率は有限の0以上で、元の成分が0なら倍率だけではその成分を復元できない。新たな色を与えるには絶対RGB指定を使う。

```json
{"object_tint": {"key_light": [1, 0.7, 0.4]}, "light_tint": [[1, 1, 1], [0.5, 1, 1]]}
```

キーフレームでは tint の各成分をそれぞれ線形補間してから、色や強度と掛け合わせる。各キーフレームで省略した tint は単位倍率に戻る。

光源の切り分けには `solo_objects` / `solo_lights` と `mute_objects` / `mute_lights` を使える。objectは名前、lightはmanifestの0始まりのindexの配列で指定する。soloの2配列に指定した光源の和集合だけを残し、muteの2配列を後から除外する。soloの両配列が空なら全光源を対象とする。remainderは影響を受けない。未知の名前や範囲外のindexはエラー。

```json
{"solo_objects": ["key_light"], "solo_lights": [3], "mute_lights": [0]}
```

キーフレームでは各光源の有効度（0または1）を線形補間するため、点灯・消灯は端点間でフェードする。各フレームに指定しないsolo/muteは空配列に戻る。キーフレーム以外は即時に適用される。

色と明るさを別々に操作するには、以下の倍率を追加できる。いずれも省略時は1で、`object_intensity` は同名の全primitiveに掛かる。`light_intensity` はmanifest順に全primitive分を指定する。両方を指定した場合は掛け合わせるため、個々の面の強度比を維持しながら光源全体を調整できる。`exposure_ev` は全光源とremainderに `2^exposure_ev` を掛ける線形画像上の露出で、省略時は0。強度は有限の0以上、露出は有限の-1022〜1023で指定する。結果が有限範囲やfloat32の範囲を超える設定は拒否する。

```json
{
  "objects": {"key_light": [12, 8, 5]},
  "object_intensity": {"key_light": 0.5},
  "light_intensity": [1, 0.25],
  "exposure_ev": 1
}
```

```powershell
python tools/light_mix_compose.py out/my-light-mix out/edited.pfm --config mix.json
```

時間の指定は秒で、キーフレーム間は各RGB成分、各強度倍率、露出EVをそれぞれ線形補間してから掛け合わせ、前後は端点に固定する。そのため色と強度を同時に変える場合、最終的な光のRGBが端点間で線形になるとは限らない。露出をEVで補間すると光量は指数的に変化する。各キーフレームで未指定の光源は元RGB、強度は1、露出は0に戻る。

```json
{
  "keyframes": [
    {"time": 0, "objects": {"key_light": [12, 8, 5]}},
    {"time": 2, "objects": {"key_light": [2, 3, 8]}}
  ]
}
```

```powershell
python tools/light_mix_compose.py out/my-light-mix out/frame --config animation.json --frames 49 --fps 24
```

`out/frame_0000.pfm` から連番を作る。入力や既存出力を上書きしない。レンダリング時の Light/Shadow Linking を使用する場合、その固定された設定の寄与がレイヤーに反映される。リンク、光源位置、カメラ、物体・材質・遮蔽を後から変更するには再描画が必要。

多数の光源レイヤーを合成する場合は `--stream` を付けると、検証後に各レイヤーを1枚ずつ読み込み、全レイヤーを同時に保持しない。連番出力では各フレームごとに再読込するため、メモリと引き換えにディスク読み込みが増える。既定は従来どおり全レイヤーをメモリに保持する。

ストリーミング時は最初に全レイヤーを検証し、各フレームで合成係数のRGBがすべてゼロの光源はファイルの存在を確認した上で再読込を省く。入力ファイルは合成中に変更しないこと。ゼロ係数のフレームでは存在確認のみで、途中変更されたファイルの内容の再検証は行わない。

この実装はRGB、有限の表面パスを対象にし、ボリュームは拒否する。CPUは単一スレッド、光源別レイヤーは面光源primitive単位で、RGB配列が画素数×光源数に比例する。CPUの確保上限は512 MiBと4096面、DXRの出力・readbackなどの作業領域上限は1 GiBで、GPUの要素添字は32ビット。CPU・DXRとも `opacity-map` とリンクを組み合わせられる。DXRのLight Mixはスペクトル、RIS、履歴やモーションなどとの併用を拒否する。光源分離と白色基底は同じ標本集合を色で線形合成するためのRGBモデルであり、スペクトル依存の色変化・蛍光や光源自身のテクスチャを一般には再現しない。モーションブラーや変更後の影・GIを新規計算しない。数値の足し合わせ順とfloat32保存による丸め、元の光源強度での別途レンダリングの乱数ノイズには差があり得る。
