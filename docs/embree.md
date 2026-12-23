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
