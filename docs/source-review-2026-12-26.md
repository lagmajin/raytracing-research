# 2026-12-26　所有リポジトリからレイトレーシングへ

## レイトレーシングの交差検査

[実装・測定・再現手順](core-bvh.md)に CPU の形状検査と DXR の入力削減をまとめた。[#15](https://github.com/lagmajin/raytracing-research/issues/15) の全探索照合と構築費、[#22](https://github.com/lagmajin/raytracing-research/issues/22) の SIMD の稼働量と実時間を区別した。開始時と各比較の区切りで更新順の Issue を確認した。

- rendering-research-sub1 の BVH 走査、葉の粒度、ビン SAH を手掛かりに、近い順で枝を落とす条件と、葉を細かくする費用を同じレイ列で測定。多分岐化で SIMD の組数だけを重視すると実時間が増える反例を得た。
- provable-skips の占有判定、境界、区間を狭める条件を参考に、BVH の箱を単精度で除外する前に原点の丸めを織り込んだ。境界で取りこぼす素朴な方法をテストに固定。範囲外で倍精度に戻す実装を検証した。
- DXR はドライバー内の木の分割を直接指定できないため、縮退した入力の削除、頂点共有、BLAS の構築方針を切り分けた。CPU の短縮率を GPU に転用しない。光源や材質の計算はこの比較の変更対象に含めなかった。

## 先行した分光輸送の比較

[Issue #32](https://github.com/lagmajin/raytracing-research/issues/32) の同じ白色点・相対照度の照明を比較した。優先順位は、演色差を再現すること、誤差と経路の乱数を分離すること、同じ誤差で必要な費用を測ること。実装と再現手順は[分光輸送の検証](spectral-transport.md)にまとめた。

## 参照元の判断

[固定した版](sources.json)までの差分を確認した。表のリンクは実験で参照したファイルの版を指す。参照先の測定値をこのシーンの性能に読み替えず、数式と比較法を自前の条件で検証した。

|参照先|前回 → 確認した版|今回の判断|
|---|---|---|
|provable-skips|972f333 → 3ab7a96|拡散反射の非負性から、波長を省いたXYZの絶対誤差を上から抑える方法を検査。個別の色票の上限を、異なる材質を繰り返す積の上限へ広げた。最大値を取ると保守的になるため既定値には使わない。|
|rendering-research-sub1|cbf5c07 → c7b78ae|発光成分ごとの標本配分と固定波長帯の配分を区別。整数に丸めた標本数の割合に合わせて累積光量の境界を動かす方法と、等確率層化を比較。既知の点を選ぶ決定的な求積とは別実験にした。成分ごとの最低本数を課す場合にも、総量の推定との違いを明示。|
|[wavelet-render-research](https://github.com/lagmajin/wavelet-render-research/tree/5eaba6044eae33b17aa210c0a6dc9ac91e54f59d)|70012eb → 5eaba60|試行的な少数サンプルで配分を選ぶ構成を検討。画像の高周波には色票の輪郭も含まれる。輪郭、発光面、色票内部を分けて調べ、空間フィルタは今回使わない。|
|[OzakiFluids](https://github.com/lagmajin/OzakiFluids/blob/af2d1deb042b565744e9385a4f94f7ad202588ab/OZAKI_SCHEME.md)|2b2e6b7 → af2d1de|長時間反復の誤差と個々の演算精度を区別する観点を採用。小規模な非負積の積分に行列積の多倍長化を直接適用する根拠はなく、CPU倍精度とDXR単精度で別々に照合。|
|[nuclear-transport-research](https://github.com/lagmajin/nuclear-transport-research/tree/cc555bf674d2123b8e970da19f1c638f33a9b5c5/experiments/181-replicated-seedbase-ci)|8d5e47c → cc555bf|独立反復と同じ乱数での比較を分けた。前者で参照画像の残留ノイズと時間のばらつき、後者でモデル差を調べる。5シードを稀な経路まで保証する信頼区間とは解釈しない。|
|[computational-finance-cg](https://github.com/lagmajin/computational-finance-cg/blob/f7141f1977eb174602c3da77641af045836bf99e/experiments/neyman_optimal_allocation.jl)|7abd279 → 79809dd|分散と評価費に基づく配分を、1評価の費用が等しい3発光成分で検証。真の分散を使う解、独立な予備測定を含む解、面積比配分を比較。|
|[led-research](https://github.com/lagmajin/led-research/tree/6cff4693781fbe2539d624b06a47a60593620df7/renderer)|新規 → b5363af|反射した材質の回数で分光積を共有する考え方を、既存のCPU・DXRの経路積分器へ導入。光源に到達する経路と直接照明の両方で利用。指向性、測定由来の光沢モデル、暗所視には別の前提があるため今回の拡散室から除外。実測分光 BRDF の角度依存は材質回数表をそのまま使えない反例として確認した。|

`provable-skips` と `nuclear-transport-research` の追跡先を現行の `main` に直した。LEDの測定値を読む補助スクリプトは公開データの形式を固定するため `led-research` の取得用コミットを別に指定してSHA-256を確認する。追跡版と取得版の間で使用CSVに変更がないことを確認した。公開されていない参照先のコード、測定値の転載は行っていない。

## 採用範囲

- 通常のRGB出力は維持。分光表と2条件の経路共有は明示的に選ぶ。面積光、波長に依存しない方向と可視性、固定した材質数・深さが前提。
- 既知材質向けの少数点求積は条件付き。未使用の狭帯域反射率に大きな誤差が出たため、一般の材質を自動で置き換えない。
- 画像品質の比較は色票内部の線形XYZで行う。GPUディスパッチ、起動と入出力を含むプロセス、表の作成、独立した波長積分の費用を分けた。
- 研究開始時と検証の区切りで作業先の更新順Issueを確認した。[#31](https://github.com/lagmajin/raytracing-research/issues/31)の同誤差比較を反映し、[結果を #32 に報告](https://github.com/lagmajin/raytracing-research/issues/32#issuecomment-8084165907)した。
