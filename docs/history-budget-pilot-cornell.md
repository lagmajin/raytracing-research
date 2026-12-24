# Cornell の履歴予算を参照画像なしで選ぶ

[前実験](history-step-budget-cornell.md)の 3 配分を、独立した新規画像 A、B で選択した。候補 X が真値 μ の推定を与え、A、B が互いに独立で平均 μ を持つとき、`E[(X−A)(X−B) | X]=(X−μ)²`。画面平均を補正 MSE の推定量とする。A、B は候補の標本と独立に生成した。

CPU Cornell 64²、深度 6、固定カメラ。各候補は現在 1 spp と追加 5 標本。追加のうち履歴を 0 / 2 / 5 標本とし、残りは隣接画素から得る。全 6 標本を等重みで平均した。光量一定、12→3 の未補正、既知の 1/4 比で履歴を補正する条件を比較した。画素間の共有による相関がある。

pilot seed 1801–1803、評価 seed 1901–1906。1 pilot と 3 pilot の平均スコアで最小候補を選び、評価時だけ独立 Mitsuba 2048 spp × 2 の参照で MSE を測る。oracle は評価 6 seed の平均 MSE が最小の候補。有限の参照誤差を含む。

|条件|評価 MSE 履歴 0 / 2 / 5|1 pilot 選択|3 pilot 選択|oracle|
|---|---|---:|---:|---:|
|定常|.12722 / .08179 / .05347|2|5|5|
|変化・未補正|.00795 / .14318 / .85453|0|0|0|
|変化・補正|.00795 / .00511 / .00334|2|5|5|

1 pilot の最初の選択は定常・補正時に 6/6 seed で oracle を外した。3 pilot は全条件で 0/6。単独 pilot を順に選ぶ追試では定常 3 回中 2 回、補正時も 3 回中 2 回が誤選択した。未補正の大きな差はすべて検出した。3 pilot の成功は単一の組合せの結果で、一般的な成功率を示さない。

1 pilot は全候補を作る 11 spp 相当と独立 A/B の 2 spp を要する。合計描画時間は 1 pilot 約 83 ms、3 pilot 約 215 ms。個別レンダー時間の和で、プロセス起動・I/O・参照作成を含まない。NumPy の候補合成とスコア計算は約 2 ms / 5–6 ms。選択の費用を後続フレームで回収できるかは未検証。補正推定値は負にもなり、候補間の小差や稀な高輝度経路では不安定になり得る。

[全測定](measurements/history-budget-pilot-cornell.json)。Release の `build-x64/rt_render.exe` と Mitsuba、NumPy を用意して実行する。

```powershell
./.venv/Scripts/python.exe tools/history_budget_pilot_cornell.py
```

画像と参照は `out/history-budget-pilot` に保存する。条件変更時は環境変数 `HISTORY_PILOT_CACHE` に新しいディレクトリを指定する。
