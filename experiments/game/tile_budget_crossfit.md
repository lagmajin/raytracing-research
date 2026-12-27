# #59 対称 cross-fit pilot 配分

## 問い

既存の [tile_budget_split.py](tile_budget_split.py) には、独立 pilot 2枚で配分を決め、別の pilot 2枚と追加標本で推定する one-way split と、pilot全枚を配分と推定へ再利用する `reuse4` がある。今回の案は pilot を独立な2群に分け、各群で相手側の追加予算を決める。各側は自分の pilot を追加標本と平均し、最後に二つの側推定を等重みで合成する。これは `split2` の単純な再実行ではなく、両方向の cross-fit である。

## 推定量とバイアス条件

群 A/B は各2個の独立1 spp画像。`n_A` は群 B のみから、`n_B` は群 A のみからタイル配分する。新規レンダー `F_A`, `F_B` は pilot と独立な seed を使う。

```text
R_A(x) = (sum(P_A(x)) + n_A(x) F_A(x)) / (2 + n_A(x))
R_B(x) = (sum(P_B(x)) + n_B(x) F_B(x)) / (2 + n_B(x))
R(x)   = (R_A(x) + R_B(x)) / 2
```

条件付き不偏性の理由は、`n_A` が `P_B` から計算され、`R_A` に入る `P_A` と `F_A` から独立なこと。同じ関係が B 側にも成り立つ。二つの側推定は pilot を介して相関しうるが、期待値は scene radiance のまま。対照の `reuse4` は同じ pilot を分母のサンプル平均と配分選択の両方に使うため、有限標本で選択バイアスが生じる可能性があり、今回の有限参照値だけでバイアスの有無は断定しない。

## 条件

```powershell
python experiments/game/tile_budget_crossfit.py `
  --output out/game/tile-budget-crossfit.json `
  --trials 16 --reference-spp 256 --final-spp 8 `
  --pilot-spp 4 --tile 8 --depth 4
```

CPU Cornell 64×64、depth 4。全方式で処理した標本は4 pilot spp + 8 final spp = 12 spp/画素平均（49,152 samples/image）。uniform は1回の12 spp。one-way split/reuse4 は4 pilot + budget平均8の1回。cross-fit は2 pilot spp/群に、それぞれ相手側pilotで決めた平均4 sppを加えた2推定を合成する。参照は独立seed 83533/91283、各256 sppの平均で、参照2枚間の画像MSEは `1.511e-5`。16 trial の seed はコードに記録。表の95%区間は trial seed bootstrap で、有限参照2枚に条件付けている。

## 結果

| method | 平均 MSE | MSE比 vs uniform [95% seed bootstrap] | 平均最悪タイル MSE | 最悪タイル比 [95%] | 平均 signed error | process ms（pilot込み） |
|---|---:|---:|---:|---:|---:|---:|
| uniform | 4.234e-4 | 1.000 | 1.153e-3 | 1.000 | -6.60e-5 | 68.4 |
| one-way split2 | 5.365e-4 | 1.267 [1.249, 1.284] | 1.164e-3 | 1.009 [0.946, 1.077] | 3.04e-5 | 130.8 |
| reuse4 | 4.829e-4 | 1.141 [1.121, 1.160] | 1.044e-3 | 0.905 [0.850, 0.965] | 7.82e-5 | 127.4 |
| symmetric cross-fit | 5.083e-4 | 1.201 [1.184, 1.217] | 1.122e-3 | 0.972 [0.914, 1.028] | 4.73e-5 | 151.3 |

cross-fit の signed-error seed区間は `[-5.98e-5, 1.55e-4]` で0を含む。one-way split2 と reuse4 もそれぞれ `[-9.44e-5, 1.54e-4]`, `[-5.66e-5, 2.12e-4]` で0を含むため、今回の有限参照と16 seedでは選択バイアスを画像平均との差から検出できなかった。cross-fit はMSEで均等より20.1%悪く、最悪タイル比も均等との差が明確でない。2つの適応レンダーを起動するためCPU費用も約2.21倍。

## 判断と限界

交差分割は pilot の再利用に関する選択バイアスを避ける理屈を持ち、one-way 方式で捨てていた配分側 pilot も推定へ使う。ただし各 pilot 群が2 sppしかなく、配分のばらつきが大きい。今回の1 sceneでは、理屈上の不偏性は平均 MSE 改善や高速化に結び付かなかった。DXR、他シーン、より大きい pilot 群、複数参照群は未検証。既定採用の根拠にはしない。
