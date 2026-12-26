# カメラのターンテーブル連番

`tools/turntable.py` は `.rt` シーンを複製し、カメラ位置だけを注視点と `up` 軸の周りに回しながらレンダラーを各フレームで起動します。元シーンは書き換えません。

```powershell
python tools/turntable.py scenes/cornell.rt --exe build/rt_render.exe --out-dir out/cornell-turntable --frames 36 --spp 16 --seed 1000 --depth 6
```

既定の角度は 0〜360 度、開始角を含みます。フレーム角は `start + sweep * i / frames`（`i` は 0 始まり）なので、360 度周回でも終端を重複して出しません。`--sweep-deg` は `-360` から `360` の非ゼロ値を指定できます。注視点、up、画角、距離、シーン中の `focus` と `aperture` は保ちます。seed はフレームごとに 1 ずつ増やします。

出力は `frame_0000.pfm` と `frame_0000.camera.json` の組です。JSON は角度、カメラ位置と向き、画角、spp、seed、depth を記録します。各一時 `.rt` は入力シーンと同じディレクトリに作るため、`obj` などの相対パスは元シーンと同じ基準で解決されます。一時ファイルは処理後に削除されます。既存の連番出力ファイルがある場合は誤上書きを避けて停止するので、別の `--out-dir` を使ってください。

`--exe` には `rt_render` または `rt_dxr` を指定できます。レンダラーはシェルを介さず直接起動します。
