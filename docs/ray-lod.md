# 間接拡散レイの LOD

DXR の通常の inline 経路と Vulkan の通常の direct-shadow 経路で、既存コマンドに `--ray-lod balanced` を追加する。Vulkan は `--indirect-bounces 4` を併用する。既存の paired RR と併用不可。CPU、専用 Wavefront、形状の LOD は対象外。

|設定|抽選開始（一次面から出る時を1）|生存率下限|係数|
|---|---:|---:|---:|
|off（既定）|なし|1|なし|
|quality|3|0.75|2|
|balanced|2|0.50|1.25|
|fast|1|0.25|1|

通常の拡散面で、経路重みの最大成分（DXR は屈折補正、Vulkan は経路数の正規化を戻す）の平方根に係数を掛け、下限と1の間に制限する。生存率を 2⁻²³ 単位で切り上げ、生存時はその確率で残りの重みを割る。条件付き一様抽選なら期待値を保存する。放射輝度の上限は使っていないため、最終画素の誤差保証はない。鏡面・屈折イベントでは抽選しないが、手前の拡散面で経路全体が終了する場合はある。

## 確認方法

RTX 4070 Ti、Release、320×180。リポジトリ直下で `python experiments/renderer-performance/room_ray_lod.py`。変換済みの両室 small.rt と build-hybrid-preview-{dxr,vulkan} が必要。DXR は4 spp、最大深度5、Vulkan は面光源2標本、間接4経路、4バウンス。各6パスの GPU 計測値を往復2回で平均。DXR の gpu_dispatch_ms と Vulkan の workload_ms は範囲が異なる。線形RGBの MSE は各 API の既定32パスとの比較で、標本が重なるため独立参照ではない。短時間の動作試験であり、同画質の高速化は未確認。

各欄は GPU ms / MSE。

|API / room|off|quality|balanced|fast|
|---|---:|---:|---:|---:|
|dxr-bathroom|16.93 / 1.00900|15.56 / 1.02880|12.99 / 1.07953|11.02 / 1.21007|
|dxr-kitchen|13.90 / 0.07100|11.68 / 0.07498|10.39 / 0.08678|10.51 / 0.09895|
|vulkan-bathroom|208.01 / 0.87503|188.16 / 0.87524|187.95 / 0.88188|177.76 / 0.98855|
|vulkan-kitchen|333.78 / 0.14378|310.80 / 0.14402|313.64 / 0.15151|290.95 / 0.14518|

[生データ](measurements/ray-lod.json)

サブ研究 4704b14 の rendering/131、proof/55、sampling/55 と Issue 22 を確認。負荷の重なりや履歴の陳腐化で方式の優劣が変わるため、この試験では自動選択を導入せず設定を固定した。

## フルHDの材質とテクスチャ LOD

通常の描画コマンドに `--shader-lod --texture-lod --ray-lod quality` を追加する。各指定は独立で既定は全て無効。形状は不変。深度3以降の通常の拡散面で直前が非デルタの場合に近似する。粗い反射経路は非デルタになり得る。

- DXR の shader は法線マップ評価を省く。texture は深い経路のアルベドの円すい幅計算を固定 mip 1 に置き換える。元の mip が1を超える場合は細かくなる。中立法線や白の代替層は全深度で省く。再正規化の有無で丸め差が出る。
- Vulkan の shader は全頂点の法線と幾何法線の内積が 0.99999 を超える三角形を UV 密度の符号ビットで識別し、無地なら頂点属性の取得と補間を省く。texture は mip 列を追加転送して固定 mip 1 を参照する。既存の `--mipmaps` 指定時はその投影幅フィルタを優先する。全段の確保には正方形の大きい画像で約33%の追加テクセルが必要。
- どちらも材質の変更は近似で、レイ抽選の重み補正では元に戻らない。法線やテクスチャが細かいシーン、時間方向の安定性、CPU・Mitsuba との一致は未検証。

### 1920×1080 での比較

RTX 4070 Ti、Release、同じ静止カメラ、seed 42。上記の標本数と深度で2パスを累積、参照は既定8パス。GPU時間は2パス合計の ms。既定、ray quality、全併用は往復2回平均、材質＋テクスチャのみは1回。構築、追加転送、PNG 出力を含まない。API間は光輸送と計測区間が異なる。Vulkan の窓周辺の黒い領域は既定でも見られる。

|API / room|既定|ray|材質＋テクスチャ|全併用|線形 MSE 既定→全併用|表示 RGB 平均絶対差 /255|
|---|---:|---:|---:|---:|---:|---:|
|DXR Bathroom|70.67|63.30|68.04|67.99|1.146587 → 1.173082|7.748|
|DXR Kitchen|79.03|77.50|95.01|90.06|0.211933 → 0.232043|8.298|
|Vulkan Bathroom|719.97|715.68|647.52|626.95|2.395318 → 2.396004|0.815|
|Vulkan Kitchen|513.49|470.49|334.85|426.43|1.071495 → 1.072101|0.633|

Vulkan は両室で ray 単独より全併用が短い。DXR は両室で ray 単独より遅く、Kitchen は既定よりも遅い。Kitchen の DXR 既定だけでも 64.76〜93.30 ms と振れ、参照と試験の標本も重なるため同画質の速度改善は未確定。既定化は保留。

`python experiments/renderer-performance/room_detail_lod.py` の後に `python experiments/renderer-performance/room_lod_review.py` を実行。out/transport に各画像と左右の比較を保存。表示は x/(1+x) の後に 1/2.2 乗。[各回と単独設定の測定値](measurements/detail-lod.json)。

サブ研究 3ca1571 の rendering/132、proof/56、sampling/56 と Issue 22 の追記も確認。負荷変動時の予測誤差、再計測の費用が残る。今回の短い静止試験から履歴による自動切替の優位は判断しない。

## シーンと GPU ごとの自動選択

リポジトリ直下で次の共通ランチャーを使う。DXR と Vulkan の既存の実行ファイル、上記と同じビルド配置、Python、NumPy、Pillow、変換済み 1920×1080 の室内シーンが必要。出力は PFM と同名の PNG。個別の exe の既定動作は変更しない。

```powershell
python experiments/renderer-performance/auto_lod.py dxr out/interiors/kitchen/kitchen.rt out/kitchen-auto.pfm
python experiments/renderer-performance/auto_lod.py vulkan out/interiors/bathroom/bathroom.rt out/bathroom-auto.pfm
```

- 初回は参照8パスと、既定・shader・texture・両者・ray quality・全併用の2パスを往復比較。線形 MSE が既定比 +1% 以内、既定との表示 RGB 各成分の絶対差が平均1、99パーセンタイル8以内（255段階幅）を条件にする。単一 seed の経験的な判定で、局所誤差保証はない。
- 往復とも既定より短く平均5%以上短縮した候補から最速を選ぶ。さらに既定と候補を逆順含めて再測定し同じ時間条件を要求。落選時は既定。6候補の再測定12回を4回に絞る代わりに次点を取り逃す。
- out/transport/lod-profiles に24時間保存。GPU名・UUID・ドライバ、API、バイナリ・シェーダー・スクリプト・シーン本体、OBJと画像のパス・サイズ・更新時刻を照合。nvidia-smi で1台に絞れない場合や未知のシーン命令ではキャッシュしない。負荷変化や同サイズ同時刻の素材置換には `--refresh`。静止室内の固定プリセット専用で、動画・他GPUは未検証。

### RTX 4070 Ti、ドライバ621.47、前節と同じフルHD条件

[全試行](measurements/auto-lod.json)。metrics は選定、validation.auto は暫定候補、final_ms は再確認後に別プロセスで各1回測った GPU ms。既定に戻った場合にも独立に実行したため時間が揺れる。画素は選択した設定と完全一致した。

|対象|暫定→確定|既定|全併用|自動|全併用→自動の線形 MSE|
|---|---|---:|---:|---:|---:|
|DXR Kitchen|texture→既定|81.22|88.66|81.34|0.232043 → 0.211933|
|DXR Bathroom|既定→既定|87.83|88.06|88.12|1.173082 → 1.146587|
|Vulkan Kitchen|texture→既定|409.74|357.27|486.36|1.072101 → 1.071495|
|Vulkan Bathroom|両者→両者|650.95|503.19|537.49|2.396004 → 2.395432|

DXR Kitchen は全併用の表示差 p99 が103で失格。texture は暫定で平均87.83 ms 対111.83 ms、再確認で90.43 ms 対83.76 ms と逆転。Vulkan Kitchen は往路406.52 ms 対400.50 ms で見送り。全併用の方が速い条件もあり、保守的な選択が常に最速とは言えない。Vulkan Bathroom は確認時も平均548.85 ms 対624.46 ms。負荷の推移を分離できず、長期の短縮率は未確定。

`python experiments/renderer-performance/room_auto_lod.py` で再測定し out/transport に既定・全併用・自動の順で原寸比較を作る。今回の測定は同じビルド・seed の前節の参照PFMを再利用。12回の選定だけで壁時計16.3〜58.8秒を要した。参照と確認の費用は別途必要。初回の単発レンダリングを速める用途には向かない。サブ研究は 3ca1571、Issue 22 まで更新なし。研究132の再計測費の問題を踏まえ、予測と再確認を別に記録した。
