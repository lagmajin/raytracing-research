# 再開可能な独立バッチ描画

`tools/progressive.py` は同じ `.rt` シーンを独立した seed で CPU または DXR に分割描画します。各完了バッチの PFM と renderer metadata を残し、毎バッチ後に線形 RGB の spp 加重 `preview.pfm` を更新します。

```powershell
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-progress --batches 8 --spp 16 --seed 5100 --depth 6
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-progress --batches 8 --spp 16 --seed 5100 --depth 6 --resume
```

CPU では `--camera-sampler shared-jitter` または `shared-jitter-raster` も選べます。これは1サンプルのバッチを異なるseedで積み上げ、shared-jitter raster版は同じ画素位置の全BVH結果を置き換えます。

```powershell
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-shared --batches 16 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-jitter-raster
python tools/progressive.py scenes/cornell.rt --exe build/rt_render.exe --output-dir out/cornell-shared --batches 16 --spp 1 --seed 5100 --depth 6 --camera-sampler shared-jitter-raster --resume
```

Shared camera samplers require `--spp 1` in every batch. Batch seed is `--seed + index`; the manifest requires a contiguous batch prefix with each distinct expected seed. Sampler name is included in new shared-mode manifests and resume rejects switching between `shared-jitter`, `shared-jitter-raster`, and IID. Existing IID manifests keep their prior config shape and remain resumable. These sampler choices are CPU-only. Raster mode may be requested but rejected by the scene preflight (for example, when the camera is inside a sphere); that batch is valid all-BVH output, and resume retains the same raster-requested sampler identity. The sidecar's `cpu_primary_raster_used` field records which path ran.

ファイルは `part_0000.pfm` / `part_0000.pfm.json`、`preview.pfm`、`.progressive.json` です。seed は開始値から 1 ずつ増やします。`--resume` では scene 本体と認識済みの相対アセット（OBJ、MaterialX、photometry、各 PFM map）、実行ファイルの SHA-256、spp・seed・depth を照合します。DXR はシーンにより `pathtrace.dxil` または `volume.dxil` を選び、albedo/normal/environment map または有効な OBJ 補間法線があれば `.checker` variant を選択するため、その実際の shader も照合します。progressive は renderer 追加オプションを渡しません。`--no-stats` は `readShader` の variant を変えませんが、`--static-no-stats` は `.nostats` variant に変えるため未対応です。PFM と sidecar の保存済み SHA-256、seed、spp、depth、寸法も確認します（DXR sidecar に幅と高さがない場合は PFM ヘッダーで照合します）。いずれかが違う、欠ける、余分なファイルがある場合は拒否します。出力ディレクトリは新規か空で開始し、既存のユーザーファイルを上書きしません。

再開時は保存済み画像を順に一度だけ float64 accumulator に復元し、以後の各バッチは accumulator に一度加えて preview を直接更新します。加重平均の更新関数は `merge_films.py` と共通で、最終 float32 PFM は同じ順の一括合成と一致します。preview 更新直前にも、出力がmanifestの保存済みハッシュか今回の期待値と一致することを確認し、開始後に差し替わったファイルを上書きしません。更新は同じ出力ディレクトリの一時 PFM を完成させてから置き換えるため、preview がハードリンクでも別名のファイルを変更しません。完成した一時 PFM の置換前、または置換後でmanifestのハッシュ確定前に中断した場合は、検証済み part から期待する PFM ハッシュを再計算し、一致した場合だけ一時ファイルの採用または再開状態の修復を行います。途中までの一時ファイルや、part の描画中断で未記録のファイルが残った場合は拒否します。確認後にその出力ディレクトリを片付けて再実行してください。`--batches` は保存済みバッチ数以上なら増減でき、既存分の seed と設定は変わりません。標準の固定 spp・seed・depth を扱い、前述の camera sampler 以外の追加 renderer オプション、pixel-varying spp、バッチごとの異なる scene や変換は指定できません。sidecar が `variable_spp: true` と記録した結果や、spp・seed・depth が指定と合わない結果は拒否します。独立性は seed を分けることで意図しますが、共有履歴や外部状態を持つ renderer 実験では独立バッチの前提を別途確認してください。

preview の内容が期待値と既に一致する場合は再書き込みせず、再開時の余分な I/O を避けます。dangling symlink の `preview.pfm` は上書きせず拒否します。

scene は `include common/materials.rt` のように `.rt` ファイルを include できます。include はその行の位置へ再帰展開され、material 名は root と全 include で共有されます。include と各 asset の相対 path は、それぞれを記述した `.rt` ファイルのディレクトリ基準です。progressive は root と include 先すべてを scene fingerprint に含め、include 内で選ばれる DXR shader variant も判定します。include loop、存在しない include、renderer と同じ root 込み64ファイルを超える深さは拒否します。include scene またはその相対 asset が変化した場合も既存バッチとの混在を避けるため resume を拒否します。
