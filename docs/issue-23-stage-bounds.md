# DXR 工程別時間の上限推定

Issue #23 に対し、静的 no-stats の RTX 3060 確認データから dispatch とプロセス時間を分けて集計した。Windows x64 / RTX 3060 12 GiB / driver 610.88 / DXC 1.8.2505.32 / 32 spp / depth 6。Cornell、many_lights、specular の256²/512²、各6 seed、各15 dispatch。スクリプトは既存の測定 JSON を読むだけで renderer に介入しない。

| scene | size | dispatch ms | process ms | PSO ms | AS ms | 15 dispatch / process |
|---|---:|---:|---:|---:|---:|---:|
|cornell|256|6.893|589.7|149.5|0.228|17.5%|
|cornell|512|26.856|988.7|149.6|0.227|40.7%|
|many_lights|256|4.729|572.1|160.1|0.291|12.4%|
|many_lights|512|19.346|929.1|155.0|0.297|31.2%|
|specular|256|7.866|662.2|160.8|0.232|17.8%|
|specular|512|28.836|1114.8|166.2|0.230|38.8%|

PSO 初期化は約150〜166 ms、AS 構築は約0.23〜0.30 ms。プロセス全体は起動、PSO、AS、dispatch、読み戻しと保存を含む。15回のdispatch時間を process_ms で割った割合は概算であり、GPU timestamp と壁時計に重なりがあるため厳密な Amdahl 分解ではない。小解像度ほど起動/PSO が支配し、大解像度ほど GPU dispatch の比率が上がる。

単純な算術上、dispatch を半分にしてもプロセス時間の最大削減は小解像度で約6〜9%、大解像度で約16〜20%。実際には待ち合わせや CPU 提出との重なりがあるため、これは実測改善ではなく粗い上限指標。静的 no-stats 自体は常駐 GPU dispatch を約3〜7%短縮したが、これは統計経路を静的に除いた既知の小さな例であり、広い renderer 高速化を示さない。

次の候補は高解像度で影レイと材質処理の各パスを独立に toggle する DXR dispatch probe。統計カウンターでは特定パスの時間を特定できず、GPU occupancy / shader instruction breakdown もこの測定では取得していない。shader を大きく書き換える前に、費用の大きい経路を切り分ける必要がある。別の GPU への一般化も未確認。

[算出値](measurements/dxr3060-stage-bounds.json)。再計算: `python tools/analyze_dxr3060_stage_bounds.py`。
