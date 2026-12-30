# 影キューの一括予約と移動領域の履歴重み

[全画面キュー版](shadow-queue.md)と同じRTX 4070 Ti、621.47、Release、DXR cs_6_5、Vulkan 1.2。静止Kitchenは1920×1080。動的格子は512角の固定カメラで、影レイに見える遮光板だけ横移動。一般の動体のTLAS更新、回転、変形、カメラ移動は未試験。

## 何を省いたか

- native は通常探索、short は初回ヒットからの影レイについてFP32補助BVH8の根と子1個までを試す。queue は初回の1標本目で領域ごとの成功率を測り、次から成功率25%以上かつ16本以上の領域の影レイだけを全画面専用キューへ送る。詳細は前回と同じ。
- local は同じ分類を材質評価時に行い、64スレッドごとの補助探索用・通常用の二つの範囲を1回で予約する。各グループの共有カウンタで2種類の順位を求め、先頭側に補助探索をまとめ、画素IDの最上位ビットで区別。影処理時には識別ビットを取り除く。対象は31ビットに収まる画素ID、通常のグローバルキュー、単一バッチ128 spp以下。全画面でレイ種別を揃える効果は弱くなる。非空グループ当たり出力の予約とカーソル更新は従来の2〜3回から1回。グループ内同期と分類自体は残る。ハードウェア探索は未確定時に維持する。
- [shocker氏のReSTIR DIの最終シェーディング](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/restir_di/gpu_kernels/optix_restir_di_kernels.cu#L604-L617)は再利用条件に応じて可視性を再評価する。今回は直接の可視性判定を従来どおり行い、その後の履歴混合を検証。confidence は板に遮られた標本の履歴を使わず、support は静止部の空間支持を強める。balance はsupportの移動補償時の履歴係数を0.35倍、静止時の上限を0.74から0.80に変更。光源上の抽選位置が変わり得るため近似。ReSTIR DIそのものの移植ではない。

## 常駐GPU実測

深度3、2 spp × 10フレーム。最初の2フレームを除くGPU中央値を正逆2巡で平均、P95は合計16点。初回集計を含む最後のログは [inclusive](measurements/local-inclusive.json) に記録。初期化、AS構築、転送、画像保存は含まない。MiBはローカルメモリ観測値。SHAは同じAPIの通常探索との最終PFM一致。線形RGB誤差は最終位置32 spp参照との比較で乱数列に一部重複あり。全フレームの一致や独立な誤差評価は未検証。

|API・シーン|方式|ms|P95|MSE|MAE|MiB|SHA一致|
|---|---|---:|---:|---:|---:|---:|---|
|dx dynamic|native|0.7964|1.8427|0.0555493|0.103378|107.15|True|
|dx dynamic|short|0.8095|2.0314|0.0555493|0.103378|107.15|True|
|dx dynamic|queue|0.7956|0.8031|0.0555493|0.103378|107.15|True|
|dx dynamic|local|0.9213|1.7866|0.0555493|0.103378|107.15|True|
|dx dynamic|confidence|0.8218|1.5224|0.0548388|0.101539|109.19|False|
|dx dynamic|support|0.8220|1.6622|0.0540577|0.099337|109.19|False|
|dx dynamic|balance|0.8243|1.6233|0.0539788|0.099265|109.19|False|
|vk dynamic|native|2.0930|3.5379|0.0555493|0.103377|128.86|True|
|vk dynamic|short|2.4610|3.4646|0.0555493|0.103377|128.86|True|
|vk dynamic|queue|2.0633|3.3884|0.0555493|0.103377|128.86|True|
|vk dynamic|local|2.5196|5.6442|0.0555493|0.103377|128.86|True|
|vk dynamic|confidence|2.5046|4.0174|0.0548310|0.101520|133.67|False|
|vk dynamic|support|2.4572|3.3547|0.0540439|0.099302|133.67|False|
|vk dynamic|balance|2.8542|3.7105|0.0539673|0.099237|133.67|False|
|dx kitchen|native|21.6486|22.9939|0.9125699|0.249691|980.90|True|
|dx kitchen|short|22.2986|23.5013|0.9125699|0.249691|980.90|True|
|dx kitchen|queue|23.8956|27.9060|0.9125699|0.249691|980.90|True|
|dx kitchen|local|24.5770|26.3882|0.9125699|0.249691|980.90|True|
|vk kitchen|native|44.4796|47.1897|0.9033232|0.249269|651.61|True|
|vk kitchen|short|48.3224|62.7176|0.9033232|0.249269|651.61|True|
|vk kitchen|queue|45.8552|52.3853|0.9033232|0.249269|651.61|True|
|vk kitchen|local|43.9590|46.1763|0.9033232|0.249269|651.61|True|

## 一括予約とbalanceの併用（別の正逆2巡）

|API・シーン|方式|ms|P95|MSE|MAE|MiB|SHA一致|
|---|---|---:|---:|---:|---:|---:|---|
|dx dynamic|native|0.7585|1.3069|0.0555493|0.103378|107.15|True|
|dx dynamic|balance|0.8215|0.8274|0.0539788|0.099265|109.19|False|
|dx dynamic|combined|0.8302|1.4326|0.0539788|0.099265|109.69|False|
|vk dynamic|native|2.2172|3.3261|0.0555493|0.103377|128.86|True|
|vk dynamic|balance|2.5431|3.4180|0.0539673|0.099237|133.67|False|
|vk dynamic|combined|2.4548|3.4712|0.0539673|0.099237|133.67|False|

## 判断

[診断集計](measurements/local-audit.json)は全画面キューと4条件すべてで同じ対象数・試行数・成功数。DXR Kitchenは対象13,427,055、試行2,472,396、成功1,359,890。格子では185,690試行に対し成功ゼロ。全ケースの厳密性の証明ではない。

Vulkan Kitchenでlocalはqueueから4.14%、nativeから1.17%短縮。nativeとの比較は正逆とも改善したが、前回からの採用基準（両巡で短縮、中央値平均2%以上短縮、P95悪化なし、画像一致）には届かない。初回を含む単一ログはnative 44.955、local 43.462 ms。DXR Kitchenで前回選んだshortも今回は遅く、今回の速度選択では4条件ともnative。通常ビルドの既定は変更しない。

[DXR](measurements/local-dx-change.json)と[VK](measurements/local-vk-change.json)の変化領域1,293画素でのMSEと前位置方向の射影係数は以下の通り。射影は履歴なしでも約0.096で残像の割合ではない。

|方式|DXR MSE / 射影|VK MSE / 射影|
|---|---|---|
|confidence|0.048457 / 0.09734|0.048453 / 0.09727|
|support|0.047715 / 0.11091|0.047687 / 0.11147|
|balance|0.047630 / 0.11294|0.047600 / 0.11346|

両APIで局所MSE優先はbalance、過去方向の成分を抑える設定はconfidence。再描画SHAも照合。併用はbalance単独と同一画像。プロファイルはこの試験に限定する。

## 再現

前回の実行ファイルとシーン、dxc、glslangValidatorを用意。生データは measurements/local-*.json。開始と区切りの更新順先頭は本体 #97、sub1 #22。sub1 main 654c8c08、GfxExp b3303826 に変化なし。

~~~powershell
$p='experiments/renderer-performance/shadow_region.py'
foreach($op in 'build','build-audit','build-combined','bench','region','inclusive','audit','combined','report'){python $p $op --local}
python $p selected vk kitchen --local
python $p quality vk mse --local
python $p quality dx lag --local
~~~
