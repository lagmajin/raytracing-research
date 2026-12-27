# 再開可能な独立バッチ描画

`tools/progressive.py` は同じ `.rt` シーンを独立した seed で CPU または DXR に分割描画します。各完了バッチの PFM と renderer metadata を残し、毎バッチ後に線形 RGB の spp 加重 `preview.pfm` を更新します。

```powershell
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-progress --batches 8 --spp 16 --seed 5100 --depth 6
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-progress --batches 8 --spp 16 --seed 5100 --depth 6 --resume
```

CPU では `--camera-sampler shared-jitter`、`shared-jitter-raster`、`shared-sobol`、`shared-sobol-raster` も選べます。各バッチは1サンプルで、shared-jitter raster版は同じ画素位置の全BVH結果を置き換えます。shared-sobol系ではprogressiveのbatch indexを画面共通2D Sobol系列へ渡し、開始seedをscramble keyにします。

```powershell
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-shared --batches 16 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-jitter-raster
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-shared --batches 16 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-jitter-raster --resume
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-sobol --batches 64 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-sobol-raster
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-sobol --batches 64 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-sobol-raster --resume
```

Shared camera samplers require `--spp 1` in every batch. Batch path seed is `--seed + index`; the manifest requires a contiguous batch prefix with each distinct expected seed. For shared-Sobol modes, the camera sequence index is the zero-based batch index and the scramble key is the starting `--seed`. The first 2^23 indices are supported; each index in this range produces a distinct 2D sample for a fixed key, and extending `--batches` does not alter earlier offsets. The manifest and renderer sidecar store the index and key, and resume verifies both. Sampler name is included in new shared-mode manifests and resume rejects switching between IID, shared-jitter, and either shared-Sobol path. Existing IID manifests keep their prior config shape and remain resumable. These sampler choices are CPU-only. Raster mode may be requested but rejected by the scene preflight (for example, when the camera is inside a sphere); that batch is valid all-BVH output, and resume retains the same raster-requested sampler identity. The sidecar's `cpu_primary_raster_used` field records which path ran.

## Sobol passを一つのrenderer processでまとめる

`--camera-sampler shared-sobol-batch --chunk-size N` はCPU BVH経路で使えます。`--batches`は合計1-spp pass数、`--spp 1`は1 passあたりのsample数を表します。rendererはN個までの連続sequence indexを一度に処理し、sceneとBVHをそのchunk中で一度だけ読み込みます。各passは `seed + global_index` をpath seedにし、同じglobal indexを画面共通Sobol offsetに使うため、既存の独立1-spp実行とサンプル列をそろえます。chunkは平均PFM一枚とrange metadataを保存し、previewへchunkのpass数で加重します。resumeは完了rangeの次から再開し、最後の短いchunkも保持します。chunk sizeはmanifestに入り、変更したresumeは拒否します。

```powershell
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-sobol-batch --batches 64 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-sobol-batch --chunk-size 16
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-sobol-batch --batches 64 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-sobol-batch --chunk-size 16 --resume
```

16passを独立実行する比較では、1 process/chunkのelapsed中央値が64²で839.2 ms、512×384で5555.5 msでした。16pass/chunkでは342.0 ms、4611.7 msとなり、それぞれ59.2%と17.0%短くなりました。renderer内のscene/BVH build合計は16pass分の0.269/0.270 msから0.019/0.018 msへ減りました。rendererのrender interval合計は64²で85.61から85.85 ms、512×384で4289.24から4320.39 msで、elapsed差を描画計算の高速化とはみなしません。

独立1-spp previewに対する最大linear RGB差は16pass/chunkで両解像度とも `5.96e-8`、4pass/chunkでは64²が `4.77e-7`、512×384が `9.54e-7`でした。renderer内部はdoubleでsampleを累積し、chunk平均だけをPFM float32へ書きます。異なるchunk分割では中間PFMの丸め順が異なるためbyte一致を保証せず、通常はこの範囲の小さな差が生じます。peak working setの測定値は64²で6.53/6.52/6.00 MiB、512×384で10.49/10.51/10.49 MiB (chunk 1/4/16)でした。実装はpassごとのfilm配列を保持せず一枚の画素bufferを再利用します。

BVH batch opt-inはraster primaryを使いません。raster候補bufferはcamera offsetに依存するため、複数offsetに同じ候補を使うと誤ったhitを見落とす可能性があります。BVH版の再開、分割chunk、最終端数chunkは `tests/progressive_cli.py` で検証します。再現可能な時間・memory比較は `tools/bench_progressive_sobol_batch.py` と [測定JSON](measurements/progressive-sobol-batch-16.json) にあります。

`--camera-sampler shared-sobol-raster-batch` は raster 候補を使う追加の opt-in です。各passのSobol offsetに合わせて候補を作り、pass終了時に候補を破棄してから次を構築します。これにより候補は全passで再利用されず、カメラ位置ごとの正しい一次hitが使われます。BVH rangeと同じcamera sampleとpath seedを使い、scene/BVHは一度読み込みます。出力は一つの平均PFMで、resume、最終端数chunk、chunk size変更の拒否に対応します。preflightが候補を安全に作れないsceneでは各passともBVHへ戻ります。現在はCPU raster primaryの既存制約に従い、spectral、emission raw、denoise AOV、motion出力はこのrange modeで拒否します。

`scenes/triangles.rt` を64×64と512×384に拡大し、同じseed 5100、depth 4、16 passで独立起動、BVH range、raster rangeを3回測りました。測定はscene/BVH読み込み、候補準備、render、progressive preview更新を含むprocess elapsedです。64×64のmedian elapsedは独立1-spp 1132.6 ms、BVH range 437.5 ms、raster range 383.6 msでした。512×384では2987.2、2010.3、1968.4 msです。rasterとBVHの差はそれぞれ約12.3%と2.1%で、この小さい三角形sceneでは常に優位とは言えません。renderer側のraster setup合計は1.69 msと79.12 msで、elapsed計測にも含まれます。各モードの最大linear RGB差は独立1-spp合成に対して `5.96e-8` 以下でした。

4 passと16 passの追加実行では512×384 raster候補bufferのpeak working setが両方約28.1 MiB、candidate bufferは12 MiB、scratch peakは864 bytesでした。pass数に比例して候補メモリは増えず、各passで破棄・再確保されます。一方、解像度に比例する候補buffer自体のメモリ負担は残ります。4 passの64×64ではBVH rangeが276.1 ms、raster rangeが281.4 msでrasterが約1.9%遅く、512×384ではBVH 800.5 ms、raster 704.7 msでした。これらは単一scene・一台のCPUでの測定であり、一般的な損益境界は示しません。実行条件と計測値は [`16 pass測定`](measurements/progressive-sobol-raster-batch-16.json) と [`4 pass測定`](measurements/progressive-sobol-raster-batch-4.json) を参照してください。

## 画面共通Sobol jitterの比較

`tools/bench_progressive_camera_sequence.py build/rt_render.exe --passes 16 --reference-spp 256 --repeats 2 --seeds 5100 7301 9827 --output docs/measurements/progressive-camera-sequence-16-multikey.json` は、同じbase seedごとにIID、shared jitter、shared Sobolを比較します。すべてのモードは各batchで同じ `seed + index` のpath RNGを使い、カメラ位置だけを変えます。16個の1-spp batchを合成した画像を256-spp IID基準と線形RGBで比較し、full BVHとrasterの出力が同一sampler内で完全一致することも確認します。試験対象は高コントラスト発光輪郭、細三角形、Cornellです。

3つのbase seedすべてでshared SobolのRMSEはshared jitterより低く、seedごとの改善幅も確認できました。RMSEのseed中央値 (16 spp, 256-spp IID基準) は、輪郭でSobol 0.00547 / jitter 0.02362 / IID 0.02289、細三角形で0.00531 / 0.01872 / 0.01659、Cornellで0.05173 / 0.11765 / 0.15750です。各seedのSobol RMSE範囲は輪郭0.00524–0.00658、細三角形0.00450–0.00634、Cornell0.04701–0.05746でした。3ケース×3seedでは悪化例は出ませんでしたが、これは限られたfixtureとsample数での結果です。画面共通jitterを固定すると、時間方向にカメラ位置が変わらず輪郭の被覆誤差が残ります。Sobolはbatch indexごとに2D jitterを変え、この9条件ではその誤差を抑えました。

16レンダー時間合計のseed中央値 (Sobol / jitter) は輪郭2.32 / 2.30 ms、細三角形2.50 / 2.54 ms、Cornell96.75 / 90.88 msでした。測定回数が少なく処理時間の揺れもあるため、速度優位は示せません。Sobolは標本配置のopt-inであり、複数の1-spp batchを平均する用途に限られます。単一sppでsample数は増えず、他のsceneやsppへの一般的な優位は未検証です。

ファイルは `part_0000.pfm` / `part_0000.pfm.json`、`preview.pfm`、`.progressive.json` です。seed は開始値から 1 ずつ増やします。`--resume` では scene 本体と認識済みの相対アセット（OBJ、MaterialX、photometry、各 PFM map）、実行ファイルの SHA-256、spp・seed・depth を照合します。DXR はシーンにより `pathtrace.dxil` または `volume.dxil` を選び、albedo/normal/environment map または有効な OBJ 補間法線があれば `.checker` variant を選択するため、その実際の shader も照合します。progressive は renderer 追加オプションを渡しません。`--no-stats` は `readShader` の variant を変えませんが、`--static-no-stats` は `.nostats` variant に変えるため未対応です。PFM と sidecar の保存済み SHA-256、seed、spp、depth、寸法も確認します（DXR sidecar に幅と高さがない場合は PFM ヘッダーで照合します）。いずれかが違う、欠ける、余分なファイルがある場合は拒否します。出力ディレクトリは新規か空で開始し、既存のユーザーファイルを上書きしません。

再開時は保存済み画像を順に一度だけ float64 accumulator に復元し、以後の各バッチは accumulator に一度加えて preview を直接更新します。加重平均の更新関数は `merge_films.py` と共通で、最終 float32 PFM は同じ順の一括合成と一致します。preview 更新直前にも、出力がmanifestの保存済みハッシュか今回の期待値と一致することを確認し、開始後に差し替わったファイルを上書きしません。更新は同じ出力ディレクトリの一時 PFM を完成させてから置き換えるため、preview がハードリンクでも別名のファイルを変更しません。完成した一時 PFM の置換前、または置換後でmanifestのハッシュ確定前に中断した場合は、検証済み part から期待する PFM ハッシュを再計算し、一致した場合だけ一時ファイルの採用または再開状態の修復を行います。途中までの一時ファイルや、part の描画中断で未記録のファイルが残った場合は拒否します。確認後にその出力ディレクトリを片付けて再実行してください。`--batches` は保存済みバッチ数以上なら増減でき、既存分の seed と設定は変わりません。標準の固定 spp・seed・depth を扱い、前述の camera sampler 以外の追加 renderer オプション、pixel-varying spp、バッチごとの異なる scene や変換は指定できません。sidecar が `variable_spp: true` と記録した結果や、spp・seed・depth が指定と合わない結果は拒否します。独立性は seed を分けることで意図しますが、共有履歴や外部状態を持つ renderer 実験では独立バッチの前提を別途確認してください。

preview の内容が期待値と既に一致する場合は再書き込みせず、再開時の余分な I/O を避けます。dangling symlink の `preview.pfm` は上書きせず拒否します。

scene は `include common/materials.rt` のように `.rt` ファイルを include できます。include はその行の位置へ再帰展開され、material 名は root と全 include で共有されます。include と各 asset の相対 path は、それぞれを記述した `.rt` ファイルのディレクトリ基準です。progressive は root と include 先すべてを scene fingerprint に含め、include 内で選ばれる DXR shader variant も判定します。include loop、存在しない include、renderer と同じ root 込み64ファイルを超える深さは拒否します。include scene またはその相対 asset が変化した場合も既存バッチとの混在を避けるため resume を拒否します。
