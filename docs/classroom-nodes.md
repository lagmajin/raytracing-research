# Classroom の材質グラフと窓の光

Windows、Blender Python 4.3、RTX 4070 Ti、Vulkan Release、OIDN 2.5.1 CUDA。既存の [常駐実行](room-filter.md) と同じ公式 Classroom、1920×1080、64 spp、Standard、焦点と絞りは元シーン。旧版は --warm-room。新規設定は明示指定する。

```
python experiments/renderer-performance/check_blender_surface.py
python experiments/renderer-performance/blender_geometry.py main.blend room.rt --cycles-room
python experiments/renderer-performance/classroom_vk.py room.rt room.png --frames 64 --resolve cuda --standard --bounces 4
```

先頭2行は bpy 4.3 を含む環境で実行。8バウンスの比較は最後の引数を8にする。深い経路は単一間接サンプルのフルレイ常駐 resolve 専用。通常の4スロット刻みの経路乱数キーが別パスと重なるのを避け、固定長履歴やAOVとの併用も禁止した。

## 何を読み込んだか

- 汎用 --nodes は有効な Material Output から辿る。Principled の Base Color、Roughness、Metallic、Transmission Weight、IOR、Coat Weight と Coat Roughness の一部を既存の材質に近似する。金属は0.5以上でGGX、透過は0.99以上で理想ガラス、普通の誘電体は varnish。粗さの二乗に下限0.125。金属と誘電体の連続混合、粗い屈折、法線、発光、SSSは再現しない。RGB、Value、一部のMath、Mix Color、画像の乗算、Diffuse と Glossy の定数混合に対応。画像は既存のアクティブUVで読み、任意の座標変換は再現しない。未対応グラフは従来の代理材質へ戻す。矩形面光源の非ノード版と曲線のメッシュ化も追加。
- Classroom には Principled がなかった。別の .blend の立方体で Principled の読み込みから矩形照明下の Vulkan 描画まで確認。ノード接続テストでは金属、透過、画像乗算、未対応モードを確認。
- --cycles-room は旧式の教室専用。机のRGB、床画像、ブラインド、ガラスを読み、机の金属、床、天井、窓枠、扉などは代理材質とシーン別の反射率補正を併用。廊下灯は下向きの小面光源で近似。窓上部の小ガラスは元のIOR 1.45を使用。
- 右窓は透明と発光を表裏で切り替えるポータル。別の空のBlenderシーンで Hosek-Wilkie、反射方向、RGB曲線、彩度、発光強度を512×256の線形HDRに焼き、倍率0.56で環境マップとして使った。教室の形状は焼き込まない。全ミス方向で同じ環境を見る近似で、左右個別のポータル判定や厚板ガラスの二重反射はない。太陽は元の方向・角径・強度15と5800 K近似色の等立体角の矩形。元のエリア補助灯や全ノードは再現していない。

## 実測

[測定値](measurements/classroom-nodes.json)。5バッチの最後3回の中央値。描画はGPUタイムスタンプ、デノイズは同期呼び出し。準備、空の事前生成、平均処理、保存は別。旧版は直前の測定を再利用。実行間の負荷変動あり。

|設定|描画 ms|OIDN ms|全体|天井|机周辺|窓周辺|
|---|---:|---:|---:|---:|---:|---:|
|従来4|797.07|14.48|36.24|21.61|35.30|56.84|
|新4|863.39|14.56|31.84|16.70|28.32|53.31|
|新8|1880.62|15.64|31.81|16.55|28.43|53.05|

誤差はCycles 64 sppとの8bit RGB RMSE。左上原点、右下を含まない矩形で天井 (200,0)–(1300,180)、机 (60,670)–(1040,980)、窓 (1560,0)–(1920,640)。同じ画角で校正しており汎化保証はない。初期の床ゲイン0.98と空倍率1.12などの組み合わせは42.74に悪化。ブラインドを暗くする試行も44.23まで悪化。最終的に4バウンスを推奨。8バウンスで全体の差は小さく、机は少し悪化した。元のCyclesも有限標本であり、これは輸送積分の真値に対する誤差ではない。

sub1 は cb3ac4e から差分なし。
