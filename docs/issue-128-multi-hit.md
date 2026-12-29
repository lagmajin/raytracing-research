# #128 順序付き交差点をまとめて取得する CPU 実験

[Gribble らの問題設定](https://jcgt.org/published/0003/01/01/)を元にした独自の小規模実装。Windows / i7-13700KF / MSVC Release、単一スレッド。BUILD_TESTING=ON で rt_multi_hit_probe をビルドし、引数に out/interiors/{kitchen,bathroom}/small.rt を一つ指定。各 320×180、画素中心から一本。透明な境界とみなして全形状を列挙する負荷試験で、実材質の透過描画ではない。

同じ二分 BVH で K=1 は最近交差で探索範囲を切り詰め、空になるまで再探索。K>1 は全候補から挿入順序を保って最小 K 件を残し、超過時のみ最後の (距離, ID) の直後から再探索する。同位置の別 ID は保持する。球は入口と出口を調べ、接線は一度だけ数える。二重の同径球を含む三球で容量 2 を跨ぐ同距離も確認した。共有辺の別 ID を単一媒質に統合する処理は含まない。

10 回交互順。単位は中央値 / P95 ms（線形補間）。探索、挿入整列、結果配列への書き出しと全件の厳密比較を含む。読み込みと構築は除外。生データは反復番号、K、根からの探索回数、ms。

|シーン|1|4|8|16|
|---|---:|---:|---:|---:|
|[Kitchen](measurements/kitchen-multi-hit.txt)|1712.24 / 1740.76|665.66 / 685.71|489.87 / 502.76|462.13 / 470.62|
|[Bathroom](measurements/bathroom-multi-hit.txt)|903.07 / 1168.36|398.31 / 472.08|342.28 / 415.17|336.64 / 393.64|

Kitchen 265537 件、Bathroom 192371 件の double 距離と ID が全方式で一致。探索回数はそれぞれ 323137→57724、249971→57684。反復版と共通の交差関数自体の誤差は検出できない。最近点だけで済む場合、屈折で方向が変わる場合には適用しない。GPU のソート・レジスタ費用、実透過画質、Junkshop、等時間比較は未検証。既定は変更しない。

## Vulkan 計算シェーダーによる再検証

同じカメラと二分木を使用。RTX 4070 Ti、621.47、Windows Release。HLSL→SPIR-V、64 スレッド、FP32、ソフトウェア探索。木を先行順に配置し、箱を外れたら部分木の終端に移動。箱を各軸で 2e-6 (1+|座標|) 広げる経験的対策で、厳密な包含保証はない。三角形と四辺形限定。各レイ専有の挿入整列で atomic なし。K 件超過時は同距離 ID を含めて再開。検証出力は最大64件で超過時は測定失敗。

同一常駐バッファで K=1 と各 K を交互順にペア実行。4 組のウォームアップ後 32 組の GPU timestamp 中央値 / P95 ms。[全測定値](measurements/vk-multi-hit.txt) に構築込みロード、変換、マップ先への CPU コピー時間とストレージバッファ要求バイト数を別記。各組でキュー完了を待ち、最終組だけ全交差列を読み出す。整列と結果保存込み。初期化と CPU 待ち、検証は表から除外。

|シーン|K|反復 K=1|まとめ取得|中央値比|
|---|---:|---:|---:|---:|
|kitchen|4|14.562 / 16.073|3.979 / 4.710|3.66×|
|kitchen|8|14.611 / 15.474|2.523 / 2.750|5.79×|
|kitchen|16|14.605 / 16.166|1.832 / 2.272|7.97×|
|bathroom|4|21.311 / 23.492|6.115 / 6.578|3.48×|
|bathroom|8|21.562 / 22.883|3.621 / 4.179|5.95×|
|bathroom|16|21.399 / 21.911|2.328 / 2.897|9.19×|

各 K で GPU 内の比較対象と距離ビット列・ID・件数が一致。Kitchen 265538 件（最大23）、Bathroom 192370 件（最大47）。CPU double 版から総数が +1、−1 ずれ、個別差分数は不明。GPU 間の一致は CPU 同等性を保証しない。全境界列挙の用途に限定し、通常描画には未採用。DXR、実透過画像、整列単独の計時は未検証。

BUILD_TESTING=ON、Vulkan SDK 導入済みで rt_vk_multi_hit を Release ビルド。リポジトリ直下で次を実行。

```powershell
foreach($k in 1,4,8,16){dxc -spirv -T cs_6_0 -E main "-DK=$k" experiments/renderer-performance/multi_hit.hlsl -Fo out/mh$k.spv;if($LASTEXITCODE){break}}
foreach($s in 'kitchen','bathroom'){foreach($k in 4,8,16){out/backlog-release/Release/rt_vk_multi_hit.exe out/interiors/$s/small.rt out/mh1.spv out/mh$k.spv >out/$s-gpu$k.txt;Get-Content out/$s-gpu$k.txt -Tail 1;if($LASTEXITCODE){exit 1}}}
```
