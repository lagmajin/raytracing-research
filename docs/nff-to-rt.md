# Haines NFF のシーン入力

`tools/nff_to_rt.py` は Eric Haines の Neutral File Format の静的サブセットを、CPU・DXR共通の `.rt` シーンへ変換します。WorldToolKitの同名NFFとは別形式です。

```powershell
python tools/nff_to_rt.py scene.nff scene.rt --light-size 0.05 --light-radiance 20
```

viewpoint、背景、点光源、fill、球、凸で平面のポリゴン、円錐・円柱の側面に対応します。円錐・円柱は `--cone-segments`（既定32、3〜512）で指定した平面三角形に近似し、NFFと同じく端面は生成しません。負の半径による内面指定は未対応です。NFFの垂直画角は最上・最下画素の中心間の角度なので、画像の端を基準にするレンダラーの水平画角へ解像度とアスペクト比を使って変換します。縦1画素では中心間の角度が定義できないためエラーにします。視点のhither近クリップは検査しますが適用しません。

NFF点光源は指定位置に下向きの正方形面光源として近似します。辺の長さは `--light-size`、放射輝度の係数は `--light-radiance` です。点光源と影・距離減衰・明るさは一致しません。背景は環境放射に変換されるため、背景だけでなく物体の照明にも影響します。fillの `RGB × Kd` は拡散色に変換します。Phong鏡面項は再現せず、使われている場合は警告します。出力は元形式の片面描画と異なり両面で交差します。

透明材質、polygon patchの補間法線、拡張構文は未対応でエラーにします。ポリゴンは凸・平面でなければ拒否します。変換先の既存ファイルは `--force` なしで上書きせず、変換失敗時も保持します。

形式の基準: [Haines Neutral File Format](https://paulbourke.org/dataformats/nff/nff1.html)。
