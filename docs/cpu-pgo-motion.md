# CPU 描画の PGO と移動物体キャッシュ

Windows、i7-13700KF、MSVC 19.52.37035、Release。二つの独立した試験。GPU時間への換算はしない。

## PGO

新しいビルドディレクトリで rt_render のみをビルド。x64 Native Tools 環境で pgort140.dll が必要。プロファイル取得中にソースやツールセットを変えない。別試行は新しいディレクトリで始める。

```powershell
foreach ($mode in 'ltcg','train','use') {
  cmake -S . -B build-pgo -DRT_ENABLE_DXR=OFF "-DRT_CPU_PGO=$mode"
  if ($LASTEXITCODE) { throw 'configure' }
  cmake --build build-pgo --config Release --target rt_render
  if ($LASTEXITCODE) { throw 'build' }
  if ($mode -eq 'train') {
    foreach ($scene in 'bathroom','kitchen') {
      build-pgo/Release/rt_render.exe "out/interiors/$scene/small.rt" "build-pgo/$scene.pfm" 2 149 4 --sah --avx2 --compact8 --near-auto --workers 8 --tile 16
      if ($LASTEXITCODE) { throw 'train' }
    }
  } else { Copy-Item build-pgo/Release/rt_render.exe "build-pgo/$mode.exe" }
}
python tools/bench_cpu_pgo.py build-pgo/ltcg.exe build-pgo/use.exe out/interiors/bathroom/small.rt out/interiors/kitchen/small.rt --output build-pgo/result.json
```

[実測](measurements/cpu-pgo.json)。移動物体変更前の同一ソースで全体最適化のみと PGO 追加を比較。8849関数中8848関数がプロファイル利用。320×180、4 spp、seed 367、4段、8ワーカー。ABBA順で各起動のウォームアップ後3回、各方式6回の常駐描画中央値。構築と書出しを除く。PFM は全比較でバイト一致。

|シーン|LTCG ms|PGO ms|短縮|
|---|---:|---:|---:|
|Bathroom|160.597|155.667|3.1%|
|Kitchen|120.606|114.505|5.1%|

初回は Bathroom 140.12→127.33、Kitchen 141.19→148.29 ms。Kitchen は別ビルドと一部重複したので両方を再走した。ばらつきと訓練シーン依存性があり、既定は off。解像度拡大、未学習シーン、GPUホストコードは未検証。

## サブ研究の適用

[参照版](https://github.com/lagmajin/rendering-research-sub1/tree/ef25ffd/experiments/rendering)。固定カメラ、固定シード、光源固定、平行移動を覆う固定 BVH が前提。

|研究|判断|
|---|---|
|設計85〜91、再計算92〜96|保留。静的な一回の描画に再利用する残余網や世代別チェックポイントはない|
|97〜100、最適化24|保留。今回の固定標本は各変更フレームで参照されるので保持期間の予測や差分木を入れない|
|101、102|部分採用。生きた混合画素のみを保持し、満杯なら保存せず追跡。ページ予測や競合比の証明は移植していない|
|103、最適化25・26、証明27〜29|保留。CPUワーカー終了後に参照するため転送便や非同期解放待ちがない。GPU移植時には読取り完了と一時枠が必要|

[測定値](measurements/motion-bounded.json)。PGOなし。上記 small.rt の最初の OBJ 相当の範囲を動かした。編集ファイルは hold、0 N .04 0 0、0 N -.02 0 0 の3行。N は Bathroom 116538、Kitchen 456。各モードで次のコマンドを使う。

```
rt_render small.rt prefix 4 367 4 --camera-strata --workers 8 --tile 16 --single8 --interval8 --cache-camera-frame --motion edits.txt bounded
```

samples と bounded でそれぞれ3枚一致。記録容量は Bathroom 1,038,712→405,112 B、Kitchen 986,152→352,552 B。アロケータ管理費やBVHを除く。移動後の一次レイは各835、117本で両方式同数。各1試行で時間の優位は判断しない。記録枠は画素数の1/16切上げ、固定値の追加領域は1枠あたり最大 spp−1 色。枠に入らないと全標本を再計算する。並列時の登録順で再計算量が変わり得る。tests/motion_cli.py で枠あふれと全再追跡の一致も確認した。
