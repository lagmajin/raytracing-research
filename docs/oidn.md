# OIDN の CPU ノイズ除去（#24）

[Open Image Denoise v2.5.1](https://github.com/RenderKit/oidn/releases/tag/v2.5.1)
の Windows x64 配布物を SHA-256 で固定。Apache-2.0。CPU の RT フィルタを使用した。
色のみの試験では HDR 線形 RGB を入力し、補助画像は与えない。

## 色のみ

Core i5-13600KF、14スレッド、affinity 無効、128²、深度6、4/16/64 spp、各4 seed。
Cornell、36灯、単一散乱 GGX の3場面。カメラと経路は Sobol、光源抽選は power。
Mitsuba 3.9.1 scalar_rgb の独立2048 spp参照2枚を使用した。
補正 MSE は画素成分ごとの `(画像−参照A)(画像−参照B)` の平均。参照ノイズが独立なら平均として参照ノイズ床を除ける。
エッジ指標は参照平均の隣接差が上位10%の画素。参照からマスクを選ぶため、その指標には選択の影響が残る。
各表値は4 seedの中央値。[全測定](measurements/oidn-color/)。

|場面|spp|raw 補正MSE|両側フィルタ|OIDN 色のみ|
|---|---:|---:|---:|---:|
|Cornell|4|.008054|.006682|.014457|
|Cornell|16|.001208|.000853|.008845|
|Cornell|64|.000123|.000113|.001005|
|36灯|4|.039642|.035144|.070512|
|36灯|16|.003944|.002955|.025980|
|36灯|64|.000464|.000398|.012869|
|GGX|4|.014992|.012744|.014717|
|GGX|16|.002728|.001564|.008277|
|GGX|64|.000419|.000182|.001798|

両側フィルタは既存実験の5×5 NumPy 実装、色幅 .25。OIDN 色のみは GGX 4 spp でわずかに改善したが、
同条件の両側フィルタより悪く、全9条件でエッジ補正MSEが raw より悪化した。
64 spp・seed 751 の診断では、参照RGB最大値が2を超える画素が OIDN 誤差の約96〜97%を占めた。
発光面の高輝度境界の誤差が大きい。補助画像なしの結果を OIDN 全体の画質とはみなさない。

OIDN は CPU デバイス作成、フィルタ作成・commit、初回実行を別計測。常駐はさらに3回実行。
各条件の初回3段階の和の中央値は約14〜25 ms、常駐実行は約5〜9 ms。
プローブのピーク作業セットは約23 MB。DLL読込、ファイル I/O は段階時間に含まない。
raw 描画は常駐3回の中央値。実装言語の異なる NumPy フィルタ時間を OIDN の性能比較には使わない。
同一 spp の画質比較であり、同一目標画質の速度向上は示していない。

## 第一交差の補助画像

各画素に8×8の層化カメラレイを追加し、第一交差の材質色とカメラ向きのワールド法線を平均した。
発光面と miss のアルベドは0。鏡面・屈折後の面は表さず、材質色も非拡散面では近似。
法線は再正規化せず、境界の被覆率を残す。ガイドは画像のサンプルと独立。
同じ beauty 画像に対して OIDN の `cleanAux` を無効／有効で比較した。
[全測定](measurements/oidn-color/)。

|場面|spp|補助あり・cleanAux=false|補助あり・cleanAux=true|
|---|---:|---:|---:|
|Cornell|4|.022601|.034091|
|Cornell|16|.011343|.010746|
|Cornell|64|.000685|.000448|
|36灯|4|.099640|.056976|
|36灯|16|.030794|.018604|
|36灯|64|.009369|.007212|
|GGX|4|.021483|.033896|
|GGX|16|.012284|.011741|
|GGX|64|.000998|.000663|

値は補正 MSE。いずれも raw より悪く、第一交差ガイドだけでは高輝度境界の問題を解消しなかった。
ガイド生成プロセスの実測は約157〜327 ms。起動、シーン構築、64レイ/画素、出力 I/O を含む。
補助あり OIDN の常駐実行中央値は場面別に約10〜12 ms。

## 再現

Windows x64 Visual Studio 開発者プロンプトで Release の `rt_render` を用意し、実行する。

```powershell
./tools/get_oidn.ps1
cl /nologo /O2 /std:c++17 /EHsc /Iout/oidn251/oidn-2.5.1.x64.windows/include tools/oidn_probe.cpp /Fo:out/oidn_probe.obj /Fe:out/oidn_probe.exe /link /LIBPATH:out/oidn251/oidn-2.5.1.x64.windows/lib OpenImageDenoise.lib Psapi.lib
cmake --build build --config Release --target oidn_guides
./.venv/Scripts/python.exe tools/bench_oidn.py
./.venv/Scripts/python.exe tools/bench_oidn_guides.py
```

参照のみは `--refs-only`、場面限定は `--scene cornell` 等。参照と画像は `out/oidn` に保存する。
`oidn_guides` の場所が `build/oidn_guides.exe` と異なる場合は環境変数 `OIDN_GUIDES_EXE` を指定する。

## 直接発光を保持する実験

同じカメラ標本で第一交差の直接発光を再計算し、beauty から引いて残差を
OIDN に入力し、出力に発光を戻した。表は 4 seed の補正 MSE 中央値。
発光分離は表面のみ対応。間接光や反射内の発光は残差に含む。

|場面|spp|raw|残差のみ OIDN|残差＋ガイド OIDN|
|---|---:|---:|---:|---:|
|Cornell|4|.008054|.006614|.006584|
|Cornell|16|.001208|.000847|.000830|
|Cornell|64|.0001227|.0000852|.0000826|
|36灯|4|.039642|.033062|.032968|
|36灯|16|.003944|.002828|.002779|
|36灯|64|.0004643|.0003079|.0002901|
|GGX|4|.014992|.006781|.006774|
|GGX|16|.002728|.000914|.000905|
|GGX|64|.0004192|.0001043|.0000991|

同じ spp では改善したが、発光再計算とガイド生成の時間も必要。
実装は独立プロセスであり、発光の再トレースを含む。製品実装での統合時には
既存の交差結果から同時に出力できる可能性がある。画質は非線形処理のため
不偏性を保証しない。[測定値](measurements/oidn-color/) に各 seed の時間と誤差を記録。

```powershell
cmake --build build --config Release --target oidn_emission
./.venv/Scripts/python.exe tools/bench_oidn_emission.py
```

実行ファイルが `build` 以外にある場合は `OIDN_EMISSION_EXE` と
`OIDN_GUIDES_EXE` を指定する。先に通常の OIDN ベンチを実行する。

## 対応 seed による差の分析

`tools/analyze_oidn_pairs.py` は同じ seed の補正 MSE の差を集計する。
4 seed の経験分布から復元抽出した全256通りで平均差の区間を求める。
少数 seed と共通参照に依存する記述的な区間であり、厳密な信頼保証ではない。
[集計](measurements/oidn-color/paired-analysis.json)では残差 OIDN は全9条件で
4/4 seed 改善し、平均補正 MSE は16.5〜75.0%低下した。
ガイドの追加改善は平均0.1〜5.8%で、常駐 OIDN は色のみ約5.5〜8.8 ms、
ガイドあり約14.9〜17.8 ms。ガイド生成費用は別途必要。
独立 seed と総時間での評価が必要なため、既定設定には採用しない。

## 材質色による残差の正規化

第一交差アルベドの各成分で残差を割り、色のみ OIDN を適用後に掛け戻した。
ゼロ除算を防ぐ下限を .1 または .3 とした。アルベドは8×8ガイドの平均なので、
境界や非拡散面では真の因子分解ではない。4 seed の補正 MSE 中央値：

|場面|spp|分離のみ|下限 .1|下限 .3|
|---|---:|---:|---:|---:|
|Cornell|16|.0008473|.0008407|.0008435|
|Cornell|64|.0000852|.0000842|.0000847|
|36灯|16|.0028280|.0027903|.0028127|
|36灯|64|.0003079|.0002872|.0003042|
|GGX|16|.0009135|.0009067|.0009100|
|GGX|64|.0001043|.0001016|.0001032|

下限 .1 で中央値は約0.7〜6.7%改善したが、ガイド生成が必要。
他のベンチと同時実行したため、この実験の時間は速度比較に使わない。
同時交差でアルベドを得られる場合と、鏡面や材質境界での誤差は今後検証する。
再現: `./.venv/Scripts/python.exe tools/bench_oidn_demod.py`。
[測定値](measurements/oidn-color/)に各 seed と設定を記録。

## 生画像との混合

発光分離後の OIDN 出力を D、生画像を X とし、X+α(D−X) を検討した。
補正 MSE は α の二次式になる。線形係数は mean((D−X)(2X−A−B))、
二次係数は mean((D−X)²)。4 seed の平均係数から得た最適 α は
Cornell 0.932〜0.987、36灯 0.891〜1.004、GGX 1.000〜1.006。
α=.5 の平均補正 MSE は α=1 に比べ 5〜75%大きかった。
参照を使った事後最適化であり、未知の場面に対する保証はない。
固定混合を既定設定には採用しない。
[測定](measurements/oidn-color/)、再現: `./.venv/Scripts/python.exe tools/bench_oidn_blend.py`。
## Integrated emission AOV の end-to-end 比較

`tools/bench_oidn_integrated.py` は独立再トレースと統合 AOV の双方で、
描画、発光取得、残差ファイル入出力、CPU OIDN、発光の加算までを計測する。
各組で実行順を交互にし、同じ seed の beauty、発光、最終画像を比較した。
すべての最大絶対差は 0 だった。

Windows x64 Release、128×128、深度6、camera/path Sobol、power light sampling、
SAH/AVX2/compact8/near-auto、描画1 worker、OIDN 2.5.1 CPU 14 threads、
色のみ HDR。各条件3 seed（1701、1719、1733）。
OIDN probe は初回と常駐1回の計2回実行するため、プロセス時間には両方を含む。
ガイド生成は使用しない。CPU を他のベンチと共有したため、時間は参考値とする。
描画プロセスの開始と終了、ファイル書き出しも含む総時間の中央値を示す。

|場面|spp|再トレース ms|統合 ms|対応比中央値|
|---|---:|---:|---:|---:|
|Cornell|16|665.9|584.9|1.163|
|Cornell|64|2459.7|2201.9|1.117|
|36灯|16|567.4|432.9|1.393|
|36灯|64|2254.4|1632.6|1.419|
|GGX|16|768.2|651.2|1.275|
|GGX|64|2055.9|1905.0|1.079|

対応比は各 seed の再トレース総時間を統合総時間で割った値の中央値。
測定条件下では再トレースを省いた統合版の中央値が短かった。
個々の試行には逆転もあり、CPU 競合のない環境での再測定が必要。
[生データ](measurements/oidn-color/integrated-aov.json) に区間別時間を含む。

```powershell
./.venv/Scripts/python.exe tools/bench_oidn_integrated.py
```

実行ファイルや OIDN の配置が異なる場合は `--renderer`、`--emission`、
`--probe`、`--oidn-bin` を指定する。
