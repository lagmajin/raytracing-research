# 研究アイデアの移植判断

参照した版は [sources.json](sources.json) に固定した。各リポジトリのルートに明示的なライセンスを確認できなかった。
コードは転載せず、式と公開済みの一般的手法を基に独立して実装する。非公開リポジトリの本文は公開ノートへ転載しない。

| 参照元 | 確認した内容 | 今回の判断 |
|---|---|---|
| [provable-skips](https://github.com/lagmajin/provable-skips) | 201 影の増分更新、275 MIS 上界、140 共通乱数 | 275 は現在の直接光上界の検算に有用。201 は変化セルを漏れなく列挙できる動的シーンで別途検証する。 |
| [rendering-research-sub1](https://github.com/lagmajin/rendering-research-sub1) | 19 コスト込み混合、25 低ランク制御変量、07 リザーバ | 19 の費用と分散を同時に見る考え方を採用。光源選択の 3 方式を独立シードで比較し、費用と誤差から候補を選ぶ。 |
| [wavelet-render-research](https://github.com/lagmajin/wavelet-render-research) | 残差レンダリング、輸送、遮蔽マスクの増分更新 | 動き・遮蔽対応と係数の更新費用が必要。マスクの増分更新も検査が増える例があり、複数フレームで費用を測る。 |
| [OzakiFluids](https://github.com/lagmajin/OzakiFluids) | MRT と CRT の段階別費用、整数状態の精度検証 | 混合精度の候補。現行の光源選択はスカラー主体で、整数積の変換・復元を償却できる行列処理を先に特定する。 |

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

他の参照元に関連する既存の数値実験も再実行した。
条件、結果、実画像や GPU に適用できる範囲は [参照元の再検証](reference-checks.md) に記録する。
