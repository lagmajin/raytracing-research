# 通常描画の適応一次レイと影・継続レイの同時圧縮

DXR と Vulkan の静止画 Wavefront 用。従来の `--path-global` には交差後の材質、影、間接光の間接実行が既にあった。新しい `--path-stream` はこれを含み、影と継続を同時集計する。`--path-adaptive` と組み合わせると、最短5標本で停止できるため6標本目から統計更新を独立させ、未収束画素の番号を詰めて一次交差も間接実行する。最終統計更新・表示処理は全面。通常の単一カーネル経路、カメラ移動中のプレビューには適用しない。

- 未使用だった最終バウンスの継続用ヘッダと、画素別キューの第4成分を次の一次レイに使う。追加の画面サイズのバッファは不要。DXR は ExecuteIndirect、Vulkan は vkCmdDispatchIndirect。CPU に件数を戻さず、0件なら後続を起動しない。
- 64スレッドで影を1、継続を256として共有整数に加算し、各バイトから別々の順位を得る。二列への予約は別々。1光路あたり各1本までで桁上がりしない。元画素番号で乱数・出力先を決める。
- 生存率が高いと統計の独立起動と再読込の費用が残る。既定動作は維持し、新方式は明示指定のみ。奇数寸法、空、圧縮、適応、分離を tests/path_wave.py で両 API とも確認した。

## 測定手順

RTX 4070 Ti、Release、1920×1080、最大8 spp、深度4、各方式で同じ適応判定。各シーン・APIで局所→全画面→新→新→全画面→局所の順に別プロセスで起動し、GPU 描画タイムスタンプの各2回平均を比較。読込・AS構築・保存は除外。Vulkan は workload_ms、DXR は gpu_dispatch_ms で、API間の速度比較には使わない。複数シーンの準備と一部測定が並行したため負荷変動が大きい。優位性の統計的な確定には追加測定が必要。

```powershell
python experiments/renderer-performance/room_path_stream.py kitchen bathroom junkshop
```

## Blender Junkshop

[Blender Open Data メタデータ](https://opendata.blender.org/benchmarks/metadata/) の [配布アーカイブ](https://download.blender.org/release/BlenderBenchmark2.0/scenes/junkshop.tar.bz2) と SHA-256 f5515a21a1337b908212d8d76733530df83014464a24c585ab7b96000da0cdce を照合。アセット・画像はローカルのみ。公式スコアではない。

```powershell
$bpy='out/bevel-env/Scripts/python.exe'
$scene='out/junk-data/junkshop/main.blend'
& $bpy experiments/renderer-performance/blender_geometry.py $scene out/interiors/junkshop/junkshop.rt --nodes
& $bpy experiments/renderer-performance/blender_geometry.py $scene out/interiors/junktex/junktex.rt --base-color-fallback
& $bpy experiments/renderer-performance/blender_reference.py $scene out/transport/junkshop-cycles.png --samples 8
```

速度比較は最初の --nodes 入力（3,148,725三角形、未対応の材質はビューポート色）。別途 --base-color-fallback で、粗さ等の入力が未対応でも Principled の色を拡散材質として残し、画像を最大512画素に間引いた。2,415,178三角形に25マップを適用。テクスチャ入力の新方式単発は DXR 207.775 ms、Vulkan 582.393 ms。Blender 4.3.0 Cycles OptiX 8 spp、深度4、OptiX デノイズありは読込後から PNG 保存まで6.870秒。計測区間・シェーダー・表示変換が異なる。自作版では矩形の面光源のみ近似し、点光源や発光表示、複雑な色合成、カメラから見えない光源、背景・被写界深度の再現は不完全。上部の明るい板や人物の色に大きな差が残る。

## 参照研究

サブ研究 141〜148 と proof・sampling 65〜72、Issue #22、#27 を確認。142の混在負荷の交互比較を参考に測定順を反転し、146のイベント検査の失敗例と同様に抽出を含めた全体時間で判断した。監査確率・転送リング・148のビット共有は光路の乱数には適用していない。#27の固定平面の移動遮蔽物は専用の影形状を前提とし、今回の通常BVHには適用外。

## 測定結果

[全試行](measurements/path-stream.json)。最大差と表示差は局所版との比較。浮動小数点の演算順に依存する微差があるため、最初の DXR Kitchen で完全一致の検査が失敗した後、線形 MSE 1e−10 未満、表示最大1階調以下に変更して記録した。

|対象|局所 ms|全画面 ms|新 ms|全画面比短縮|HDR 最大差|表示差のある成分数（最大）|
|---|---:|---:|---:|---:|---:|---:|
|dxr-bathroom|180.10|174.06|164.14|5.7%|1.3351e-05|4|
|dxr-junkshop|210.15|402.34|240.77|40.2%|3.8147e-06|5|
|dxr-kitchen|144.51|137.40|162.48|-18.3%|4.7684e-06|3|
|vulkan-bathroom|789.57|660.02|732.02|-10.9%|0|0|
|vulkan-junkshop|408.18|462.01|403.73|12.6%|0|0|
|vulkan-kitchen|412.03|506.66|482.12|4.8%|0|0|
