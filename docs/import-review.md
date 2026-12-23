# 研究アイデアの移植判断

参照した版は [sources.json](sources.json) に固定した。各リポジトリのルートに明示的なライセンスを確認できなかった。
コードは転載せず、式と公開済みの一般的手法を基に独立して実装する。非公開リポジトリの本文は公開ノートへ転載しない。

| 参照元 | 確認した内容 | 今回の判断 |
|---|---|---|
| [provable-skips](https://github.com/lagmajin/provable-skips) | 201 影の増分更新、275 MIS 上界、140 共通乱数 | 275 は現在の直接光上界の検算に有用。201 は変化セルを漏れなく列挙できる動的シーンで別途検証する。 |
| [rendering-research-sub1](https://github.com/lagmajin/rendering-research-sub1) | 19 コスト込み混合、25 低ランク制御変量、07 リザーバ | 19 の費用と分散を同時に見る考え方を採用。光源選択の 3 方式を独立シードで比較し、費用と誤差から候補を選ぶ。 |
| [wavelet-render-research](https://github.com/lagmajin/wavelet-render-research) | 残差レンダリング、輸送、遮蔽マスクの増分更新 | 動き・遮蔽対応と係数の更新費用が必要。マスクの増分更新も検査が増える例があり、複数フレームで費用を測る。 |
| [OzakiFluids](https://github.com/lagmajin/OzakiFluids) | MRT と CRT の段階別費用、整数状態の精度検証 | 混合精度の候補。現行の光源選択はスカラー主体で、整数積の変換・復元を償却できる行列処理を先に特定する。 |
| [nuclear-transport-research](https://github.com/lagmajin/nuclear-transport-research) | 重要度重み窓、方向の誘導、正値と支持条件 | 光源中心からの幾何学的な重要度で RR を制御する CPU 試作を検証。真の随伴場や分裂は未実装。 |
| [computational-finance-cg](https://github.com/lagmajin/computational-finance-cg) | 対偶変量法、多層モンテカルロ法（MLMC）、多指数モンテカルロ法（MIMC） | [画素内の対偶法と影レイ省略](camera-pair.md)を CPU で検証。MLMC と MIMC は未移植。 |

`provable-skips` の 277、278 を受けて、影レイの確率的省略を追加した。
固定省略との費用と誤差の比較は [確率的な影の省略](shadow-roulette.md) を参照。
`wavelet-render-research` の最新変更では適応サンプルの統合処理と遮蔽のある 4D 光線場を確認した。
統合の推定リスクは真の誤差と一致しない場合があり、現在の経路サンプラーへの導入は保留した。
`rendering-research-sub1` の Hutchinson 推定は [合成輸送モデル](transport-trace.md) で検証した。
既知の 1 バウンスを引くと分散が減った。実シーンの可視性費用は未測定。
[Issue #6](https://github.com/lagmajin/rendering-research-sub1/issues/6) と
[PR #7](https://github.com/lagmajin/rendering-research-sub1/pull/7) に検証を報告した。
11 の冒頭の分散式に説明上の不一致があり、PR に適用可能な修正パッチを添えた。
[参照元の更新確認](source-review-2026-12-23.md)で、新しい精度比較と GPU 検証も記録した。

279 の省略質量固定とレイ費用固定は異なる最適化問題になる。
[固定費用の確率配分](cost-aware-roulette.md) で独立パイロットの費用も検証した。
`wavelet-render-research` の厳密対角による y,z 粗格子化の改善は確認した。
y 単独の NaN の原因は未確定で、[Issue #1](https://github.com/lagmajin/wavelet-render-research/issues/1) に検証方針を返信した。
GPU ベンチマークの 5 回測定は再現性の参考にした。5 回の時間分布は再測定していない。
その後、公開 CUDA ベンチマークを GPU で検査した。誤差出力の引数不足を
[Issue #3](https://github.com/lagmajin/wavelet-render-research/issues/3) と
[PR #4](https://github.com/lagmajin/wavelet-render-research/pull/4) で報告した。
修正版は NVCC /W4 と GPU 実行を確認した。旧版の D4 とベクトル版誤差欄は無効。
HSS 求解は滑らかなカーネルで有用だが、ランダム行列では圧縮が不利になるため、
輸送行列のランク測定を先に行う。
MCMC の自己相関と丸め誤差分布の新しい実験も確認した。経路再利用の有効標本数や
混合精度の誤差を評価する際は、独立性と分布の仮定を別途検査する。

## 今回の実装

CPU のシーン所有データに光源の面積、法線、パワーを前計算する。
位置依存方式は各散乱点で光源を走査し、選択と BSDF 側の PDF 評価に同じ確率を使う。
方式の式と比較条件は [多数光源の選択確率と費用](light-sampling.md) に記録する。
費用を考慮した候補選択は実験スクリプトのパイロット評価で行う。連続混合比の最適化は未実装。
GPU 経路には新しい状態を渡していない。

## 直接光上界の追加候補

拡散反射で $p_B=c/\pi>0$、直接光に power heuristic を使うと、$t=p_L/p_B$ に対して
サンプルの係数は $(p_B/p_L)w_L=t/(1+t^2)\le 1/2$。
非負の $\beta,\rho,L_e$ と透過率 $\le1$ の下で直接光の各成分は
$\frac12\|\beta\rho L_e\|_\infty$ 以下になる。
これは光源の実際の選択確率から求める現行の上界を検算する材料になる。
全光源の最大値による早期省略は、追加の偏りと乱数列の変化を伴うため今回の変更には含めていない。

## 研究元への報告

位置依存方式の時間増加と誤差の測定を
[Issue #1](https://github.com/lagmajin/rendering-research-sub1/issues/1) に報告した。
固定受光点の独立した数値積分と MIS の検証は
[PR #2](https://github.com/lagmajin/rendering-research-sub1/pull/2) に置いた。
自動マージは設定していない。

経路予算の単位の問題は [provable-skips の Issue #1](https://github.com/lagmajin/provable-skips/issues/1) と
[修正 PR #2](https://github.com/lagmajin/provable-skips/pull/2) を参照。
実画像を使った CPU 比較は [経路誤差予算](direct-budget.md) に記録した。

277 の予算単位は [Issue #4](https://github.com/lagmajin/provable-skips/issues/4) と
[PR #5](https://github.com/lagmajin/provable-skips/pull/5)、278 の反例は
[Issue #6](https://github.com/lagmajin/provable-skips/issues/6) と
[PR #7](https://github.com/lagmajin/provable-skips/pull/7) に報告した。
279 の確率式と固定費用の追加検証は [Issue #3](https://github.com/lagmajin/provable-skips/issues/3) と
[PR #8](https://github.com/lagmajin/provable-skips/pull/8) を参照。
新しい参照元への補助検証は [Issue #1](https://github.com/lagmajin/nuclear-transport-research/issues/1) と
[PR #3](https://github.com/lagmajin/nuclear-transport-research/pull/3) に記録した。いずれも自動マージは設定していない。

他の参照元に関連する既存の数値実験も再実行した。
条件、結果、実画像や GPU に適用できる範囲は [参照元の再検証](reference-checks.md) に記録する。
