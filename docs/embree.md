# Intel Embree 4 と独自 BVH8 の比較

[Intel Embree 4.5.0 Windows x64](https://github.com/RenderKit/embree/releases/tag/v4.5.0) のCPU版を使用。tools/get_embree.ps1 は公式ZIPのSHA-256を固定して確認し out/embree450 に展開する。バイナリはコミットしない。通常の rt_render と DXR ビルドは Embree に依存しない。

~~~powershell
./tools/get_embree.ps1
cmake -S . -B build-embree -G Ninja -DCMAKE_BUILD_TYPE=Release -DRT_ENABLE_DXR=OFF -DRT_ENABLE_EMBREE=ON "-Dembree_DIR=$PWD/out/embree450/lib/cmake/embree-4.5.0"
cmake --build build-embree --target rt_render rt_embree rt_embree_tests
ctest --test-dir build-embree -R embree --output-on-failure
build-embree/rt_embree scenes/many_lights.rt out/embree.pfm 8 601 6 --resident 5 --guard-cv --camera-sobol --path-sobol --light-sampling grid
~~~

Release、Clang 22.1.3、Windows x64。球は SPHERE_POINT、四角形は QUAD、三角形は TRIANGLE とし形状別のローカル番号から元のプリミティブ番号へ戻す。最近接は rtcIntersect1、遮蔽は rtcOccluded1。シェーディング、光源抽選、乱数生成は同じ C++ 実装。外部ライブラリの内部ノード数・プリミティブ試験数は不明であり、独自カウンターのゼロは処理の省略量に換算できない。

- rt_embree の既定 --embree-mode native は単精度の距離・法線を使う。交差位置は元の倍精度レイに距離を代入する。
- --embree-mode refine は選ばれた最近接候補を元の倍精度形状で再検査し、不成立なら全探索。候補なしの見落とし、別のより近い交差、遮蔽の誤判定は救えない。
- --embree-robust は RTC_SCENE_FLAG_ROBUST を指定する。--embree-mode off は同じ実行ファイル内で独自走査を使う。

rt_embree は通常のシーン構築後に追加でEmbreeのデバイスと加速構造を作り、追加時間を embree_build_ms に記録する。build_ms・メモリ欄には独自構造も含むので純粋な構築性能の比較には用いない。描画は --resident の反復区間で計測する。

embree_geometry は球の内外、有限区間、四角形の両側、三角形の内外、混在時のID対応を総当たりと照合する。全形状の浮動小数点境界までの一致を保証するテストではない。

## 1. 単一レイ API の描画比較

python tools/bench_embree.py。i7-13700KF、1描画スレッド。構築時にEmbreeが使うスレッド数は制限していない。64²、8 spp、深度6、8 seed、各方式2回練習後7回の描画のみ（起動・構築・画像保存除外）。seedごとに実行順をシャッフル。独自版はSAH、AVX2、圧縮BVH8、適応順、面キャッシュ、Sphere4 full 3、逆数。36灯は格子＋ガード付き被覆補正、他は光束比例。カメラと経路にSobolを使用した。rough.rt の ggxauto はMitsuba側に同じ補償がないため、両者を単一散乱ggxに変えた入力を single とした。参照は Mitsuba 3 scalar_rgb 2048 spp×2平均。誤差は線形RGB相対L2のseed平均、時間は各seedの中央値の中央値、速度比は対応するseedの時間比の中央値。非専有環境のため速度比と表の時間の商は一致しない。

|入力|BVH8 ms|Embree native ms|速度比|native勝数|L2 自作 / native %|
|---|---:|---:|---:|---:|---:|
|many_lights|36.706|36.238|0.999|4/8|2.265 / 2.265|
|triangles|15.108|15.254|1.005|5/8|7.673 / 7.673|
|specular|44.078|48.176|0.915|3/8|9.244 / 9.244|
|cornell|43.141|43.994|0.998|4/8|4.416 / 4.416|
|single|42.254|40.756|0.986|2/8|5.816 / 5.816|

36灯の時間比のseed単位ブートストラップ95%区間は0.958〜1.054倍。ここでは切り替える根拠が弱い。小規模シーンかつカメラ・シェーディング込みであり、Embree全般の上限を示さない。off と通常ビルドは全画素一致。nativeは36灯で1e-5以上の差が平均約57画素（判定は厳密には > 1e-5）、最大差0.004898。robustは最大差0.02125。丸めたL2だけでは個別の相違が見えない。[試行と集計](measurements/embree)

## 2. 同一レイの再生

cmake --build build-embree --target rt_ray_stream の後 python tools/bench_ray_stream.py。独自BVH8でまず完全な光路をたどり、カメラ、反射・屈折後、影の入力レイを倍精度で保存する。各クラスを同じ順で渡し、Embree入力への変換と呼び出し、最近接のID・法線復元を含めて比較した。交差結果の照合・割り当て・光路生成は時間外。キャッシュと分岐の状態が本番と異なるため、再生の時間を足してフレーム時間を推定しない。クラス分離後も画素内の順序は保持する。

各5 seed、8 spp、4方式の実行順を回転・反転し16周。各周のBVH8時間 / native時間をseed内で中央値にし、さらにseed間の中央値を取った。1を超えるとEmbreeが速い。BVH8は内部カウンタを含み、Embreeは内部の試験数を測っていない。

|入力|形状数|一次|間接|影|余分な遮蔽|
|---|---:|---:|---:|---:|---:|
|36灯|65|0.734|0.954|0.759|315|
|鏡面・ガラス|8|0.637|0.952|0.731|58|
|三角形|5|1.006|0.976|1.216|0|
|球900個|906|0.883|1.206|0.903|64|
|多層球|762|0.988|1.380|1.126|50|
|Cornell|8|0.756|0.978|0.773|70|
|床メッシュ|519|0.775|0.969|0.680|70|

[クラス別の全試行](measurements/embree/streams)。総数6,479,817本。nativeの一次と間接で命中ID不一致は0件、影2,214,902本中627本で余分な遮蔽。相違例だけを総当たり倍精度で再判定し全件で独自版と一致した。nativeで最近接を調べ直すと627本すべてが発光面に当たり、うち534本は区間終端から1e-4以内だった。refineの診断用最近接は倍精度で再判定済みなので、extra_light がゼロでも遮蔽が直ったことを意味しない。36灯の robust は315件から418件に増えた。薄い角度の区間終端を次に検証する。

## 3. 発光面自身による余分な遮蔽

--embree-emitters plane を追加した。すべての発光面が同じ高さの水平四角形のとき、点 a から光源上の b へ向かう線分の高さは y(t)=(1−t)ay+t by である。ay≠by なら 0≤t<1 で y(t)≠by なので別の同一平面上の光源も遮蔽物になれない。平行で共面なら面の射影はゼロで、面積光源の寄与はない。平面との距離に対する誤差が δ なら、レイ方向の誤差は概ね δ/|dy| となり、固定長の終端短縮だけでは浅い角度に弱い。

この性質を使い、光源を独立した形状グループにまとめ、光源へ向かう影レイだけでそのマスクを外す。--embree-emitters split はグループ分離のみ。カメラ・後続経路・一般の遮蔽問い合わせには適用しない。異なる高さや傾きを持つ光源があると拒否する。発光面以外の遮蔽物に対する浮動小数点誤差は残る。

tools/bench_embree_plane.py。7シーン同一レイ再生でnativeとsplitの余分な影は各627本、planeは0本、見落としも0本。影以外の命中IDも一致。[再生データ](measurements/embree/plane)

描画全体では64²・8 spp・8 seed・5回の中央値、36灯のMitsubaは2048 spp×2、他は1024 spp×2。Δは独自版に対する線形RGB最大絶対差。表の時間はms。

|シーン|BVH8|plane|plane＋refine|Δ plane|Δ plane＋refine|Mitsuba L2 %（BVH8）|
|---|---:|---:|---:|---:|---:|---:|
|36灯|28.330|30.639|33.542|0.004898|0|2.265|
|900球|43.857|43.739|44.137|0.014620|0|4.229|
|多層球|64.754|61.913|61.149|0.032925|0|4.793|
|床メッシュ|45.476|48.345|59.138|0.000440|0|4.380|

36灯で1e-5を超える画素数はnativeの平均56.875からplaneの2.125に減少。最近接の位置・法線誤差は後続経路を変える。refineの併用で全32画像がFP32出力で一致したが、床メッシュでは時間比0.790倍で速度面に不利。一般的な厳密性保証ではなく、検証モードとして残す。
