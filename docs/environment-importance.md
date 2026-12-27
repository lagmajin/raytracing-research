# 環境マップの方向分布プロトタイプ

`include/environment_distribution.hpp` は、緯度経度形式の環境マップから方向と球面上の確率密度を生成する分布です。CPU・DXRレンダラーと Light Mix で `--env-nee` を指定すると環境光の直接サンプルとBSDFサンプルをMISで組み合わせます。既定では無効です。Light Mix では両方の環境寄与を `environment.pfm` に記録し、後からRGB倍率を変更できます。発光面やLinkingは従来どおり扱われ、環境自体はLinkingの光源対象ではありません。

```powershell
build/rt_light_mix.exe scene.rt out/mix-env-nee 64 42 6 --env-nee
build/rt_dxr.exe scene.rt out/dxr-env-nee 64 42 6 --light-mix --env-nee
python tools/light_mix_compose.py out/mix-env-nee out/mix.pfm
```

出力manifestの `environment_nee` は設定を記録します。環境のないシーンでは `--env-nee` を拒否します。分布の構築費とメモリが追加され、同一標本数でも画質改善は場面によります。

`--env-uniform-share VALUE` を `--env-nee` と一緒に指定すると、全天一様の混合率を `0.000001`〜`1` の範囲で調整できます。CPU・DXRの通常描画とLight Mixで共通です。既定は従来どおり `0.1`、`1` は全天一様のみです。例えば `0.25` は重点分布75%と一様25%の混合で、密度とMIS重みにも同じ比率を使用します。値が小さいと重点化は強くなりますが、補間や遮蔽で予想外に明るい方向の選択確率が小さくなり、分散が増え得ます。比率1でも直接環境光の影レイとMISは残るため、`--env-nee` 自体を切ることとは異なります。出力の `environment_uniform_share` に設定値を記録します。

```powershell
build/rt_light_mix.exe scene.rt out/mix-env-quarter 64 42 6 --env-nee --env-uniform-share 0.25
build/rt_dxr.exe scene.rt out/dxr-env-quarter 64 42 6 --light-mix --env-nee --env-uniform-share 0.25
```

人工HDRIの輝点シーン（64×32環境の2×2画素が明るい、48×48、16 spp、深度4、5 seed）で一様混合率 0.001 / 0.1 / 1 を比較した。CPUの線形RGB MSE中央値は 0.430672 / 0.434009 / 4.189677、DXRは 0.439849 / 0.443238 / 3.844695。参照は独立seedのCPU 2048 spp画像で有限ノイズを含み、同一sppの比較である。CPU描画時間中央値は 30.49 / 31.26 / 27.90 ms、DXRの単発dispatch中央値は 0.528 / 0.256 / 0.216 msだったが、短時間GPU測定には揺れが大きい。重点分布の選択による画質差と、等時間の結果や他の環境への一般化は分けて考える。[各seedの値](measurements/renderer-performance/environment-mixture-pilot.json)。

```powershell
python tools/bench_environment_mixture.py --cpu build/rt_render.exe --dxr build/rt_dxr.exe --scene out/environment-nee/scene.rt --reference out/environment-nee/reference.pfm --output out/environment-mixture.json
```

DXRは元の環境画像で放射輝度を評価し、重点分布だけを最大1024×512セルへ平均します。単精度CDFの保存境界の差を選択確率に使い、ゼロ幅のセルを二分探索で飛ばします。指定された全天一様成分を使いますが、乱数・方向計算も単精度のため連続分布と完全には一致しません。DXRのCDFは4 byte/セルで最大2 MiB、入力画像や構築中のCPUメモリ・転送は別です。通常描画、Light Mix、リンクおよび不透明度マップを併用でき、RIS・媒体・スペクトルなど未検証の組み合わせは拒否します。分布の精度、元画像との対応、GPU実行時間とMitsuba比較は別途測る必要があります。

```cpp
std::vector<double> rgb = {1, 1, 1,  10, 10, 10}; // 幅2、高さ1、線形RGB
rt::EnvironmentDistribution dist(2, 1, rgb);
auto sample = dist.sample(u0, u1, u2); // 各乱数は [0, 1)
double p = sample.pdf;                 // 球面立体角あたりの密度
double same = dist.pdf(sample.direction);
```

入力は画像の上端からの行優先RGBで、有限・非負の線形値です。画素の線形輝度と正確な球面セル面積の積を使ってCDFを作り、選択されたセル内では経度と緯度の余弦を一様に選びます。既定では10%を球面一様分布と混ぜます。補間により隣接画素へにじむ光や、輝度による近似で見落とす方向にも正の確率を残すためです。黒画像は一様分布になります。画像端と極では確率密度をセルとして扱います。

幅 `W`、高さ `H`、`N=W×H` とすると、構築は理論上 `O(N)`、各サンプルのCDF探索は `O(log N)`、PDF評価は `O(1)` です。保持する `double` 配列は確率質量と累積分布の2本で、合計 `16N` バイトです。例えば 1024×512 では約8 MiBで、元画像や配列管理領域は含みません。構築中は別に輝度用 `double` 配列が一時的に `8N` バイト必要です。これは**容量の計算値**で、処理時間や実メモリ使用量は測定していません。

CPU試験実装は遮蔽レイ、BSDF側の密度評価、環境へ外れたレイのMIS重みを扱います。環境用の疑似乱数ストリームは経路RNGの2出力から64-bit seedを作ります。別ストリームですが数学的な独立性の証明ではなく、統計的な偏りは別途検証が必要です。媒質、分光、Sobol、履歴、可視性の削減や適応サンプルなどとの組み合わせは未検証で、対応外のCLIオプションは拒否します。有限面光源の選択やV-RayのLight Cacheを使ったAdaptive Domeそのものではありません。

参考にした [V-Ray Dome Light の公開API説明](https://docs.chaos.com/vray_app_sdk/doc/cpp/class_v_ray_1_1_plugins_1_1_light_dome.html) では、テクスチャに合わせた方向選択やMISを扱っています。対応機能の存在を設計の参考にしたもので、内部実装や同等の性能を主張するものではありません。

## 予備比較

### Light Mix の接続確認と予備測定

CPU Light Mix では、環境光へのmissと直接サンプルの寄与を同じ環境レイヤーへ加算し、元のMIS重みを維持する。均一環境1と反射率0.8の拡散面、環境マップ2倍の1画素では、解析値0.8と1.6をそれぞれ0.03と0.06以内で確認した。リンク併用と再合成も確認した。

同じ人工輝点シーンを RTX 4070 Ti、DXR Light Mix、48×48、16 spp、深度4、5 seed で比較した。従来→重点の線形RGB MSE中央値は 4.270158→0.443238（約89.6%減）、単発GPU dispatch中央値は 0.144992→0.240640 ms（約66.0%増）。プロセス全体中央値は 583.34→582.50 ms で、起動・読み込み・書き出しが支配的だった。CDFは8,192 B。各seedの順序を入れ替えており、参照はCPUの有限2048 spp、同一spp比較で等時間ではない。GPU時間は各プロセスの単発dispatchであり、小さなシーンの予備結果から一般的な高速化は主張できない。[各試行](measurements/renderer-performance/light-mix-environment-nee-dxr.json)。

Windows・Intel Core i7-13700KF・clang++ Release `-O3`、CPU単一スレッド、下記と同じ人工輝点環境、48×48、16 spp、深度4、5 seed。既存の `--env-nee` 2048 spp・別seed参照に対する線形RGB MSEの中央値は、従来 4.753386 → `--env-nee` 0.434009（約90.9%減）。プロセス全体の壁時計中央値は 27.240 → 34.793 ms（約27.7%増）で、起動・分布構築・描画・書き出しを含み、CPU affinity は固定していない。計測順序を各seedで入れ替えたが、短時間でばらつきがあり、等時間比較でも独立のMitsuba参照でもない。参考画像の残差、実際のHDRIや遮蔽の異なる場面、色変更後の分散は未評価。このCPU測定ではGPUを対象にしていない。[全測定](measurements/renderer-performance/light-mix-environment-nee.json)。

```powershell
python tools/bench_environment_nee.py --out out/environment-nee-reference
python tools/bench_light_mix_environment_nee.py --scene out/environment-nee-reference/scene.rt --reference out/environment-nee-reference/reference.pfm --out out/light-mix-environment-nee
python tools/bench_light_mix_environment_nee.py --dxr --scene out/environment-nee-reference/scene.rt --reference out/environment-nee-reference/reference.pfm --out out/light-mix-environment-nee-dxr
```

`--dxr` では各seedのGPU dispatch時間とプロセス時間を別々に記録する。GPU時間は描画dispatch、プロセス時間は起動・準備・描画・書出しを含む。どちらも有限参照との同一spp比較であり、等画質・等時間比較ではない。

Windows、Intel Core i7-13700KF、clang++ Release `-O3`、1 worker、48×48、深度4、各5シード。64×32環境画像の2×2画素だけが明るい人工的な場面と、同じ形状に一様環境を使う場面で比較しました。画像のMSEは各場面の `--env-nee` 2048 spp・別シードの参照画像に対する線形RGB平均で、参照にも残差があります。GPUやMitsubaの高サンプル画像を基準にした比較ではありません。時間は描画部分の中央値で、シーン読込・CDF準備を含みません。

| 環境 | 従来 spp | 重点 spp | 従来 / 重点 描画 ms | 従来 / 重点 MSE | 従来 / 重点 影レイ数 |
|---|---:|---:|---:|---:|---:|
| 明るい小領域 | 36 | 16 | 30.622 / 24.387 | 1.9881 / 0.4570 | 0 / 35,390 |
| 明るい小領域・同一spp | 16 | 16 | 13.012 / 24.655 | 4.5740 / 0.4570 | 0 / 35,390 |
| 一様 | 32 | 16 | 24.459 / 20.959 | 0.0003295 / 0.0027803 | 0 / 19,307 |

小領域では、各中央値の比較でMSEが約77.0%減り、描画時間は約20.4%短かったものの、各シードの時間には逆転もあります。36→16 sppは一次レイ 82,944→36,864 本で55.6%減る一方、重点側に影レイが増えます。同一sppでは重点側の描画は約1.89倍です。一様環境では重点側のMSEが約8.44倍となり、常に有利ではありません。5シードの予備結果であり、等時間を厳密に揃えた評価や他シーンへの一般化はできません。

重点側のCDF準備中央値は上から約0.073、0.093、0.091 ms、保持配列は各32,768バイトでした。これは入力RGB変換を含む準備時間と2配列の計算値で、ピークメモリではありません。再現は `python tools/bench_environment_nee.py`（`--sky uniform` 等で条件を切り替え）。[各シードの結果](measurements/renderer-performance/environment-nee.json)。

既定の無効時は別にコンパイルした経路へ分岐します。64×64、4 spp、5シード×常駐5回、論理CPU 4固定の確認では、旧・新のPFMはgrid/mesh全組で一致し、シード別短縮率の中央値はgrid −0.20%、mesh +5.45%でした。ばらつきがあり、どちらも一般的な高速化率や同速の保証ではありません。[データ](measurements/renderer-performance/default-specialized.json)。Windows Release実行ファイルは旧611,328→新636,928バイトで、機能追加に伴う差を含みます。

一様環境・拡散面の1画素は解析値0.8とMitsuba 3.9.1の結果をそれぞれ0.025以内で照合しました。輝点環境や遮蔽のMitsuba画像比較、実際のピークメモリは未実施です。GPU性能は上記の小規模なLight Mix予備測定に限ります。

`ctest --test-dir build -R '^environment_distribution$' --output-on-failure` で独立テストを実行できます。黒画像、極、不正値、ランダム方向でのPDF積分と逆PDFの平均を検査します。モンテカルロ検査は分布の基本特性の確認であり、描画結果の正しさを保証するものではありません。

## DXRの環境画像バイリニア参照

方向から得る緯度経度 `u,v` は `[0,1]`。`p=(uW,vH)-0.5` とすると、横基底は `[-1,W-1]`、縦基底は `[-1,H-1]`。横は `u=0` と `u=1` の両方で左右端をつなぐため、x0の負値を `W-1` に直し、x1だけ `W` 到達を0へ戻せる。縦は極でのみ端を複製するので、y0は下限だけ、y1は上限だけ制限すれば従来のclampと同じ添字になる。幅・高さ1でも条件は保たれる。

`shaders/pathtrace.hlsl` でこの添字範囲を使い、横3回の整数剰余を条件式に、縦の両側clampを片側ずつのmax/minへ置き換えた。上下行が同じなら2回のLoadを省く分岐も試したが、1行の地図でも一貫した時間短縮がなく分岐を外した。RTX 4070 Ti、64×64、32 spp、depth 3、64×32の非対称HDR環境、resident 7、5 seed。baselineと分岐なし変更後のPFMは2 runとも全seed byte一致し、`tests/dxr_environment_nee_reference.py` も通過した。

| 64×32環境 run | baseline dispatch中央値 | 条件変更後中央値 |
|---|---:|---:|
| 1 | 0.107520 ms | 0.103424 ms |
| 2 | 0.102400 ms | 0.103424 ms |

1行と1×1の地図でも、baselineと条件変更後のPFMは全seedで一致した。1行画像では環境参照ごとに上下行が同じになり分岐候補を試せるが、旧版の中央値は0.091136 / 0.100352 ms、分岐あり0.100352 / 0.100352 ms、分岐なし0.100352 ms。1×1の地図ではbaselineと変更後がともに約0.097280 msだった。短いdispatchの揺れに埋もれ、一貫した高速化は確認できなかった。極の重複Loadをなくす枝は採用しない。残した条件式も性能改善を実証しておらず、DXIL命令列を確認するまで速度主張をしない。

## 固定時間での比較計画（未実施）

同じCPU・ビルド・ワーカー数・画像サイズで、均一環境、局所的に明るいHDR環境、遮蔽が強い屋内の3シーンを用意します。従来方式と `--env-nee` を同じ時間予算で比較し、パイロットから各方式のSPPを決めます。画像書き出しと分布構築を含むwall時間を記録し、構築だけの費用も別に測ります。独立seedを複数用い、十分高SPPの参照画像に対する線形RGBのMSE、平均輝度、影レイ数、CDFメモリを示します。Mitsubaの参照画像はカメラ・環境の回転・色空間・材質を揃えて別途検証します。小さな輝点の分散、環境が均一なときの追加費用、狭い開口と遮蔽、各手法のサンプル数による偏りに注意し、運用上の高速化は実測できるまで主張しません。
