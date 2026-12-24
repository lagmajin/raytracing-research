# 2026-12-24 follow-up

- `lagmajin/computational-finance-cg` advanced 13 commits, mostly additional history reuse bias/selection checks; `docs/research-notes.md` now records larger sample-count allocation comparisons, held-out bias gates, tail concentration, camera-position sweeps, and uncertainty margins. These results relate to adaptive history reuse and support retaining conservative held-out checks; no direct rendering implementation was warranted in this turn. Updated the pinned source SHA to `e2487462a0f8f6f51cb79610d5e336948a2fde15`.
- Other tracked sources were unchanged.
- Follow-up source commit `dda972b` adds a new-seed confirmation of history bias guard margin selection at x=0.8, gain=2. On 20 seeds, a 2-standard-error margin observed 0/20 held-out bias exceedances but selected the central fallback every time; mean MSE was (396.07 ± 29.26) × 10^-6 versus (323.23 ± 38.49) × 10^-6 at a 1-SE margin. This supports an explicit bias/variance tradeoff and the note that zero observed exceedances is not a guarantee. The position was selected from prior results, so generalization remains unknown. Pin advanced to `dda972bc790183e01862ddfceb9a16216a69f736`.
- Follow-up source commit `1b8ba94` tests scrambled Sobol coordinates under chronological versus Haar-ordered Gaussian increments for three synthetic Brownian integrands. Haar order improves exponential-average RMSE at N=4096 (0.0007117 vs 0.001405) but is slightly worse for the linear average at N=256 and 1024; a terminal sign integrand is exactly stratified in this power-of-two setup. The renderer uses its own path dimensions and includes visibility discontinuities, so these values do not predict image quality or runtime. No renderer change is justified without scene-level validation. Pin advanced to `1b8ba94b82db187d50d747e3a8d1916b66f18800`.
- Follow-up source commit `e767b9c` extends the scrambled Sobol/Haar experiment to 16 discrete barrier checks. With 128 scrambles, Haar order had lower RMSE for all three thresholds at N=256/1024/4096; at h=0.8 and N=4096 it was 0.70× chronological Sobol. This is a fixed discrete monitoring problem, not a rendering visibility test; crossings between samples and runtime are not measured. It motivates testing dimension ordering only when path dimensions map to comparable ordered events. No direct change to the renderer is justified. Pin advanced to `e767b9ce9177b01e163e5c05203af7ada885bf82`.
- Follow-up source range `e767b9c..585e2fa` adds continuous Brownian barrier estimates. Conditioning on interval endpoints replaces a binary crossing test with the exact Brownian-bridge survival probability; for a constant barrier, scrambled Sobol/Haar had lower RMSE than chronological order at the tested sample counts. It also studies discrete-time cost/bias and piecewise bounds for moving barriers. This is valid for a continuous Brownian bridge under the stated model, not a substitute for visibility in a scene BVH or for arbitrary ray paths. It provides a mathematical example of replacing a noisy discontinuous indicator with a conditional expectation, but our renderer lacks a matching conditional geometry model, so no implementation was taken from it. Pinned to `585e2fa5c8fec5ab4da7021971296e204099e0a6`.
- Follow-up source commits `cb1e6ad` test a constant-boundary control variate for estimates of curved Brownian barriers. A coefficient fixed at 1 increased scramble-level standard error in all six tested combinations (n=8/16/32, curvature 1/4). Coefficients estimated from an independent 16-scramble pilot brought the evaluation variance ratio near 1 (mean 0.955–0.992 across batches), but several of eight batches still regressed; pilot and control-evaluation cost was extra. Pointwise Monte Carlo correlation did not predict correlation between randomized Sobol estimates. This reinforces measuring the actual randomized-estimator variance and accounting for coefficient-training cost before introducing a renderer control variate. Pin advanced to `cb1e6adc6ff01088ebb6e3373feb829a15a3768c`.
- Follow-up source range `cb1e6ad..85ee01a` adds cost-aware and independently repeated Sobol control-variate checks for curved Brownian barriers. Constant 0.8 controls with pilot-selected coefficients raised per-evaluation variance and cost; a control at the curved boundary's mean height with fixed coefficient 1 reduced the evaluation variance ratio in the selected c=1 case (0.667 over 96 batches) at roughly matched CPU time, but a c=4 case still regressed, the c=1 case was selected after earlier results, and its bootstrap interval reached 1.016. This is an exploratory, model-specific result rather than a general variance-reduction guarantee. For renderer experiments, choose controls from physically matched conditional expectations, compare on held-out seeds, and include all pilot/control overhead. No renderer control-variate implementation is justified yet. Pin advanced to `85ee01a23d8ee45b4d54364e23f4203042ca1e32`.
- Follow-up source commit `a886be1` adds 2048 independent randomized Sobol scrambles for the selected c=1 mean-height control. The estimated single-scramble variance ratio was 0.4083; scaling 80 direct versus 64 controlled scrambles gives a variance ratio estimate of 0.5103 (bootstrap 0.4690–0.5541). Estimated per-scramble CPU cost was 2.863 vs 3.367 ms, giving a rough total-cost ratio 0.941 for those sample counts. This is stronger evidence for that selected synthetic condition, but it remains post-selection, estimates cost by scaling, and does not test a renderer or the upper bound. It motivates an independent geometry-matched control-variate experiment only where conditional means can be derived. Pin advanced to `a886be14944e6c1522a72b56ef0bcfe15dbd1153`.
- Follow-up source range `a886be1..3f8c4f6` measures the constant-control variance across curvature and pilots a use/no-use decision. With a mean-height control and coefficient 1, variance ratios ranged from 0.0049 at c=0.1 to 0.43 at c=1, 0.96 at c=1.5, and 3.85 at c=4. A finite pilot selected the control 31/32 times at c=1 and 2/32 at c=2 in a new batch; near-equal CPU-time ratios of final-estimator between-batch variance were 0.661 and 1.383, with bootstrap ranges spanning 1 in both cases. This shows curvature-sensitive effectiveness and uncertain selection. It does not justify adaptive control in a renderer without a geometry-derived control and held-out, cost-inclusive evaluation. Pin advanced to `3f8c4f6b00d72dc06a41d0e4b1b96868b2297eff`.

## 核輸送参照元の更新確認

`lagmajin/nuclear-transport-research` の `72a4d90..c67bbca` を確認した。追加実験は周期場で源位置を変えた重み窓の効率比較で、固定された演算子の有限性判定と源依存の効率が異なることを示す。幾何の対称性が成立する制御条件の結果であり、一般のレンダリング経路の分散や速度を予測する根拠にはできない。直接移植は見送り、既存の画質・総費用の独立検証を維持する。参照 SHA を更新した。

## 追加の参照元更新

- `nuclear-transport-research` の `c67bbca..19f9dfd` は段階別 wall time を追加した。構築と実行を分けて償却を評価する方針は既存の GPU AS・履歴生成の計測と整合する。対象問題の費用値はレンダラーへ移植しない。
- `computational-finance-cg` の `3abd767..7337fb8` は既知の分散による整数サンプル配分と固定配分の差を検証した。画像側の分散推定誤差とサンプル費用が異なるため、既定配分の変更は見送る。両参照 SHA を更新した。

## 閉形式近似の参照元更新

`nuclear-transport-research` の `19f9dfd..efc962e` は分布源と領域別近似による重要度の比較を追加した。正の提案分布と補正重みを維持し、構築費と標本費を分ける考え方は既存の光源選択と整合する。輸送モデルとシーンの光可視性は異なるため、数値や近似式の直接移植は見送る。参照 SHA を更新した。

## 配分しきい値の参照元更新

`computational-finance-cg` の `7337fb8..d2943ba` は整数配分の厳密しきい値と時間費用を含む配分を追加した。画素推定の分散と費用を別に測る必要性を再確認した。画像側の費用は GPU の並列実行にも依存するため、固定費用モデルのしきい値を既定設定へ移植しない。参照 SHA を更新した。

## 参照元の追加更新

- `nuclear-transport-research` の `efc962e..87335c7` に複数の根履歴数と閾値感度試験が加わった。setup と輸送費の分解、複数点でのスケーリングを行う考え方は本研究の再利用回数測定と整合する。対象モデルの数値は移植しない。
- `computational-finance-cg` の `d2943ba..52b5e90` に比率別配分、条件付き推定、制御変量などの追加実験が加わった。推定のばらつきと費用を含む保留検証の必要性を確認した。DXR の画素配分は既存方式を維持する。
- 参照 SHA を更新した。GitHub API では標準ライセンス情報を確認できなかったため、ライセンス条件は断定しない。外部コードは取り込んでいない。

- さらに `computational-finance-cg` の `52b5e90..38f7e4e` に重要度補正の測度変換、RR のマルチンゲール性、逆数の plug-in 偏りの解析が追加された。補正後の平均と有限標本の比推定量を分けて扱う点は ReSTIR の有限候補補正監査に関係する。一般の式だけを記録し、外部コードは取り込まない。参照 SHA を再更新した。

- `computational-finance-cg` の `38f7e4e..df59867` に、law of total variance による Rao–Blackwell 化の厳密な小例が追加された。条件付き期待が除ける分散を分解して示す一般則は、既存の開口積分や条件付き推定の説明を整理する用途に限って参照できる。レンダラーに一致する新しい条件付き期待や費用込みの利得は示していないため、実装変更は行わない。GitHub の標準ライセンス情報は未確認で、コードは取り込んでいない。

- `nuclear-transport-research` の `87335c7..e917823` は2D深部源での随伴近似を比較した。固定指数形は単純な暗黙捕獲より効率が悪く、線形形が良かったという対象設定の反例を含む。輸送幾何・費用は DXR と異なるため、近似を移植せず、事前に選んだ閉形式の有効性を実験で確かめる方針だけを確認した。
- `computational-finance-cg` の `df59867..4127750` は gambler's ruin の吸収確率と継続時間の厳密例を追加した。有限状態の確率過程の説明としては有用だが、現在のパストレーサーに対応する遷移モデルや計算節約はない。直接移植は行わない。両参照の SHA を更新した。コードは取り込んでいない。
- `nuclear-transport-research` の `e917823..9e8981b` は、親 seed ごとの平均・分散係数・最大重みのばらつきを測る Exp173 を追加した。5親・1 seed base の exploratory result で、pooling による微差を親seedの spread と合わせて扱う必要性を示す。DXR の seed 間分散と光輸送の root history は別問題なので数値や実装を移植しない。
- `computational-finance-cg` の `4127750..a15c936` は、共有標本の design effect と hedge ratio / basis risk を厳密例・pilot/crossfit で扱った。時間履歴の相関に関する一般式を参照し、推定誤差を独立画素数として数えない既存方針を補強する。現在の GPU 履歴混合へ数値を移植せず、コードも取り込まない。両参照の SHA を更新した。


- nuclear-transport-research の 9e8981b..7a91c3c は親 seed を変えた Exp174 の独立再現と実験ディレクトリ命名規則を追加した。内容は中性子輸送の parent-seed CI とカテゴリ命名で、本レイトレーサーの OMM / Ray Cone には直接適用できない。数値やコードは取り込まず、参照 SHA のみ更新した。
- computational-finance-cg の a15c936..6cbbe82 は、アメリカンオプションの有限木で Snell 包絡線と全経路列挙を照合する理論例を追加した。最適停止の exact MDP で、現在の光輸送・ReSTIR estimator に直接対応しないためコードや数値は移植せず、参照 SHA のみ更新した。
- computational-finance-cg の 6cbbe82..23044d1 は、CARA 効用の確実性等価とリスクプレミアムを正規分布で閉形式検算する教材を追加した。トレーサの重み分布や tail-risk 実測ではなく、ReSTIR target floor への式の直接移植はしない。参照 SHA のみ更新した。
- computational-finance-cg の 23044d1..8617d8c は、対称2状態 Markov の regime-switching pilot と確率・滞留の exact oracle を追加した。可視性や reservoir target の連続・点質量混合を直接表さず、現在の estimator には移植しない。参照 SHA のみ更新した。
- computational-finance-cg の 8617d8c..4246e16 は、離散分布の VaR / expected shortfall と Fisher z による相関 CI の教材を追加した。統計的なtail riskや相関区間は ReSTIR の estimator correctness を直接検証しないため、コード・数値は移植せず SHA のみ更新した。

## 参照元の最新追跡

- `computational-finance-cg` の `4246e16..bac0cd4` に expected shortfall の離散例と Fisher z による相関区間例が追加された。直接光の再利用支持に対応する式や費用比較はなく、実装・数値は移植しない。
- `bac0cd4..c38f90f` は順位コピュラの厳密例と幾何生存のメモリレス性を追加した。`q^(s+t)/q^s=q^t` は一定継続率のRRの一般式として個人ノートへ記録したが、実際の反射・脱出確率が深さ一定という意味ではない。
- `c38f90f..fbc58f1` に Bernoulli 標本比率の Fisher 情報と稀事象の必要標本数例が追加された。稀な寄与のpilotでゼロ観測を真のゼロと誤認しない注意には関係するが、OMM統合へ使える式や計測結果ではない。
- `nuclear-transport-research` の `7a91c3c..e7801ad` はタグ形式の実験索引とパス目録を追加した。研究コード・輸送結果に新しい差はなく、OMMへの適用はない。
- `computational-finance-cg` の `fbc58f1..42c691c` は OU/Vasicek 離散化と Gaussian copula の順位相関教材を追加した。ReSTIR/OMMの候補支持、DXR走査、GPU費用に対応しないため移植しない。

これらの参照元コードと数値は取り込まず、各リポジトリの追跡SHAのみ更新した。
- `computational-finance-cg` の `42c691c..76a5bac` は MLMC/Neyman の費用込み最適配分を厳密小例で確認し、pilot で分散0と観測された level が配分0になる問題と下限・信頼上限の扱いを記録した。これは稀な深反射の pilot 配分に関係するため一般的な注意だけ個人ノートへ追加する。今回の OMM 実装とは独立し、コード・配分値は移植しない。
- `nuclear-transport-research` の `e7801ad..8d5e47c` は窓効率・時間・parent-seedを複数実験から統合した。複数条件の合成とばらつきを分ける報告形は参考になるが、中性子輸送の親seed構造とOMMの固定レイ再現は異なり、数値・方法を移植しない。
- `computational-finance-cg` の `76a5bac..7abd279` は Frechet-Hoeffding copula bound の厳密例を追加した。依存構造の一般教材であり、現在の直接alpha cutout/OMM mask parityには対応しないため実装・数値を移植しない。
