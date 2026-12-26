# レイを減らさずに交差検査と DXR の形状入力を減らす

2026-12-26。[所有リポジトリの調査](source-review-2026-12-26.md)から、葉の粒度、最近接の枝刈り、区間を使った空判定を既存のパストレーサーで試した。照明、材質、サンプル数、反射回数は固定。比較の対象は CPU の BVH 構築・走査と DXR 1.1 の三角形 BLAS。既存のモード、分光輸送、テクスチャ、配光表も引き続き使える。

- CPU で同じシーンを繰り返し描く場合は `--single8 --interval8 --guard-faces` を候補にする。8 場面で形状検査が 72.1〜87.4% 減った。代わりに箱検査と作業用メモリが増える。構築を含めると 10 万三角形では 2 枚目で回収する試算。
- DXR で通常のメッシュの容量を優先する場合は `--compact-mesh`。10 万三角形で頂点と索引の合計が 83.26%、三角形 BLAS の割当が 61.32% 減った。描画時間の一律短縮は観測していない。
- どちらもオプション。既定の構築方針は維持した。特に DXR の `--blas-policy build` では 1 画素の反例があり、同一画素を必要とする比較には使わない。

## 場面ごとの CPU 設定選択

`tools/select_cpu_traversal.py` は対象シーンで既定と `--single8 --interval8 --guard-faces` を複数 seed・順序を交替して試し、同じ seed の PFM が完全一致することを検査する。各方式の `build_ms + frames_per_build × resident描画時間中央値` を seed ごとに比較し、短縮率の中央値が既定5%以上で、全 seed の画像が一致する場合のみ後者を推奨する。コマンドは自動実行せず、選択したフラグと各測定値を JSON で出す。入力の読み込み、書出しと選択自体の費用は指標に含まず、同じBVHを指定枚数だけ再利用できる仮定である。小さいパイロットはノイズや異なる本番設定の予測誤差を含む。出力にはシーン本体と実行ファイルのハッシュを記録し、include先やテクスチャはハッシュに含めない。

```powershell
python tools/select_cpu_traversal.py scenes/cornell.rt --renderer build/rt_render.exe --spp 4 --depth 5 --workers 1 --frames-per-build 4 --output out/traversal-choice.json
```

適用後も場面・解像度・SPP・worker数・ビルドの更新時に測り直す。試験レンダーや出力先の追加費用があり、シーンの動的更新や他の特殊オプションとの適合を保証しない。測定不能な設定はエラーとして停止する。

両セレクターに `--env-nee` と `--env-uniform-share`、`--camera iid|strata|sobol`、`--light-sampling uniform|power|spatial` を指定すると、本番に合わせた共通条件で両候補を比較できる。DXRの環境NEEはuniformのみ。CPU・DXRとも `--env-nee` と resident 反復が併用できないため、同じseedの独立プロセスを指定回数起動し、画像一致を確認して描画・構築時間の中央値を使う。プロセス起動と環境分布構築は比較指標に含まず、residentとの直接比較には使えない。結果JSONに共通フラグとタイミング方法を残す。

DXR では `tools/select_dxr_geometry.py` が既定と `--compact-mesh` を同じ方法で比較する。判定費用は GPU の AS 構築時間と resident dispatch 時間だけで、CPU側の形状準備・アップロード・画像出力や試験自体の費用は含まない。BLAS容量と頂点・インデックスのバイト数は別々に記録し、容量優先の選択は利用者が判断できる。GPU timestamp の短時間測定には揺らぎがあり、選択結果は対象シーン・GPU・条件に限る。

```powershell
python tools/select_dxr_geometry.py scenes/cornell.rt --renderer build/rt_dxr.exe --spp 4 --depth 5 --frames-per-build 4 --output out/dxr-choice.json
```

## 測定条件

Windows 11 build 26300、Release、Ninja、clang++ 22.1.3。Core i7-13700KF の論理 CPU 4 に固定、1 worker。予備実験だけ論理 CPU 10。DXR は RTX 4070 Ti、ドライバー 621.47、DXC、通常のインラインレイクエリを実機で測定。GPU のコンパイル確認だけの値は含めていない。CPU と GPU の時刻は別々に集計した。

[場面生成](../tools/core_scenes.py)は 6 枚の四角形がある箱を共通にする。room は球 2 個、layers は 12 層 756 球、grid は格子 900 球、scatter は 536 球。terrain、mesh、large はそれぞれ 1,568、18,432、100,352 三角形の起伏。mixed は 1,152 三角形と 2 球を四角形と混在させ、種類別に整列した入力を仮定しない。

- 通常は 96×96、4 spp、深さ 5、`--camera-strata`。GPU の追加試験は 384×384、16 spp、深さ 5。シードは 1709、1877、2027、2357、2593、2797、3011、3257、3499。5 本または 7 本の試験はこの列の先頭を使用した。シードごとに方式の実行順をシャッフル。同じシードの比較が 1 組で、resident の反復を独立標本と数えない。
- CPU は準備描画後に 7 回の描画時間を測り、各回の線形画素の一致も検査。GPU は初回送信後に 7 回または 11 回、`--no-stats` で時刻クエリのディスパッチ区間を測定。各シード内の中央値を取り、表にはそのシード間中央値を記した。GPU の投入待ち込み、初回 AS 構築、CPU の形状準備、プロセス全体はそれぞれ別項目。
- 画素の判定は各バックエンド内の同一シードの PFM 全体を SHA-256 で比較。差がある場合は RGB の変化成分数と絶対差も調べる。CPU と DXR は浮動小数点精度や乱数が異なるため、相互のバイト一致は要求していない。
- [Mitsuba 3.9.1](../tools/core_oracle.py) の `scalar_rgb`、同じ形状と深さ、独立な 1,024 spp を 2 枚平均して 2,048 spp の参照にした。比率は線形 RGB 配列の `||画像−参照||₂ / ||参照||₂`。片方と平均との相対差は 0.738〜0.839%。有限標本であり真値ではない。384² は同じバックエンド内の照合のみ。

## CPU の本試験

[最終比較の集計](measurements/core-bvh/final-cpu.json)。単位は ms。旧版は作業前に保存した実行ファイル、現行対照は今回の実行ファイル。双方で既存の `--sah --avx2 --compact8 --near-auto --reciprocal --cache-faces --sphere4 full 3` を指定した。既定起動の比較は別に載せる。単葉は `--single8`、区間はさらに `--interval8`、分子はさらに `--guard-faces`。右端は旧版と分子の比較。

|場面|旧版|現行対照|単葉|区間|分子|時間短縮|形状検査の削減|分子が速い組|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|layers|63.33|67.19|45.48|41.71|43.53|31.3%|76.1%|9/9|
|grid|43.35|47.24|35.71|35.34|34.74|19.9%|81.4%|9/9|
|terrain|43.49|53.52|35.38|33.99|34.66|20.3%|73.7%|9/9|
|mesh|49.91|55.16|41.98|42.10|39.75|20.4%|72.1%|9/9|
|room|29.99|31.54|23.88|23.65|23.57|21.4%|84.0%|9/9|
|scatter|68.68|70.51|47.35|42.86|43.09|37.3%|87.4%|9/9|
|mixed|43.90|48.08|34.78|33.54|33.18|24.4%|72.9%|9/9|
|large|62.24|72.73|52.49|55.64|49.94|19.8%|72.5%|8/9|

8 場面 × 9 シード × 5 方式の 360 枚で、対照 72 枚に対する 288 比較の差はゼロ。分子まで使うと旧版比で 71/72 組、現行対照比で 72/72 組が短縮した。全試験で最速の組み合わせは一定でない。旧版と同じ設定の現行対照が遅くなる場面もあり、現行対照だけを分母にすると短縮を大きく見積もる。旧実行ファイルの SHA-256 は `780e90a6485df53bea3ccf53e96b925b69e63f4966efead87f196a382501f41d`。作業途中のバイナリで配布はしていない。現行対照はソースから再現可能。

large ではレイ 225,190 本のまま、形状検査 1,169,952 → 321,501、箱検査 5,131,476 → 6,617,300。ノード有効量は 2,823,936 → 4,788,480 B。構築時の一時配列の最大は 17,662,920 B。これは構築用キャッシュと多分岐化用配列の大きい方で、形状本体、ノード、並べ替え配列、プロセス全体のピークは含まない。独自 BVH 構築は 84.5844 → 97.1316 ms。1 回の構築に対し、`ceil((97.1316−84.5844)/(62.2412−49.9440)) = 2` 枚で元が取れる試算。1 枚だけなら合計 146.8256 → 147.0756 ms でわずかに増える。他の 7 場面の試算は 1 枚。ロード、表示、再構築の頻度が異なれば見直す。

## 何を省けたか

1. [構築](../src/bvh_build.cpp)。`--cache-build` で境界と中心を構築中だけ共有。`--leaf-size 1..8` で葉の上限を選び、`--sah-sweep N` では N 個以下の節で整列後の全境界を候補にする。`--sah-longest` はビン分割の最長軸だけを試す。`--sah-stop C` は葉の上限以下でも分割後の面積加重費用に走査費 C を足して得なら分割。深すぎる節は中央分割へ戻す。
2. [二分木の多分岐化](../src/bvh_pack.cpp)。`--sah-pack C` は元の二分木で親に見せる子を 1〜8 個とした最小費用を下から計算する。実体化する節の面積に、子が 4 個以下なら 1、5 個以上なら 1+C を掛ける。葉の形状費は組み替えで共通。C=0 は節数側、C=1 は倍精度の 4 箱単位の組数側を重く見る。面積は訪問確率の代理。費用が表現できない場合やスタック上限を超える場合には従来の 3 段まとめに戻す。
3. [走査](../src/bvh_traversal.cpp)。`--binary-near` は二分木の進入距離を再利用。最近接距離を更新したらそれより遠い候補だけを捨てる。`--mask-children` でヒットした子だけを列挙。`--defer-hit` では経路上で必要な属性だけを決定後に復元し、遮蔽の有無だけなら属性計算を省く。透過マップがあれば UV による受理判定が先なので通常経路へ戻す。通常の面でも交差判定に使った重心座標を UV と補間法線に再利用する。
4. [単葉の専用走査](../src/bvh_single.cpp)。`--single8` は 1 形状の葉、ビン SAH、面積による多分岐化 C=0、コンパクトな BVH8、AVX2、逆数、最近接だけの距離順、マスク、遅延属性、面と構築用のキャッシュを選ぶ。次の子を直接処理し、競合する子だけをスタックに積む。汎用走査と専用走査を比べるには [bench_core.py](../tools/bench_core.py) の `pack` と `single` を使う。
5. [8 箱の区間判定](../include/bvh_interval.hpp)。`--interval8` は外向きの箱に対し、減算前に原点の各成分を `2 ε₃₂ |o| + 10⁻³⁰` だけ両側へ広げる。方向の逆数を倍精度から変換し、[進入距離の下界](../src/bvh8_kernel.hpp)を `1−16 ε₃₂` 倍して比較とスタックに使う。原点と根の座標の絶対値は 10¹⁰ 以下、方向の各成分の絶対値は 10⁻¹⁰〜10¹⁰、レイの下限は 10⁻²⁰〜10²⁰。ゼロ方向など範囲外は既存の倍精度経路に戻す。形状検査は倍精度を維持する。
6. [面の分子判定](../src/bvh_primitives.hpp)。`--guard-faces` は同じ倍精度の分子と行列式から、明らかな外側、属性不要の内側を先に確定する。三角形の和の比較に 8 ε₆₄ の余裕を取り、境界や行列式が範囲外なら従来の 2 除算を使う。負の微小値を割ると −0 になり得るので単純な符号判定はしない。large の中央値は内側 130,891、外側 90,618、通常除算に戻った件数 0。採用後の UV 計算は別途必要な場合がある。

### 比較から分かった限界

[既定起動の追試](measurements/core-bvh/plain.json)では同一シードの 60 枚に差なし。既定 BVH の旧版 → 現行版は room 43.62 → 41.76、grid 173.04 → 202.44、mesh 306.13 → 294.81、large 335.78 → 339.54 ms。grid は 5 組中 2 組のみ短縮、対応のある短縮率の中央値は −5.60%。現行の既定経路自体の速度向上は主張できない。5 シード × 5 反復のため小差の切り分けは保留した。

予備実験は同じ 6 場面、5 シード × 5 反復。構築・走査の実装を分けた時点の実行ファイルで、最終版との絶対時間の比較には使わない。各リンク内で対照と比較する。

|調べたこと|同じ試験内の観測と判断|
|---|---|
|[二分木の近い順](measurements/core-bvh/binary.json)|layers で SAH → 近い順は形状検査 1,995,654 → 1,652,763、182.66 → 178.50 ms。さらに逆数を使うと 112.19 ms。格子は順序だけでは 102.17 → 102.21 ms。|
|[構築時の再計算](measurements/core-bvh/builder.json)|mesh の境界評価 1,057,314 → 18,438 回、構築 24.10 → 17.77 ms。一時領域 1,327,536 B 増。最長軸だけなら構築 10.62 ms、描画 88.19 ms。全境界を走査すると構築 84.51 ms、描画 84.72 ms。構築頻度を無視して後者を選べない。|
|[葉の上限](measurements/core-bvh/leaf.json)|mesh で同じ属性遅延・マスク条件の葉上限 8 → 1 は描画 89.89 → 70.61 ms、構築 15.07 → 30.15 ms。小さい葉は再構築の負担が大きい。|
|[多分岐化](measurements/core-bvh/walk.json)|mesh で C=0 → 1 は 4 箱の組が 1,411,891 → 1,177,390 でも訪問節 715,902 → 952,016、63.40 → 69.25 ms。組数だけの最小化を見送った。|
|[区間の代償](measurements/core-bvh/walk.json)|grid で 4 箱ずつ → 8 箱ずつは組数 909,278 → 455,208、形状検査 200,471 → 201,564、43.77 → 40.86 ms。`packed_groups` は論理的な組数で、実行命令数やハードウェアカウンタではない。|

[汎用と専用の比較](measurements/core-bvh/cpu-main.json) 504 枚と[面判定の追加試験](measurements/core-bvh/guard.json) 392 枚も同一シード差ゼロ。いずれも開発途中の独立した実行で、最終比較の標本数には足していない。

### 交差の回帰試験

- [全探索との照合](../tests/bvh_core.cpp)は最短距離、遮蔽、上限ちょうど、符号付きゼロ、微小方向、葉上限 1〜8 を含む 314,048 問い合わせ。分子の単体試験 250,000 件では内側 98,111、外側 90,300、通常除算 61,589。重なる同距離の別物体が常に同じ順で選ばれる保証まではない。
- [区間の反例と試験](../tests/interval8.cpp)。原点 x=2²⁴+0.25、方向 x=−0.25、箱 x=2²⁴、他軸が t=1 で触れる一点なら、原点をそのまま単精度へ丸めると差が 0 になり接触を失う。区間化でこれを保持。境界に偏らせた 449,817 箱で、倍精度の陽性 176,646 件をすべて保持、余分な陽性 198,217 件。無条件の等価性の証明ではない。極端な平行移動で候補が膨れる場合は `--interval8` を外す。
- [CLI での照合](../tests/core_geometry_cli.py)は三角形、四角形、球を混在させ、テクスチャ、法線、環境、透過、半分の配光表を検査。透過は圧縮前後の一致に加えて、透過なしと画像が変わることも検査する。通常版の DXR 1.1 で OMM 用 SDK を使わないビルドでも、透過マップがあれば不透明フラグを外し候補をシェーダーに渡すよう修正した。

## DXR の三角形入力

[入力の生成](../src/dxr_geometry.hpp)と[シェーダーの面番号](../shaders/pathtrace.hlsl)を対応させた。従来は四角形 Q と三角形 T に各 2 枚分を確保し、三角形の後半は同じ頂点を繰り返す縮退面。`--compact-faces` は四角形を先頭に並べ、三角形を 1 枚にして 2Q+2T → 2Q+T。インスタンス ID に境界を入れ、交差後に仮想的な面の前半・後半の番号へ戻す。影の透過候補にも同じ対応を使う。元の発光面の列挙順、面別 UV、補間法線、材質は保持する。

`--index-vertices` は FP32 の 3 座標のビット列が同じ点を共有する。異なる符号のゼロや近いだけの点は併合しない。固有頂点が 65,536 個までなら 16 bit、それ以上は 32 bit。[境界のテスト](../tests/dxr_geometry.cpp)では 65,535、65,536、65,537 個と非共有面の復元を確認。

`--blas-policy trace|build|memory` は通常の BLAS 全体のヒント。TLAS は変更しない。`--compact-mesh` は実三角形を含む場合だけ三角形 BLAS をメモリ優先にし、索引込みで小さくなる場合だけ索引を残す。球の手続き型 BLAS は走査優先を維持。CLAS、PTLAS、OMM との併用は対象外。

[384² の方針比較](measurements/core-bvh/dxr-policy.json)。9 シード、11 反復。全体は `--compact-faces --index-vertices --blas-policy memory`、限定は `--compact-mesh`。入力は頂点と索引だけ、割当は三角形 BLAS の結果バッファだけ。シーン全体の常駐量、ドライバー内部の実使用量、実際のバス転送量とは区別する。

|場面|入力 B　従来 → 限定|割当 B　従来 → 限定|従来 ms|全体 ms|限定 ms|
|---|---:|---:|---:|---:|---:|
|large|7,225,776 → 1,209,828|14,043,520 → 5,431,680|4.470|4.860|4.589|
|mesh|1,327,536 → 228,324|2,581,376 → 1,003,008|1.873|1.762|1.744|
|mixed|83,376 → 14,628|165,376 → 67,328|2.012|1.952|1.953|
|layers|432 → 432|3,584 → 3,584|4.106|7.548|4.327|
|grid|432 → 432|3,584 → 3,584|2.767|4.390|2.774|
|scatter|432 → 432|3,584 → 3,584|2.731|9.366|2.822|

large は 200,716 → 100,364 三角形。頂点は 50,637 個に減り、607,644 B と索引 602,184 B になった。GPU の初回 AS 構築は 1.340 → 0.547 ms、CPU での形状準備は 6.901 → 8.746 ms。ディスパッチは限定が 5/9 組で短く、シード間の 95 パーセンタイルは 10.25 → 11.06 ms。変動が大きく、速度より容量の改善が根拠となる。球だけの負荷では全体の方針変更で大幅に悪化した。三角形を含まない場合、限定と従来の設定は同じなので時間差は測定のぶれも含む。計測中にコマンドキュー作成が一度失敗し、同じ条件で完了した組を残して再開した。全 162 枚で基準からの差なし。

### 画素差が出る条件

[96² の 240 枚](measurements/core-bvh/gpu-main.json)と[最終版の 80 枚](measurements/core-bvh/dxr-final.json)はすべて対応する基準 PFM と一致した。[384² の 216 枚](measurements/core-bvh/gpu-384.json)では mixed、シード 1709、`--compact-faces --blas-policy build` の 1 枚で RGB 3 成分に差が出た。読み出し後の 0 始まりの画素 (65, 323)、最大絶対差 0.00900719、対照比 L2 が 1.0037×10⁻⁵。[最終版の再試験](measurements/core-bvh/dxr-edges.json)でも再現した。

[切り分け](measurements/core-bvh/dxr-control.json)では圧縮を外した `--blas-policy build` 単独でも同じ差の大きさを再現。`--compact-faces` 単独と `--compact-mesh` では差なし。この GPU と入力では構築方針の変更だけで差が発生し得る。交差器の内部実装や丸め位置は未特定で、別ドライバーや同距離の面、極端な座標にも一致を保証するものではない。

### 参照との差

[CPU の分子判定まで](measurements/core-bvh/final-cpu.json)と [DXR の限定](measurements/core-bvh/dxr-final.json)。同じバックエンドの対照と一致したので、この表の差にはもともとの有限サンプルのノイズ等を含む。

|相対 L2（%）|room|layers|grid|terrain|scatter|mixed|mesh|large|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Mitsuba 片方と平均|0.796|0.839|0.738|0.780|0.764|0.762|0.805|0.738|
|CPU 9 シード中央値|10.037|10.239|9.895|9.836|11.326|9.986|9.892|9.893|
|DXR 5 シード中央値|9.582|9.768|9.449|9.386|10.941|9.515|9.387|9.367|

## 再現手順

リポジトリ直下で実行する。Python は NumPy、Mitsuba 3.9.1 がある環境を選ぶ。DXR の実機試験は対応機で `RT_TEST_DXR=ON` にする。CPU 単独ならこの設定と GPU のコマンドを省ける。論理 CPU の番号は環境に合わせる。

```powershell
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DRT_TEST_DXR=ON
cmake --build build
ctest --test-dir build --output-on-failure
python tools/core_oracle.py
python tools/bench_core.py guard --label final-cpu --cpu 4 --resident 7 --methods single single32 guard32 --scenes layers grid terrain mesh room scatter mixed large
python tools/bench_core.py dxr --label dxr-final --resident 7 --methods mesh_only --seeds 1709 1877 2027 2357 2593
python tools/bench_core.py dxr --label dxr-policy --reference-spp 0 --width 384 --spp 16 --resident 11 --methods small mesh_only --scenes layers large mixed scatter grid mesh
python tools/bench_core.py dxr --label dxr-control --reference-spp 0 --width 384 --spp 16 --resident 9 --methods compact build_only build mesh_only --scenes mixed --seeds 1709 1877 2027 2357 2593
python tools/core_report.py final-cpu dxr-final dxr-policy dxr-control
```

上の CPU コマンドは現行 4 方式を比較する。手元に旧版があれば `--before 旧版の実行ファイル` で 5 方式になる。既定起動の対照には `plain` を使う。構築や走査を個別に調べる場合は以下を使う。

```powershell
foreach ($suite in 'binary','builder','leaf','walk') {
    python tools/bench_core.py $suite --cpu 10 --resident 5 --seeds 1709 1877 2027 2357 2593 --scenes layers grid terrain scatter room mesh
}
python tools/bench_core.py cpu --label cpu-main --cpu 4 --resident 5
python tools/bench_core.py dxr --label gpu-main --resident 7 --methods compact indexed build memory small --seeds 1709 1877 2027 2357 2593
python tools/bench_core.py dxr --label gpu-384 --reference-spp 0 --width 384 --spp 16 --resident 11 --methods compact indexed build memory small --scenes mesh large mixed layers
```

[計測](../tools/bench_core.py)は `out/core/名前/results.json` に全方式がそろったシードごとに保存する。`--resume` は同じ条件、実行ファイル、場面、参照のときだけ使う。ドライバーや外部シェーダーを変更した場合は別名で新しく計測する。[集計](../tools/core_report.py)の既定出力先は `out/core/reports`。公開用の[集計ファイル](measurements/core-bvh/)では `seed_ms` が各シード内の中央値、`ms` と `p95_ms` がその中央値と線形補間した 95 パーセンタイル。件数も各列で独立に中央値を取った。`reduction_pct` は中央値どうし、`paired_median_pct` はシードごとの短縮率の中央値、`wins` は短縮した組数。少ない測定点から得た記述統計であり、信頼区間ではない。
