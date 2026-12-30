# 制限画素の直接登録と鏡面経路のハイライト

[走査版](direct-retry.md)の追加1本を基準にする。RTX 4070 Ti 621.47、Windows Release、dxc cs_6_5 / glslangValidator Vulkan 1.2。Kitchen 1920×1080、動的試験は512²格子上で遮光板が影に対して水平移動。AS更新なし。深度3、GPU常駐、2 spp＋対象のみ最大1本。10枚の先頭2枚を除き正逆2巡の中央値を平均、P95は16枚。構築・読込・保存を除く。MiBはlocalピークの2巡平均。バックグラウンドのホスト側シェーダービルドと負荷変動あり。特に動的Vulkanは巡間の差が大きい。

- native は追加なし。one は全画面走査。queued は最初の制限で画素を登録する。1画素1経路で各段階が直列なので負のWで重複を防げる。最後の影処理が使わない継続ヘッダと画素キューの第4成分を使用。DXRはExecuteIndirect、VulkanはvkCmdDispatchIndirectで追加一次レイを直接起動。空でもコマンドと同期は残る。
- glint は直前が鏡面系の発光面ヒットで輝度 L が制限 C を超えると上限を C(2−C/L) に緩和。2Cを超えない。屈折を含むフラグであり鏡面だけの識別ではない。全ての制限版は有偏。

## 実測

MSE・MAEは最終フレームの線形RGBと32 spp参照。SHAはnativeとの一致。別にoneとqueuedの全画素一致を検査した。

|API scene|mode|ms|P95 ms|MSE|MAE|MiB|SHA|
|---|---|---:|---:|---:|---:|---:|---|
|dx dynamic|native|0.8778|2.1222|0.0555325|0.103344|107.15|True|
|dx dynamic|one|1.1420|2.1156|0.0555325|0.103344|108.16|False|
|dx dynamic|queued|1.0204|1.2731|0.0555325|0.103344|108.16|False|
|dx dynamic|glint|1.0240|1.6637|0.0555325|0.103344|108.16|False|
|vk dynamic|native|2.2984|3.8469|0.0555337|0.103345|128.86|True|
|vk dynamic|one|5.1298|9.2595|0.0555337|0.103345|133.67|True|
|vk dynamic|queued|2.6181|3.7985|0.0555337|0.103345|133.67|True|
|vk dynamic|glint|5.7443|10.5823|0.0555337|0.103345|133.67|True|
|dx kitchen|native|23.2067|25.0378|0.9125699|0.249691|980.90|True|
|dx kitchen|one|22.6094|23.9373|0.5401617|0.243701|981.91|False|
|dx kitchen|queued|24.4368|28.2972|0.5401617|0.243701|981.91|False|
|dx kitchen|glint|24.1590|26.5879|0.5401654|0.243701|981.91|False|
|vk kitchen|native|46.1677|50.7686|0.9033232|0.249269|651.61|True|
|vk kitchen|one|49.1525|51.4303|0.5410898|0.243396|654.42|False|
|vk kitchen|queued|46.1542|53.8359|0.5410898|0.243396|654.42|False|
|vk kitchen|glint|47.1978|49.3940|0.5410936|0.243397|654.42|False|

## 逆順の1巡だけの内訳

各段のGPU中央値。前半には登録も含む。段別の中央値の和と全体中央値は一般に一致しない。

|API scene|mode|先行2本 ms|追加段 ms|
|---|---|---:|---:|
|dx dynamic|one|1.0127|0.1039|
|dx dynamic|queued|0.9124|0.1085|
|dx dynamic|glint|0.9185|0.1085|
|vk dynamic|one|2.4494|0.0247|
|vk dynamic|queued|2.8552|0.0181|
|vk dynamic|glint|8.6300|0.0304|
|dx kitchen|one|22.4097|0.2673|
|dx kitchen|queued|22.5286|0.2212|
|dx kitchen|glint|22.5925|0.2181|
|vk kitchen|one|49.2549|0.1673|
|vk kitchen|queued|45.7570|0.1040|
|vk kitchen|glint|48.1600|0.1020|

## 判断

Vulkan Kitchenは走査版に比べ両巡で短縮し平均6.10%減。ただしP95が4.68%増えた。逆順の追加段短縮は0.0633 msであり、全体の約3 ms差の大半は先行段にある。全てを走査省略の効果とは帰属できない。throughput は両巡で短縮、平均2%以上減、P95悪化5%以内、走査と画像一致、nativeよりMSE減を要求し、この条件だけ採用。selected はP95悪化を許さず前回の設定を維持。動的は対象が無くnativeが速い。DXR Kitchenは全体の悪化で保留。

[別seedの32 spp検証](measurements/requeue-validation.json)は前回と同じ保存参照を使用。glintで輝度変化0.001超の画素はDXR 77、Vulkan 88で、そのうち安定明部は3、11画素。対象の輝度MAEは4.45→4.46、3.85→3.86に悪化し見送り。2参照の小さい方で選んだ上位100画素は両APIでほぼ維持したが、希少な反射を識別できた証拠にはならない。

## 再現

[前回](direct-retry.md)と同じ環境。両ホストを再ビルドし、リポジトリ直下から実行。RT_DI_QUEUE は対応シェーダーでのみドライバが設定する。測定JSONは measurements/requeue-*。benchのselected欄はnativeとの同一性確認用で、採否は下記の選択コマンドで判定。

~~~powershell
$p='experiments/renderer-performance/direct_budget.py'
foreach($op in 'build','build-holdout','holdout','bench','stages','validate','highlights'){python $p $op --queue}
python $p selected vk kitchen --queue
python $p throughput vk kitchen --queue
~~~

Junkshopは別途、Vulkan Studioのfiber.rtで上限12 spp、深度4、フルHDの初回renderを1回だけ実施。GPU 3664.48 ms、保存までのリクエスト3733.07 ms。既存の[常駐ベンチ](studio-baseline.md)はnormal.rtでウォームアップ後のtrace。入力・計測区間が異なるため速度回帰の判定には使えない。今回の直接登録キューはStudioでは無効。
