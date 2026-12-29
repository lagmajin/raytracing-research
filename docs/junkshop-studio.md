# Junkshop の静止画とキュー選定

RTX 4070 Ti、Windows Release、1920×1080、深さ4、適応あり。Blender 4.3 の Junkshop main.blend（3,148,725 三角形）から出力。リポジトリのルートで bpy が使える環境から実行する。DXR と Vulkan の Release 実行ファイルと Wavefront シェーダーは事前ビルドする。

```powershell
python experiments/renderer-performance/blender_geometry.py main.blend out/interiors/studio/studio.rt --studio
python experiments/renderer-performance/studio_auto.py dxr out/interiors/studio/studio.rt out/transport/d.pfm --spp 8
python experiments/renderer-performance/studio_auto.py vulkan out/interiors/studio/studio.rt out/transport/v.pfm --spp 8
python experiments/renderer-performance/studio_finish.py main.blend oidnDenoise.exe out/transport/d.pfm out/transport/v.pfm
```

--studio 出力は .wfl とアトラスを伴う専用形式で、両 API の --path-studio と組にする。Principled の画像、2点ランプ＋Mix の一部、発光、粗さ、金属、SSS を512角の各区画に格納。3,093,501三角形に割当。発光の範囲、金属の二値化、UVのにじみと同材質近傍への再交差による肌の近似には限界がある。ランダムウォークや任意のノードグラフの再現は未対応。点7灯は半径ゼロ、面10灯は矩形で直接サンプルし、器具用の仮の発光板は作らない。ノード付き光源は対象外。円形薄レンズ約25 mm、f/0.2、合焦距離8.73。左壁の青い光、顔の照度、前景ぼけはまだ不足。

## キュー別 GPU 時間（ms）

上限8 spp。各方式を順方向と逆方向で測定。DXR gpu_dispatch_ms、Vulkan workload_ms。別プロセスで実行し、起動、構築、保存、CPUデノイズ等は含まない。API間の計時範囲は同一と仮定しない。

|API|局所|全画面|全画面＋一次圧縮|局所48 spp（1回）|
|---|---:|---:|---:|---:|
|DXR|180.67 / 138.79|159.30 / 152.63|214.72 / 152.20|878.01|
|Vulkan|991.65 / 989.14|1104.31 / 1003.51|1142.52 / 1012.79|4586.58|

各方式の最終PFMを局所と照合。DXR一次圧縮だけ線形MSE 1.25e-16、簡易表示最大差1階調。他は差ゼロ。実測ログに選定規則を適用すると双方局所。DXR全画面は順位が逆転した。固定局所に対する高速化は未確認。旧材質との時間比較は光源・交差回数が違うため分離する。

Python 側で初回6枚を描き、局所比で往復とも3%以上短縮し、線形MSE 1e-10以下かつ簡易表示差1以下なら候補にする。中央値で選び画像を再使用。GPU、ドライバ、入力、バイナリ等で24時間キャッシュし --refresh で再測定。初回はシーンも6回読み直し、再利用時もハッシュ費用がある。フレーム内切替ではない。単発は --path-wave --path-adaptive --path-studio で固定が安い。選定・棄却・キャッシュは python tests/studio_auto.py で模擬試験。実機は各方式の個別実行。両APIで tests/path_wave.py 通過。

Cycles OptiX 8 spp の既存参照PNGに対する表示RGB MAE（0–255）。自作側は CPU OIDN 2.5.1 とシーンの色管理を旧版にも適用。旧8 → 新8 → 新48 は DXR、Vulkan とも39.81 → 22.42 → 21.54。参照自体も低標本で、デノイズ差込み。物理的な正しさの証明ではない。

sub1 289f1d8 までの rendering 149–152、proof/sampling 73–76 と Issue 22 を確認。監査更新の共有、打ち切り、次回判定の予約は管理費と残り判定数に依存する。今回の少数の実測候補には合成列の費用仮定を流用せず、予約処理は保留。作業先最新 Issue 84 の経路再利用はこの比較に追加していない。
