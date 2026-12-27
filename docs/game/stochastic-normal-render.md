# Issue #58: 法線を選んでから材質を評価する

## 実装と参照

CPU `rt_render` と DXR inline `rt_dxr` に、実験オプション `--stochastic-normal` を追加した。既存のnormal mapの双線形footprintから重みに従い1 texelを選び、その法線を復号・正規化してBRDFとレイを評価する。これまでの法線値を先に補間して正規化する方式とは、非線形のため期待値が一致しなくてよい。乱数2個とノイズが加わり、物理的な面の変位や任意の異方性footprintを再現するものではない。

CPUは通常のRGB表面パスに限定する。DXRでは `--no-stats --static-no-stats` が必要で、画像normal mapと通常のinline surface shaderが対象。現行DXRのnormal mapはquad/triangleへ適用し、球のnormal mapはこの経路では適用しない。色と法線は `--stochastic-albedo --stochastic-normal` で併用できる。Sobolなど未検証の高度なサンプリング、媒体、スペクトル、履歴系との組み合わせも拒否する。DXRとCPUの乱数・ハードウェア補間精度は同一ではない。デフォルトは従来方式のまま。

`tests/stochastic_normal.py` は、UV変化が極小の1画素GGXシーンで、2×2の4法線をそれぞれ1×1固定normal mapにして高sppで4回描き、画像を1/4ずつ平均した参照と確率的方式を比べる。CPUとDXRの両方で一致許容を確認し、先に平均した法線の結果とは差があることも検査する。参照は有限標本であり、使用する既存の法線長に基づく粗さ補正を各評価で含む。CPU `tests/stochastic_albedo.cpp` は負UV・wrapを含む離散的なencoded値の期待値を別途検査する。

## 実画像の固定時間に近い比較

`experiments/game/benchmark_stochastic_normal.py` は64×64、GGX alpha 0.3、面光源・弱い環境光、2 bounce、1つの2×2法線mapを使う。UV scale `1e-9` とoffset `(0.5,0.5)` により画素全体のfootprintをほぼ同じ4点・各1/4にし、4個の1×1法線mapをそれぞれ1024 sppで描いて平均する。さらに異なるseedでその4枚をもう一組描き、2組平均を参照にする。参照2組間MSEはCPU `1.04e-7`、DXR `1.02e-7`。有限参照の誤差は残り、報告するMSEから差し引かない。この人工的な一定footprintは一般の実素材ではない。

Windows、Intel Core i7-13700KF、RTX 4070 Ti、driver 32.0.16.2147、5 seed。比較順はseedごとに入れ替え、両方式の通常パスを使用した。GPUはresident dispatchを5回測り、各seedの中央値からさらに5 seed中央値を取る。初期PSO・AS構築・CPU起動・待機はdispatch時間には含まれず、実験JSONに別途記録する。短時間で他処理の影響もあり、同一時間は近似である。

| backend / 方法 | spp | 参照に対するMSE中央値 | 平均符号誤差中央値 | 描画時間中央値 |
|---|---:|---:|---:|---:|
| CPU 先に法線補間 | 128 | 2.9672e-4 | +0.01061 | 218.65 ms |
| CPU 法線を確率選択 | 126 | 3.1429e-6 | -0.0000048 | 224.42 ms |
| DXR 先に法線補間 | 128 | 2.9698e-4 | +0.01062 | 0.603 ms |
| DXR 法線を確率選択 | 106 | 3.7667e-6 | +0.0000167 | 0.610 ms |

この目標と条件では、DXRのMSEは約98.7%小さく、resident dispatch中央値は約1.2%長い。異なるseedで得た有限参照、固定テクスチャの極端な例、5試行、他処理の影響を含むため一般的な画質改善・高速化とは言えない。補間方式は少ないノイズで**別の値**に収束し、確率方式は目標に対して標本ノイズが残る。単純な分散だけではなく偏りと時間を含めて評価する必要がある。

CPUとDXRの別々の4法線参照（各法線1024 spp、同seed群）を画素比較したMSEは `9.46e-8`、最大絶対差 `0.00094`。これは両参照にも独立の標本ノイズを含む。Mitsuba、異方性、mip法線、圧縮、実素材、時間ちらつき、動的シーン、デノイズ、GPU帯域・占有率、実測を伴う固定時間到達曲線は未検証。最終品質・通常経路としての採用は保留する。

再現例:

```powershell
python experiments/game/benchmark_stochastic_normal.py --backend cpu --out out/game/stochastic-normal-cpu-match --width 64 --spp 128 --sampled-spp 126 --reference-spp 1024
python experiments/game/benchmark_stochastic_normal.py --backend dxr --out out/game/stochastic-normal-dxr-match --width 64 --spp 128 --sampled-spp 106 --reference-spp 1024
```

## 色と法線の相関付き確率サンプル

`--stochastic-albedo --stochastic-normal` の併用をCPUとDXRで許可した。両方のテクスチャが同じ面で参照される場合、色側のmip選択用に一様乱数を1個、色・法線両方のtexel位置に共通の一様乱数を2個使う。個々のテクスチャではx/yの周辺乱数が独立一様なので、それぞれのbilinear footprintからのtexel選択確率を保つ。別々に引く5個から3個に減るが、2つのtexel選択間には相関を作る。両方を使う非線形BRDFでは、その相関が画像分散を増減し得るため、乱数呼出し数だけから画質改善を結論しない。

色mapの該当条件と有効なnormal map面で共有する。どちらか一方しか使わない面は従来の独立経路を使う。mipレベルは色mapのみで抽選し、normal mapはbase level固定という既存挙動を維持する。実素材での品質・時間測定は未実施であり、既定設定にはしない。

### 共有選択の限定ベンチマーク

`experiments/game/benchmark_stochastic_texture_pair.py` で、色4点と法線4点を同じ2×2 footprintに置き、対応する4組の固定材質をそれぞれ描いた平均を目標にした。32×32、64 spp、depth 2、5 seed。参照は各組512 sppを2組独立に作って平均した。Intel Core i7-13700KF、単一CPU worker、NVIDIA RTX 4070 Ti（DXR resident 5回）で実施。CPU/DXRの有限参照組間MSEはそれぞれ `6.03e-8` / `5.58e-8`。

| backend | 方式 | MSE中央値 | 描画時間中央値 | shared / filtered時間比、paired bootstrap 95% |
|---|---|---:|---:|---:|
| CPU | filtered | `5.575e-5` | 45.26 ms | — |
| CPU | shared stochastic | `2.425e-6` | 39.69 ms | 0.906 `[0.835, 0.987]` |
| DXR | filtered | `5.574e-5` | 0.300 ms | — |
| DXR | shared stochastic | `2.379e-6` | 0.967 ms | 3.229 `[3.210, 3.244]` |

5 seedのpaired MSE比平均はCPU `0.0440`、DXR `0.0432`（双方約95.7%減）。CPU時間比のbootstrap区間は1未満だったが、5 seed・32×32の小規模であり実素材への一般化はしない。DXRはMSEが下がった一方、GPU dispatchが約3.23倍になった。GPUの時間比区間も1を大きく上回り、この実験では乱数呼出しを40%減らすだけでは高価な確率テクスチャ経路のコストを相殺できなかった。ハードウェアの `SampleLevel` とtexel `Load` を含む処理全体の差であり、原因ごとの命令コスト分解はしていない。既定化せず、GPUでは速度目的に使わない。

再現例:

```powershell
python experiments/game/benchmark_stochastic_texture_pair.py --backend cpu --out out/game/stochastic-texture-pair-cpu --width 32 --spp 64 --reference-spp 512 --seeds 1709 1877 2027 2357 2593
python experiments/game/benchmark_stochastic_texture_pair.py --backend dxr --out out/game/stochastic-texture-pair-dxr --width 32 --spp 64 --reference-spp 512 --resident 5 --seeds 1709 1877 2027 2357 2593
```

### DXRのテクスチャ添字wrap

`frac(uv) * size - 0.5` の `floor` は各軸で `-1` から `size-1`、bilinear texel選択後は `-1` から `size` の整数だけを作る。この範囲なら、負なら `+size`、size以上なら `-size` の1回の条件補正で周期wrapできる。両端を含むため1×1テクスチャも正しく0へ戻る。一般の整数には使えず、この添字範囲が前提。

RTX 4070 Ti、32×32、64 spp、depth 2、resident 5、同じ5 seedで旧剰余wrapと条件補正を比較した。filtered/shared両方のPFMは全seedでbyte一致した。

初回の別プロセス比較では旧wrap shared が0.991 ms、新wrapが0.379 msだったが、反復で再現しなかった。各版を同じ5 seedで2回ずつ測ったshared中央値は、旧wrap 0.396/0.395 ms、新wrap 0.395/0.396 ms。64×64では0.401/0.404 ms、128×128では0.457/0.459 msだった（各版・各解像度1回）。32×32反復のfiltered中央値も両版0.313 msで、各測定のshared/filtered比は約1.26。PFMは全seedで一致した。

従って条件補正は数学的にwrapを保ち、この小さなGPU測定では目立つ速度差を示さなかった。初回の61.8%短縮は再現せず、以前の約3.23倍というshared/filtered時間比も同条件の反復では再現しなかった。短いGPU時間の揺らぎが大きく、wrap演算を主因とする根拠にはならない。DXIL命令列や実メモリ帯域は未調査で、解像度別の複数反復も不足している。
