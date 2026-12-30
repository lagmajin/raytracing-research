# 常駐Wavefrontのセル履歴と複合キー分類

[前回の全画面二分](grid-wave.md)を基準に、[GfxExpのReGIR](https://github.com/shocker-0x15/GfxExp/blob/b3303826086fe2ef3a606aabc5ebbec74443accd/regir/gpu_kernels/build_cell_reservoirs.cu)を再確認した。参照先は8フレームを超えて未参照のセルを除き、過去の標本列の長さを新規の20倍までに制限して重みを補正する。今回は提案する光源IDだけを残し、以前の可視性や放射輝度は使わない。重み付き履歴リザーバの合成は未移植。

## 実装

- plain は標準全画面キュー、direction は全画面で影方向Xの符号を分離。digits はさらに64レーンごとに光源ID、材質IDの下位各2ビットを安定なLSD基数ソートで処理する。キーは画素IDの上位に格納し、シャドウカーネル内の共有メモリで順位を計算。無効レーンは末尾に保つ。方向の境界がワークグループ内にある場合はその組だけ混在し得る。全キーの全画面完全整列や全桁のOnesweepではない。
- fresh は従来の半単位セル・毎標本更新。history は1単位の16×4×16格子、X/Zが(-8,8)、Yが[-1,3)、2～128灯、1024画素以上の最後のバウンスだけに適用。未参照セルは更新しない。前フレームのセルアクセス数が16未満、16～255、256以上なら候補生成からそれぞれ8、2、1フレームで更新する。各セル1ワードで生成時刻と候補を不可分に公開。参照回数は別の2面を交互に利用。前回の予約領域に収めた。32ビット整数カウンタは試験範囲の最大2×画素数で溢れない。
- combo は history と digits の併用。repeat は history の再ビルド確認。refresh は同じ格子・候補生成で毎フレーム作り直す対照。アクセス数の記録も省く。全て同一の1/16混合で候補選択確率を補正し、影を毎回追跡する。単一seedの誤差で不偏性は証明できない。

## 測定条件

RTX 4070 Ti、621.47、Windows Release。静止Kitchen 1920×1080、moved は前回の補助光付き動的格子512×512の板を移動後の姿勢に固定し、カメラをX方向に毎フレーム1/64移動。最終位置は参照と同じ。物体の連続変形やAS再構築は含まない。

1回のGPU常駐バッチ内で2標本ごとに画像をリセットし10フレーム、深度3。履歴は同じバッチ内のみ。毎フレームの表示・保存、ロード、AS構築は計時外。GPUタイムスタンプで2標本分を合算し先頭2フレームを除外。順序を反転した2回の中央値を平均。plain は対照試験も含め4回。P95は対象フレームをまとめて算出。単位ms。最終フレームだけを同じAPIの32 sppと線形RGBで比較。乱数列は一部共通。MiBはGPUのローカルメモリ使用量の観測値で瞬間最大ではない。基準も実験用の領域を確保する。

|API 条件|方式|中央値平均|P95|MSE|MiB|
|---|---|---:|---:|---:|---:|
|dx kitchen|plain|22.7447|26.1540|1.0861719|980.90|
|dx kitchen|direction|23.1626|24.2107|1.0861719|980.90|
|dx kitchen|digits|23.3895|27.7857|1.0861719|980.90|
|dx kitchen|fresh|23.6780|25.9689|1.1590103|980.90|
|dx kitchen|history|22.1000|24.2529|0.9432910|980.90|
|dx kitchen|combo|22.2828|24.3858|0.9432910|980.90|
|dx kitchen|refresh|22.3959|24.5079|0.9432910|980.90|
|dx kitchen|repeat|22.0593|23.0341|0.9432910|980.90|
|dx moved|plain|0.8040|2.1177|0.0551009|107.15|
|dx moved|direction|0.8417|1.6159|0.0551009|107.15|
|dx moved|digits|0.8448|2.0854|0.0551009|107.15|
|dx moved|fresh|0.8302|1.8747|0.0551119|107.15|
|dx moved|history|0.9096|2.0995|0.0550534|107.15|
|dx moved|combo|0.9352|1.8875|0.0550534|107.15|
|dx moved|refresh|0.8461|2.2902|0.0550534|107.15|
|dx moved|repeat|0.8975|1.8194|0.0550534|107.15|
|vk kitchen|plain|46.4417|51.6133|1.0785047|651.61|
|vk kitchen|direction|46.9477|51.7670|1.0785047|651.61|
|vk kitchen|digits|44.7701|50.8051|1.0785047|651.61|
|vk kitchen|fresh|47.7910|52.5522|1.1517710|651.61|
|vk kitchen|history|45.9229|48.3601|0.9341951|651.61|
|vk kitchen|combo|45.8046|48.6426|0.9341951|651.61|
|vk kitchen|refresh|44.2393|46.5165|0.9341951|651.61|
|vk kitchen|repeat|45.2472|52.3024|0.9341951|651.61|
|vk moved|plain|2.2995|4.1778|0.0551012|128.86|
|vk moved|direction|2.6732|5.1825|0.0551012|128.86|
|vk moved|digits|2.0379|3.4155|0.0551012|128.86|
|vk moved|fresh|1.9969|4.1060|0.0551140|128.86|
|vk moved|history|1.9070|4.3173|0.0550566|128.86|
|vk moved|combo|2.1107|4.1759|0.0550566|128.86|
|vk moved|refresh|2.1762|3.4688|0.0550566|128.86|
|vk moved|repeat|2.0115|3.3511|0.0550566|128.86|

## 判定と再現

Kitchenの2 sppバッチ用にDXRはhistory、Vulkanはdigitsをselectedに採用。通常レンダラーや前回の8 spp設定は変更しない。選定後の単独確認は22.349と45.728 msで、それぞれ選定時の画像ハッシュと一致。動的はDXRで悪化し、VKではplainが初回2巡平均1.960 msから対照時2.639 msに変動したため、両APIのplainを維持。

分類のみの画像は全てplainと一致。historyとcomboも同一。KitchenのhistoryとrefreshはDXRで28画素、VKで29画素だけ異なり、MSEの低下を履歴単独の効果とは判断できない。DXRの同一格子対照では22.396→22.059 ms、VKでは44.239→45.247 ms。Kitchenでplain→historyの平均絶対誤差はDXR 0.25097→0.25038、VK 0.25054→0.24993。単一の高輝度画素が二乗誤差総和の7～9%を占めるためMSEだけで一般化しない。

[DXR](measurements/frame-dx.json)・[対照](measurements/frame-dx-control.json)、[VK](measurements/frame-vk.json)・[対照](measurements/frame-vk-control.json)。前回と同じ実行環境で experiments/renderer-performance/frame_grid.py を build、controls、dx、vk、verify dx、verify vk、report、selected dx kitchen、selected vk kitchen の順で実行。CPUの境界試験は tests/grid_wave_math.py。初回計測後に1024画素未満の履歴を無効化し、repeatで対象解像度のハッシュを確認した。

## 追加の参照先

[sources.json](sources.json)のreference_pagesに5件を登録。GitHubは今回READMEの概要を確認したリポジトリを更新チェック対象にも追加。コード移植・測定は未実施。ブログとプロフィール自体は手動確認。

- [jbikker](https://github.com/jbikker) — tinybvhの構築・探索、lighthouse2のキュー設計。
- [diharaw](https://github.com/diharaw) — area-light-shadowsの半影、hybrid-renderingの履歴管理。
- [Yining Karl Li](https://blog.yiningkarlli.com/) — Hyperionの制作事例と光輸送。
- [Ingo Wald](https://github.com/ingowald) — optix7courseと新しい講義の交差処理・データ配置。
- [Tungsten](https://github.com/tunabrain/tungsten) — オフラインの材質と積分器を参照候補とする。
