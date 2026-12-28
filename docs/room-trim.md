# 影の端点と最終デノイズの費用

Windows Release / RTX 4070 Ti。静止画。再現条件は [従来の時間測定](rapid-room.md) と [Classroom](classroom-benchmark.md) を参照。

## Kitchen

rt_projected_vk をビルドし python experiments/renderer-performance/rapid_room.py --trim。roomrapid と roomtrim を交互に実行。常駐 GPU 時間、各60枚、4 spp、3840×2160 の線形平均でフルHD。CPU縮小・表示・入出力・デノイズは含まない。

- [初回](measurements/trim-room.json) 中央値 12.353 → 11.339 ms、P95 16.435 → 15.284 ms。
- [再測定](measurements/trim-repeat.json) 中央値 7.381 → 6.828 ms、P95 8.017 → 7.371 ms。どちらも5 ms以内は0枚。絶対時間の変動が大きい。
- 両端でプリミティブを識別する処理を省き、始点から1e-5、終点から max(1e-5, 距離×1e-6) を除いた区間で不透明交差を使う。短い区間では従来処理。近接面が消える可能性がある。縮小前HDR MSE 0.00010985、最大差26.05。縮小後8bit RGBの差は53画素、RMSE 0.244、最大197。プレビュー限定、既定は変更しない。
- [光源ループ展開の禁止](measurements/loop-room.json) は roomrapid の firstLight ループに GL_EXT_control_flow_attributes の dont_unroll を指定。7.477 → 7.519 ms、HDR差なし、見送り。
- sub1 4fb3249 の95・18・21は版木の独立復元の配置最適化。ここでは単一シーン常駐で復元がなく対象外。GPU時間の根拠には使わない。

## Classroom

blender_geometry.py の --warm-room で環境放射輝度を 3.7/3.8/4.1 から 5.4/4.65/3.9 に調整。木材の線形色の平均周りで偏差を1.55倍にして範囲制限、塗装と椅子の色を調整。光輸送は既存の間接4バウンス。独立した間接光精度の改善は未検証。classroom_vk.py --standard --frames 64 --oidn <oidnDenoise.exe> --device cuda。1920×1080、最後の3バッチ 789.862 / 799.575 / 805.516 ms。Cycles 64 spp 参照との表示RGB RMSE 38.34 → 36.24（CPUフィルタでも36.24）。同じ画面で調整した値。机の手前はまだ明るすぎる。

OIDN 2.5.1 RT、同一PFMを --hdr で入力し -n 5、補助画像なし。CLIのmsec、初期化とファイルI/Oを除外。CPU i7-13700KF 473.327 / 473.365 / 484.580 / 458.508 / 462.736、CUDA 42.018 / 31.391 / 31.147 / 29.804 / 29.253。両者間の線形RMSE 0.05816、最大4.91、表示RGB RMSE 0.226、最大1。単発CUDA別実行はデバイス77.89、フィルタ準備26.16、処理39.30 ms。Vulkanからの直接共有は未実装。
