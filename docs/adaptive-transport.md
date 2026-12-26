# 遮蔽による枝の重み付けと Sobol 次元・光源選択の自動化

## 商用 adaptive sampling との差分と pilot budget 試作

Arnold の公式資料では画素間の標本値の変動に応じて camera samples を配分し、最低・最大 SPP と閾値を使う。Redshift も unified sampling を用い、画素の視覚的重要度に応じて各効果の標本数を調整する。既存の `--sample-budget` は CPU/DXR の両方にあるが、CPU は guard CV と camera/path Sobol が必須で、GPU 側も guard CV と Sobol が必須。よって通常の IID path tracing に使える自動 adaptive sampling とは異なる。

`tools/adaptive_budget_render.py` は二つの低 SPP pilot 画像の画素差を雑音の粗い代理として budget を作り、同じ平均 SPP で既存 budget renderer を呼ぶ試作である。CPU は Cornell 64²、target mean 8 SPP、pilot 2 SPP、2/14 SPP の map を作り、4096画素に各予算を半分ずつ割り当てた。DXR の同じ guard CV/Sobol 条件では fixed 8 SPP dispatch 0.175–0.179 ms に対し、可変 map は 0.279–0.284 ms。5 seed 全てで遅く、pilot 2回の費用も追加される。二画像差は較正された分散推定ではなく、明るい小領域や複雑な反射を取りこぼし得る。この試作は既定には採用しない。

per-pixel SPP が異なれば同じ seed でも系列と画素値が変わるため、fixed と adaptive の直接差は画質の正解ではない。Mitsuba 等の独立高 SPP 参照による画質評価、pilot cost を含む equal-time comparison、複数シーン、spatial smoothing / tile aggregation、停止基準と最小・最大予算の効果を調べる必要がある。これは Arnold / Redshift の adaptive sampler を実装できたという結果ではなく、budget format へつなぐ実験の入口である。

再現: `python tools/adaptive_budget_render.py scenes/cornell.rt out/adaptive.pfm --backend dxr --renderer build/rt_dxr.exe --spp 8 --pilot-spp 2 --depth 4 --min-spp 2 --max-spp 14 --tile 1`。ツールは既存の pilot / output / budget path に上書きしない。

[前回](transport-sampling.md)からの変更。DXR 1.1 inline、RTX 4070 Ti、Release、64²、深さ 6、16 spp、RR なし。特殊化有効、統計なし。Mitsuba 3 scalar_rgb 2048 spp × 2（632,914）の平均に対する線形 RGB 相対 L2 誤差をシード間で平均した。参照画像にもノイズは残る。

## 1. 遮蔽を考慮した木

--light-sampling visibility では、木の上位 2 段で各子の中心へ短い両端の余白を設けた線分レイを飛ばす。遮蔽時のスコアを 0.12 倍し、従来の条件付き確率 0.05+0.90a/(a+b) を適用。実際の影判定を残す。直接光抽選と BSDF ヒット時の MIS 確率の双方で同じ頂点と同じ木を使う。各回最大 4 本追加。実数上は子確率の和が 1 で全葉に正の確率が残る。有限ビット乱数による微小区間の脱落や、中心と面全体の可視性のずれは防げない。

予備実験は 4、64、196 灯（最後だけ仕切りあり）、1711/1811、4 方式 × 5 次元設定。196 灯の select で通常の木 9.909% / 0.615 ms、遮蔽付き 10.076% / 1.124 ms。評価用には別シードと別の配置条件を使用。全シーンが同系列の室内なので一般化には限界がある。

## 2. 次元を光源数で選ぶ

--camera-sobol と --path-mode auto を指定。off はカメラだけ、full は従来の最大 28 追加次元。first は第 1 頂点の最大 7 次元、light はその光源選択と面上 UV の 3 次元、select は選択の 1 次元。使わない次元は通常乱数。分岐による乱数列のずれを避けるため元の乱数消費は残す。256 spp 以下の表面専用。

## 3. 光源数で方式を切り替える

--light-sampling auto と次元 auto は独立に指定できる。8 灯以下で空間全走査＋first、9〜64 灯でパワー＋select、65 灯以上で木＋light。小規模では空間推定の精度、中規模では費用、大規模では全走査の回避を優先した仮説であり、閾値の最適性は未証明。auto-visible は 65 灯以上で遮蔽付き木を選ぶ。既定値は不変。自動指定と対応する手動指定の画像一致を各シードで検査した。

|評価条件|一様＋自動次元 %|自動方式＋経路乱数 %|自動方式＋full %|両方自動 %|CPU 木 full % / ms|DXR 木 full %|
|---|---:|---:|---:|---:|---:|---:|
|4 灯 仕切り|2.856|2.466|2.095|2.104|2.154 / 121.0|2.157|
|9 灯 仕切り|5.062|4.459|3.409|3.539|3.193 / 144.8|3.194|
|144 灯 仕切り高さ 2.97|14.405|10.198|9.650|9.729|9.649 / 220.8|9.650|
|196 灯 仕切りなし|12.454|9.524|9.316|9.367|9.314 / 210.7|9.316|

CPU は既存の木の検証。自動選択・代理レイは DXR 実装。9 灯ではパワー＋first の 3.425% にも負けた。196 灯ではパワー＋first が 9.825%。速度優先ならパワーも候補に残る。

### 起動を除いたペア測定

同一指定でも別プロセスでは GPU 混雑による大差があった。--paired-transport を追加し、同じ AS、PSO、シードで指定と対照を AB/BA 交互に実行。初回とウォームアップ 3 組を除き 41 組 × 3 シード（1931,2027,2141）。GPU タイムスタンプは dispatch のみ。起動・転送・構築・CPU 待機を除外。時間は全 123 組の各列中央値、比はペアごとの指定/対照の中央値と四分位範囲。各反復は独立した画質標本ではない。

|灯数|自動 / 同方式 full ms|比 [Q1,Q3]|遮蔽付き / 通常の木 ms（自動次元）|比 [Q1,Q3]|
|---|---|---|---|---|
|4|1.551 / 1.581|0.979 [0.860,1.120]|—|—|
|9|1.453 / 1.494|0.969 [0.893,0.982]|—|—|
|144|1.650 / 1.688|0.971 [0.944,0.989]|2.170 / 1.662|1.335 [1.122,1.585]|
|196|1.641 / 1.692|0.969 [0.808,1.050]|2.124 / 1.640|1.341 [1.179,1.548]|

遮蔽付きの誤差は 144 灯 10.123%、196 灯 9.444%。両方で悪化したため自動の標準候補から外した。代理レイを減らす前に、群の一部だけが見える場合の誤判定を調べる必要がある。自動次元は full より約 2〜3% 短いが誤差は少し増えた。GPU 使用率 100% が観察され、専有できていない。特に一様とのペア時間比は 1.19〜4.13 で自動が遅く、画質一致での速度優位は示していない。自動選択処理は CPU で各シーン中央値 0.8〜1.1 µs、別途光源準備 0.0034〜0.0998 ms。

## 再現

[記録](measurements/adaptive/) の pilot と test は各条件 19 回の個別測定。pairs を速度比較に優先する。Release ビルド後に以下を実行。

~~~powershell
foreach ($step in '--refs','--pilot','--test','--uniform','--cpu','--pairs') {
    python tools/bench_adaptive.py $step
}
python tools/summarize_adaptive.py out/adaptive/test.json out/adaptive/pairs.json
~~~
