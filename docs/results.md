# 実験記録

## 実行環境

Windows 11、Core i7-13700KF、RTX 4070 Ti 12 GB、ドライバー 610.88。
Clang 22.1.3、Release、CMake 4.4.4、Python 3.12.14、Mitsuba 3.9.1、NumPy 2.5.5。
CPU 版は単一スレッド。GPU クロックと他プロセスの負荷は固定していない。
GPU 時間は DXR compute dispatch のみで、AS 構築、転送、読み戻しを含まない。
生の画像と JSON は `out/` に生成する。以下はこの環境で得た値。

## 参照画像

```powershell
.\.venv\Scripts\python.exe tools/validate.py --dxr --out out/validation_final
.\.venv\Scripts\python.exe tools/preview.py out/validation_final/cornell_dxr.pfm out/validation_final/cornell_ref.pfm --output out/cornell_compare.png --diff-scale 5
```

64×64、独自版 256 spp、Mitsuba scalar_rgb 1024 spp、深度 8。
相対 RMSE は全 RGB 成分の RMSE を参照画像の RMS で割った値。

| シーン | CPU | DXR |
|---|---:|---:|
| 拡散 Cornell 型 | 0.0260 | 0.0286 |
| 鏡面・屈折 | 0.0290 | 0.0335 |
| 三角形 | 0.0328 | 0.0324 |
| 均質媒質 | 0.0733 | 未対応 |

参照にもモンテカルロ雑音がある。単一シードの差は物理モデルの誤差だけを表さない。
媒質境界が室内の面を横切る初期設定では、透明に近い媒質でも比較差が生じた。
現在の霧シーンでは境界を室内全体の外側に置いた。境界と面が交差する設定の差は原因を確定しておらず、参照の回帰試験が必要。
256×256 の比較画像も生成した。DXR 512 spp と Mitsuba 1024 spp、深度 8 の線形相対 RMSE は 0.00966。
比較 PNG は左から DXR、Mitsuba、線形絶対差の 5 倍を表示する。画像生成の例を以下に示す。

```powershell
.\build\rt_dxr.exe scenes/cornell_256.rt out/cornell_256_dxr.pfm 512 42 8
.\.venv\Scripts\python.exe tools/reference.py render scenes/cornell_256.rt out/cornell_256_ref.pfm --spp 1024 --depth 8 --seed 19
.\.venv\Scripts\python.exe tools/reference.py compare out/cornell_256_dxr.pfm out/cornell_256_ref.pfm
.\.venv\Scripts\python.exe tools/preview.py out/cornell_256_dxr.pfm out/cornell_256_ref.pfm --output out/cornell_256_compare.png --diff-scale 5
```

CPU のレイ原点オフセットは固定スケールの経験値を含み、微小形状や大きな座標で厳密な交差保証はない。

## 影レイと Wave 集約

```powershell
.\.venv\Scripts\python.exe tools/benchmark.py --backend dxr --spp 512 --repeats 7 --reference-spp 4096 --out out/bench_dxr --match-budgets
```

Cornell 型、64×64、深度 8、参照 4096 spp。7 シード、実行順を入れ替えた中央値。
影レイ数は最初のシードの値。統計集計を含む。

| 方式 | 影レイ | dispatch ms | 相対 RMSE |
|---|---:|---:|---:|
| 寄与ゼロも調べる | 8,231,098 | 17.58 | 0.01983 |
| ゼロ寄与を省略 | 6,147,448 | 15.32 | 0.01983 |
| 上界 0.01 以下も省略 | 5,031,276 | 15.32 | 0.01985 |
| 上界 0.1 以下も省略 | 2,183,087 | 13.67 | 0.03448 |
| Wave 統計集約 | 6,147,448 | 15.21 | 0.01983 |
| 統計なし | 未集計 | 15.39 | 0.01983 |

ゼロ寄与の省略で影レイは約 25.3% 減り、今回の dispatch 中央値は約 12.9% 短縮。
同じ乱数で比較したゼロ省略と全検査の画像差は 0。
上界 0.01 の追加省略ではレイ数が減っても時間短縮は確認できない。
上界 0.1 の同一時間付近の試行は 580 spp、15.86 ms、相対 RMSE 0.0327。
基準目標 0.01983 への画質調整は 3775 spp、94.88 ms でも 0.0298 で未達だった。
画素差は記録した省略上界以内か自動検査する。有限精度の上界は厳密な区間保証を持たない。
Wave 集約は統計の atomic をまとめる実験で、レイの並べ替えや SER の測定は未実施。

## BVH

```powershell
.\.venv\Scripts\python.exe tools/make_grid.py out/grid.rt --side 20
.\.venv\Scripts\python.exe tools/bvh_benchmark.py out/grid.rt --repeats 5 --out out/bvh_final
```

400 球と 2 面、64×64、32 spp、深度 6。5 シードの CPU 描画時間中央値。
有効バイト数はノード配列と量子化範囲の容量で、形状・索引・構築用一時領域を除く。

| 方式 | 有効バイト | 描画 ms | 形状検査数 |
|---|---:|---:|---:|
| 通常 BVH | 16,320 | 160.47 | 2,977,024 |
| 16 bit 量子化 | 7,188 | 302.43 | 2,977,422 |
| 全探索 | 16,320 | 535.72 | 147,807,389 |

各シードで画像を照合。量子化は有効容量を約 56.0% 減らした。復元計算の負担が大きく、今回の CPU では遅い。
全探索行の容量は比較実装が構築した BVH を含む。全探索に BVH が必要という意味はない。
実装は各訪問時に倍精度で復元する。GPU のドライバー内部 BVH には適用していない。

## 数値実験

```powershell
.\.venv\Scripts\python.exe tools/numerical_experiments.py --output out/numerical.json
.\.venv\Scripts\python.exe tools/temporal_experiment.py --out out/temporal.json
.\.venv\Scripts\python.exe tools/gaussian_quadrature.py --output out/gaussian_quadrature.json
```

- 制御変量は 16×16 の中点格子と 1024 サンプルを使う。格子構築を含む 1280 回の関数評価と一様法を比較した。
  200 試行の MSE 比は滑らかな場で 0.0169、可視性の段差を含む場で 0.0236。実光輸送の速度は測っていない。
- 低ランク SVD のランク 1 は滑らかな分離可能関数で相対 Frobenius 誤差 5.49e-16、段差ありで 0.0936。
  全行列を作ってから分解するため、関数評価回数の削減は実証していない。
- 対称変数の同一 2048 評価での分散比は exp に対し 0.0314、cos に対し 2.029。200 試行。
- FP16 入力の交互和の例では、倍精度基準が約 1000、FP16 入力を FP32 または FP64 で加算しても 0。
  入力変換の誤差が支配的で、加算精度だけを上げても戻らない。
- 合成時系列は 64×64、12 フレーム、2 画素移動、雑音標準偏差 0.2、100 試行。
  最終フレームの MSE は新規 0.04006、無補償履歴 0.01161、再投影のみ 0.00889、遮蔽判定付き 0.00412。
  移動と可視性は既知。推定に必要な実シーンの処理費用は含まない。
- 標準正規分布で $e^{-0.7X}$ を積分した場合、16 点の Gauss–Hermite 則の相対誤差は約 $1.7\times10^{-16}$。
  $X>0.35$ の可視性段差を掛けると同じ 16 点で 0.609、128 点でも 0.113 だった。
  既知の境界で領域を分け、分位点変換後に 16 点の Gauss–Legendre 則を使うと $6.62\times10^{-5}$。
  これは解析値と比較した 1 次元の数値実験で、レンダリング時間や一般の可視性への効果は測っていない。
