# 静止室内の特殊化と5 msの達成率

[前回の手順](room-history.md)でシェーダーと実行ファイルを再ビルドする。RTX 4070 Ti、Windows Release、静止カメラ、3840×2160の中心標本を2×2平均したフルHD 4 spp相当。各APIの前回採用版と比較。GPUタイムスタンプにAS構築、転送、表示、縮小は含まない。反復は同じ入力であり、移動中のFPSは未検証。

```
python experiments/renderer-performance/room_history.py bathroom dxr --still --train
python experiments/renderer-performance/room_history.py kitchen vulkan --still --train
python experiments/renderer-performance/check_room_history.py
python experiments/renderer-performance/room_instructions.py
```

--still は別の履歴を持つ。DXRは従来のroomprofileを基準に静止専用のroomstillを比較。時間履歴、グループ制御、配光、環境テクスチャ、布等を除外し、非対応の材質と制御はホストで拒否。VulkanはBathroomでroomtrim、Kitchenでroomprofileを基準に、一次レイの候補ごとの処理を不透明な最近接交差へ変更した。共有辺補正は残すが同距離の重複面で結果が変わり得る。--exact はこの比較基準との完全一致を要求する。

## 費用と採否

[ABBAと追加の交互測定](measurements/room-still.json)。ABBAは各起動で先頭2点を除きDXR 30枚、Vulkan 7バッチ各6枚の中央値。2起動の中央値を平均した。両順序で2%以上の短縮を要求する。候補の表示RGBは全ケースで基準と一致。

|条件|基準 ms|候補 ms|線形RGB RMSE|履歴の選択|
|---|---:|---:|---:|---|
|DXR Bathroom|6.110|4.698|9.06e-8|候補|
|DXR Kitchen|6.379|4.910|3.03e-8|候補|
|Vulkan Bathroom|3.993|3.976|0|基準|
|Vulkan Kitchen|6.806|6.634|0|基準|

DXR Kitchen の基準1回目7.249、2回目5.510 msと変動した。別のABBAではBathroom 5.939→4.368、Kitchen 5.393→3.853 ms。新旧で同じHDR値を仮定せず、最大差は順に3.81e-6、1.53e-5。

[DXR長めの測定](measurements/still-sustain.json)。room_shutter.native(room,'dxr','roomhq',128,still=True) を浴室・台所・台所・浴室の順で実行。各起動の先頭2枚を除き各252枚、中央値・P95・5 ms以内の回数は浴室4.275 ms・4.818 ms・249枚、台所3.783 ms・4.332 ms・252枚。各回の最終出力ハッシュを照合。全フレームの画像比較はしていない。

Vulkanは同じリソースで追加確認。native(room,'vulkan','roomhq',6,ray_only=True,batches=21,paired=True,variant='roomtrim' if room=='bathroom' else 'roomprofile',still=True)。先頭2組と最後の単独測定を除外。Bathroom 4.005→3.721 ms、18/18組で短縮。Kitchen 6.563→6.510 ms、13/18組。両室のHDRは完全一致。固定の1標本ループと裏面棄却を明示した試作（rejected）は最大差0.0067以上で不採用。布の分岐を削った試作（simple）はKitchenの短縮率中央値1.82%で保留。

## 診断

DXIL は85,684→25,612 B、SSA定義10,046→2,430。静的allocaは元から0。[Vulkan単独統計](measurements/room-still-stats.json)と[追加試作](measurements/room-simple-stats.json)でレジスタ数は80/72のまま。KitchenのLocal Memory Sizeは68,719,476,784→68,719,476,768だが異常な桁のため削減の根拠に用いない。内部表現0件、Nsight Graphics未導入で実シェーダーのSASSと物理スピルは未確認。

[サブ研究106](https://github.com/lagmajin/rendering-research-sub1/tree/2debad8/experiments/rendering/106-safe-portfolio)と最適化29・証明32を確認。選択費の計上を試し、子プロセス4起動合計をGPU短縮時間で割る概算を追加。DXRでは約5034枚・7559枚。ホストでの比較などは含まず、単発には高価。統計的保証や履歴の復帰費の最適化は未実装。
