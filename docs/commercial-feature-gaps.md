# 商用レンダラー機能の差分調査

V-Ray、Redshift、Arnold の公式資料を参照し、このリポジトリの現状から次に着手しやすい機能を整理したメモ。商用製品は DCC 統合やバージョンによって機能差があるため、ここでは機能の存在を参照し、同等性・性能同等性は主張しない。

## 優先度の見方

- **P1**: 既存の出力・CPU/DXR機能をつなぎ、実制作で扱いやすくする。
- **P2**: 合成やサンプリングの信頼性を上げる。既存機能を置き換える前に小さく検証する。
- **P3**: 時間依存のシーン表現など、データモデルの拡張が必要。

## 差分

| 優先 | 分類 | このリポジトリにあるもの | 主な不足 | 次の実装候補 |
|---|---|---|---|---|
| P1 | AOV出力・合成 | CPU `rt_aov` は深度、位置、法線、アルベド、UV、primitive/material ID、および格子サンプルによる疎な object coverage を出力する。CPU/DXR beauty と同じ標本から denoise guide と emission AOV を作れる。DXR probe 7 は中心レイIDをCPUと同じscene順へ戻す。`tools/export_exr.py` はfloat AOVとIDのmulti-channel EXR変換を受け付ける。 | Cryptomatte互換のIDハッシュ、複数coverage層、manifest/filterの組は未実装。EXRはIDをhi/lo float32に分けるためIDあたり2 channelを要し、実OpenEXR round tripは依存ライブラリのない環境で未確認。deep pixelの複数交差記録もない。 | Mitsuba/OpenEXRありの環境でEXR round tripを確認し、channel typeとalpha規約を固定する。Cryptomatte相当は既存の格子coverageと別の機能として、複数寄与・manifest・透明面の扱いを検討する。 |
| P1 | Render region | CPU/DXR の `--region X Y WIDTH HEIGHT` がfull-frame座標とseedを保つ。`--region-output crop` はCPU/DXR beautyとdenoise albedo/normal PFMをROI寸法で書き、JSONにcrop原点とcanvas寸法を記録する。CPU `rt_aov` crop は6 PFM、ID、object coverageのindexを同じROIへ切り出す。DXR probe 7 cropもbeauty PFM、64-byte raw AOV、primitive/material IDを切り出す。CPUでは全画面の25%を描く条件でJSON render_msが3.54倍短く、primary rayは正確に75%減った。 | CPUはedge-pilotとmotion-render、DXRはLight Mix、environment NEE、temporal、wavefront、spectralなどmode固有制御との併用を拒否する。crop出力はemission AOVとspectralが未対応。render buffer自体はfull canvas。 | crop output contractをemission AOVまたはspectralへ広げ、full-frame seed・region parityとsidecar寸法を個別検証する。large-scene setupが支配する場合のend-to-end計測も追加する。 |
| P1 | Render queue | `tools/render_queue.py` はJSON manifestからCPU/DXRの独立ジョブを順次実行し、全入力を事前検証、出力衝突を拒否、状態とハッシュを持つレポートを逐次原子的に更新する。`--resume` は完了PFM/JSONをハッシュ検証して飛ばし、未完了かつ出力なしのjobだけ再試行する。 | 再開fingerprintはroot sceneとrendererで、include先や外部assetを再帰追跡しない。途中出力は自動削除せず手動確認までresumeを拒否する。並列スケジューリング、GUI連携、複数出力モードもない。 | root sceneだけでなく依存scene/assetを再帰fingerprint化し、jobごとの途中出力を安全に片付ける回復規約を定義する。 |
| P2 | Sampling | spp 固定の経路追跡が基本。`--sample-budget` の pilot 実験はあるが適用範囲に制約があり、既定の production sampler として確立していない。 | ノイズ基準で画素ごとの最小/最大サンプル数を制御する汎用 adaptive sampler、収束/サンプル数の診断 AOV、時間的に安定したサンプリングは不足。 | まず CPU で min/max spp と誤差推定器を分離して実験し、固定 spp の参照画像に対する誤差・レイ数・時間を記録する。sample-count/variance AOV を追加。再構成フィルターがある場合は画素ごとのサンプル密度を扱い、単純停止がフィルター重みを壊さないことを確認後に DXR へ移す。 |
| P3 | Motion | `--motion` 系には球の変換、BVH refit/reuse などの研究経路がある。これは時間変化するジオメトリ処理の基礎実験。 | 任意メッシュ・カメラを shutter interval 内で評価する一般的な motion blur、および合成用 motion-vector AOV は別機能として見当たらない。現在の sphere motion/refit は motion blur ではない。 | まず評価時刻を持つカメラ/primitive transform と shutter 設定を定義。時間サンプルの統合と可視性変化を CPU で実装し、単純な解析シーンで静止・線形移動・回転を比較する。その後に motion-vector AOV を定義し、変形メッシュを扱う場合の履歴/対応点規約を明記して DXR に展開する。 |

## 参照した公式資料

### AOV、合成、ライト分解

- [Arnold AOVs](https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-output-aovs/arnold_user_guide_ac_output_aovs_ac_aovs_html.html) — depth、position、motion vector、ID などの AOV。
- [Arnold Cryptomatte](https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-shading/arnold_user_guide_ac_shading_ac_cryptomatte_shader_html.html) — EXR、manifest、複数 ID 層を伴う matte 出力。
- [Redshift AOV Manager](https://help.maxon.net/c4d/2026/en-us/Content/html/Redshift_AOV_Manager.html) と [Introduction to AOVs](https://help.maxon.net/c4d/en-us/Content/html/Intro%2Bto%2BAOVs.html) — 統合 AOV、light group、custom AOV、layered/deep EXR。
- [Redshift Cryptomatte](https://help.maxon.net/r3d/maya/en-us/Content/html/Cryptomatte.html) — object/material/attribute matte と multi-channel EXR。
- [V-Ray Render Elements](https://documentation.chaos.com/space/VMAYA/111738952/Render%20Elements) — render elements、Light Select、LPE、MultiMatte、Object ID。
- [V-Ray Light Select](https://docs-chaos.atlassian.net/wiki/spaces/VMAYA/pages/111739224) と [Light Path Expressions](https://docs-chaos.atlassian.net/wiki/spaces/VMAYA/pages/111739516/Light%2BPath%2BExpressions) — 灯具別寄与と光路イベント別の分解。
- [V-Ray Cryptomatte for Blender](https://docs-chaos.atlassian.net/wiki/spaces/VBLD/pages/117637514) — multi-channel EXR と複数の matte 種別。

### Region、sampling、motion

- [V-Ray Standalone command-line options](https://docs-chaos.com/space/VNS/pages/115605774/V-Ray%2BStandalone%2BCommand%2BLine%2BOptions) — crop rectangle の指定。
- [Redshift Render View](https://help.maxon.net/r3d/maya/en-us/Content/html/Render%2BView.html) と [command-line tool](https://help.maxon.net/r3d/maya/en-us/Content/html/The%2BredshiftCmdLine%2Btool.html) — render region、crop 指定、AOV preview。
- [Arnold Adaptive Sampling](https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-render-settings/ac-sampling/arnold_user_guide_ac_render_settings_ac_adaptive_sampling_html.html) — per-pixel min/max、threshold、フィルターとサンプル密度の注意。
- [Redshift Advanced Sampling](https://help.maxon.net/r3d/maya/en-us/Content/html/Sampling%2B-%2BAdvanced.html) — min/max と noise threshold を使う自動サンプリング。
- [Redshift Integrated AOVs](https://help.maxon.net/r3d/cinema/en-us/Content/html/Integrated%2BAOVs.html) — motion vector AOV と motion blur 設定の関係。
- [Redshift EXR Topics](https://help.maxon.net/r3d/maya/en-us/Content/html/EXR%2BTopics.html) — layered EXR と deep EXR の用途・容量上の性質。

## 実装順の提案

1. **Render queue**: 独立したCPU/DXRジョブを逐次実行するmanifestとreportを追加。resumeは完了jobのハッシュ検証と未完了jobの再試行を行う。依存assetの再帰fingerprint、並列化、複数出力モードは未対応。
2. **Render region crop output**: beautyとdenoise guideに実装済み。emission AOV/probe 7へ拡張する際は画素寸法と座標原点を再検証する。
3. **EXR runtime検証とAOV契約**: 複数環境でID round tripを実行し、channel type、線形値、miss sentinel、座標向きを明文化する。
4. **Cryptomatte相当のcoverage**: object/materialキー、複数寄与、manifest、alpha/透明面の扱いを小さく設計する。既存の規則格子coverageをCryptomatteと呼ばない。
5. **Adaptive samplingの実験**: CPUのsample-count/variance診断から始め、画質とコストを固定sppと比較する。合格条件を決めてからDXR対応する。
6. **Motion vectors、その後motion blur**: vectorのスクリーン空間規約を先に定め、実際のshutter積分とは別々に検証する。

比較報告では理論上のレイ削減、実測時間、誤差画像、メモリ増分を分ける。特に multi-channel EXR は出力形式の改善であり、それ自体でレンダリングが高速化するとは限らない。Adaptive sampling と motion は画質条件・サンプル配置・フィルターに依存するため、機能名だけで完成度を判断しない。
