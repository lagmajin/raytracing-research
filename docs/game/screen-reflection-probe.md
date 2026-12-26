# Issue #56: 画面空間反射の失敗例

`experiments/game/screen_reflection_probe.cpp` は、2D直交投影の固定された線分シーンを使う幾何学的反例です。カメラ可視深度を一定間隔で調べる簡略な画面空間交差と、全線分を解析的に検査する最近接交差を比較します。AMD FidelityFX SSR の実装やGPU測定ではありません。

- 遮蔽: レイ上の最近接物体1はカメラ側の物体2に隠れます。画面空間法はその奥の可視物体3を成功と判定します。正確な交差のパラメータは0.2、画面空間候補は0.8です。レイ方向は正規化していないため距離ではありません。
- 画面外: 正確なレイは画面外の物体4に交差しますが、画面空間法は画面境界で打ち切り、missになります。

画面空間の成功は最近接である保証がありません。missのDXRフォールバックだけでは1つ目の誤判定を修正できず、厳密な結果には追加の検証が必要です。簡略化した固定例であり、粗さ、放射輝度、実画像、複数視点、DXR/GPU時間、分類や同期の費用、画質は未測定です。既定レンダラーには導入していません。

再現例: `c++ -std=c++17 experiments/game/screen_reflection_probe.cpp -o screen_reflection_probe`、続けて `./screen_reflection_probe`。期待出力は `hidden: exact_id=1 t=0.2 screen_id=3 t=0.8` と `offscreen: exact_id=4 t=0.8 screen=miss` です。
