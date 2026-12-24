
# path Sobol の AVX2 8標本評価

既存 pathSobol の整数演算を8レーンで実行し、28次元、256標本、128画素を生成した。
固定した画素キーと次元で8連続の標本番号を処理する。全917,504値を
スカラー実装と照合し、完全一致を確認した。

Windows x64、Core i5-13600KF、MSVC Release /O2 /arch:AVX2。
9組を交互順で実行した中央値は scalar 6.849 ms、AVX2 2.156 ms、
対応比の中央値は3.18倍。配列への書き込みを含む。
[測定](measurements/sobol-packet.json)。

全次元を使う理想的な連続バッチの測定である。実際の経路では分岐により
必要な次元が異なり、未使用標本の生成やキャッシュ管理が追加される。
レンダラー全体の高速化はこの値からは判断できない。AVX2 対応 x64 が必要。

Visual Studio x64 開発者 PowerShell で再現する。

~~~powershell
cl /nologo /O2 /arch:AVX2 /std:c++17 /EHsc /Iinclude tools/sobol_packet_probe.cpp /Fo:out/sobol_packet_probe.obj /Fe:out/sobol_packet_probe.exe
./out/sobol_packet_probe.exe
~~~

## prefix 木の再利用

8段の scramble prefix を同じ key・次元で再利用する方法も測定した。
必要な節だけ構築する遅延木と全512節を構築する木を比較した。
Gray code の次の標本は trailing-zero の位置の方向数だけ XOR して更新する。
全出力はスカラー版と一致した。

|標本/次元|直接 ms|遅延木 ms|全木 ms|
|---:|---:|---:|---:|
|8|.206|.334|1.698|
|16|.408|.597|1.724|
|32|.814|1.030|1.837|
|64|1.690|1.720|2.027|
|128|3.313|2.823|2.438|
|256|6.717|4.361|3.215|

同条件の128画素・28次元、7回の順序交替の中央値。木の初期化を含む。
[全測定](measurements/sobol-tree.json)。多数標本でスカラー直接法を上回るが、
AVX2 の全256標本生成 2.156 ms より全木は遅かった。
少数標本では木の準備費が上回り、既定への採用は見送る。

~~~powershell
cl /nologo /O2 /std:c++17 /EHsc /Iinclude tools/sobol_tree_probe.cpp /Fo:out/sobol_tree_probe.obj /Fe:out/sobol_tree_probe.exe
./out/sobol_tree_probe.exe
~~~

## 8 標本境界での Gray code の分解

first が 8 の倍数なら Gray(first + lane) = Gray(first) XOR Gray(lane)。
下位 3 ビットの方向数の XOR を 28 × 8 の表に前計算し、上位の寄与を
全レーンに XOR する。実装は AVX2 対応確認後に表を遅延初期化する。
スクランブルは従来と同じ。全出力をスカラー版と照合して一致した。

Windows x64、MSVC /O2 /arch:AVX2、1024 画素 × 28 次元、7 回交替。
時間は各方式の中央値 ms。外部負荷を固定していないため短い試行は変動する。

|標本数|scalar|従来 AVX2|表のみ|実装|
|---:|---:|---:|---:|---:|
|8|1.688|.568|.565|.594|
|32|10.012|2.665|2.063|2.249|
|64|18.450|6.099|5.399|4.910|
|256|73.753|21.349|18.492|20.150|

実装の効果は標本数と実行負荷に依存する。これは生成カーネルの測定であり、
旧版 (37e6962) と同じ条件の renderer を別ビルドし、Cornell / rough / many_lights、
1 / 8 / 64 spp、1 / 4 worker を5組交互に測った。PFM は全18条件で byte 一致。
中央値比 (新 / 旧) の範囲は 0.959〜1.138 で、scene / worker によって改善と悪化が
混在した。レンダラー全体の安定した高速化は確認できない。[全試行](measurements/sobol-tuned.json)。

~~~powershell
cl /nologo /O2 /arch:AVX2 /std:c++17 /EHsc /Iinclude tools/sobol_packet_tuned_probe.cpp src/sobol_packet.cpp /Fo:out/ /Fe:out/sobol_packet_tuned_probe.exe
./out/sobol_packet_tuned_probe.exe
~~~
