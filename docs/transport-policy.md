# 住宅シーンの光輸送方式の比較

[常駐描画の結果](transport-sweep.md) / [時刻計測・画質・計数](measurements/transport-sweep.json) / [影の領域判定と限界](projected-shadow-integration.md)

RTX 4070 Ti、Windows、1920×1080、4段指定。基準と候補の差だけを同じAPI内で比較する。1フレーム5 msは200 fps相当。表示、UI、フレームの合成や他のGPUジョブの時間は含まない。

1 sppの再測定で候補の描画コマンド往復は静止時でBathroom DXR 177.18 fps、Vulkan 183.54 fps、Kitchen DXR 145.77 fps、Vulkan 78.82 fps。初回のKitchen DXRはGPU時間だけなら216 fpsだったが、別走行で再現しなかった。200 fpsを保証できない。Kitchenの1 sppでDXRは候補のほうがMSEが小さく、Vulkanは逆。Kitchenの4 sppのVulkanではデバイス全体の使用量が約9〜11 GiBに増えたため時間は参考扱い。

## 判定と採用範囲

|参照|CPU|DXR|Vulkan|判断|
|---|---|---|---|---|
|provable-skips 402・361|格子の参照のみ|候補点を再検査|候補・矩形・四分割|部分採用。実数で十分条件、FP32は経験的ガード。判定の費用により既定無効|
|384・337|既存の影roulette|既存の対標本と新しい生存率|同左、面光源pilot別試験|部分採用。固定費用の厳密解や全面的なWeight Windowsは未採用|
|410・412|球面の断面を区間検査|通常追跡|通常追跡|実室内の定数終端を証明できないため適用対象外|
|rendering-research-sub1 60・68|文献条件の再検討|MISまたはBSDF|NEE・MIS・BSDF|部分採用。実行前に直接光の推定法を選択|
|69|変更なし|既存VNDFを低粗さで優先|既存VNDFを維持|既存採用。デルタ鏡面への置換なし|
|61|変更なし|拡散経路の深さ別roulette|同左|部分採用。バウンスごとの費用最適化は未検証|
|wavelet-render-research H・M・AI|変更なし|Haar履歴判定|同左|実験。再投影後の履歴長の制御のみ。間接光だけを圧縮して再利用する方式は未採用|
|nuclear-transport-research 002・030|変更なし|経路重みから生存率|生存率と光源選択の支持保証|部分採用。随伴方程式の解や正値残差ソルバは未実装|
|computational-finance-cg|配分を計算|履歴の時間と分散を評価|面光源・継続の標本数を試験配分|部分採用。独立な層という仮定はMISでは近似|
|led-research 29|変更なし|既存の光源選択|2〜8灯の間接頂点で重要度選択|部分採用。支持を残すため一様分布を25%混合|

CPUの実レンダラーは変更していない。参照元のコミットと読んだ箇所は sources.json。今回の比較は研究の仮説を取り出した独立実装。参照元の単体性能をこのレンダラーに外挿しない。

### 受光面、鏡面、光源

Bathroom の FloorBSDF、GreyWallBSDF、CeilingBSDF や Kitchen の WallsBSDF、TilesBSDF、FloorBSDF のような不透明面は候補になる。名前で決めず、オフセット後の受光点と可視性の条件で判定する。調理台も同じ条件。MirrorBSDF、StainlessSmoothBSDF、RadioDialLineBSDF、ガラスには球面用の証明を適用しない。有限光源と遮蔽物の間を同一受光点で調べる操作と、異なる受光点の結果の共有は別問題。後者および三角形全体の全可視判定は保留した。

単灯のとき、光源中心までの距離二乗で投影面積を割った近似立体角と反射方向を使う。GGXのαが0.16未満、立体角が4α²を超え、方向内積が0.98超なら条件付きで直接光をVNDFだけで評価する。対応する発光面到達側の重みも1にする。Vulkanでは拡散面かつ立体角0.025未満なら直接光はNEEのみ、発光面に到達したBSDF側を加算しない。間接光の継続は維持。適用条件外は既存方式。閾値はヒューリスティックで、計算省略の証明や実行費用の最小値ではない。

Kitchen の4灯では Vulkan の二次以降の頂点で、輝度、面積、両端の余弦、距離減衰から選択確率を作る。光源ごとの従来のMIS付き寄与を Xᵢ とすると、Iを確率 pᵢ で選ぶ Xᵢ/pᵢ の期待値は総和になる。逆方向のMIS重みは元の相補関係を保つ。全灯の安価な重み評価が残る。Light Mix、可視性の別出力、特殊なパスでは全灯に戻す。これは統計的な削減で個々の画像は変わる。乱数の離散化や相関を含む有限精度の不偏性は未証明。

### 計測手順

- dxr は1ピクセル当たりの完全な経路数。Vulkanは一次ラスタ1回からの継続数を spp とし、面光源は一次で各 max(2,spp) 標本。既存の --mis が2点以上を要求する。1 sppはカメラレイ1本を追うDXRと同じ費用ではない。指定深度の解釈も異なる。
- 初期化後に trace を1回実行。静止と水平移動それぞれ1・4 sppは7フレーム、16・64 sppは4フレームの中央値。移動は x を0.005ずつ増加。trace は画像の読み戻しなし。計時クエリの読み取りとフェンス待ちは毎回ある。最後の view のみ原点に戻してPFMを保存。初期化時にホスト側が最初の出力を作る場合もある。setup_s はプロセス起動から最初の view_ready まで。
- static_ms と motion_ms は GPU、コマンド往復、Vulkanのみ一次ラスタの順。shade_ms は全体からラスタを引いた値。DXRは単一dispatchであり、交差と材質の個別の時間は未分離。計数は別ビルド・別走行の静止時。DXRのbounceは既存の継続カウンタ、Vulkanは経路のray query数で一次ラスタを除く。VRAM は100 msごとのデバイス全体。専有量ではない。
- 基準と変更の順に1走行ずつ。4 sppでは route が推定器の変更、rr が既存 --paired-rr、policy は推定器と調整済みroulette、proj は影省略のみ、combined は policy と影省略を併用。4 spp の光源変更は全発光材質を半分にして再ロードし、線形参照も半分にする。静止シーンの更新後を検証。照明が動く瞬間の履歴や常駐状態での変更費は未検証。
- 参照は別乱数でDXR 128 spp、Vulkan 64継続×2回のGPU平均。旧64標本画像との差は legacy_mse として分離。線形HDRの静止画像を評価。動いている各フレームの誤差上限は測っていない。1 sppの再測定は変更→基準→基準→変更。外部GPU負荷・クロック未固定。初回と再測定の小差で採否を決めない。
- ウェーブレット試験は別系統。0.04だけ平行移動した位置で8回累積後、0.002刻みで原点へ戻す。既存の深度と法線の棄却に加えて、過去の2×2 Haar低域と高域、現在との輝度差を検査。動いているときだけ履歴を弱める。既存のtemporal-viewと同じ経路・旧参照で比較し、通常のMIS比較と混ぜない。

## 採否とコストモデル

Vulkanの累積試験は2回のサブフレームでGPU平均までを測った。Bathroomでは従来32×2から変更40×2で408.04→318.92 ms、独立参照MSE 0.157878→0.156482。各2試行の範囲は302〜514 msと263〜374 msで重なり、21.8%短縮はこの平均に限定する。Kitchenでは32×2から48×2で40.6%短縮したがMSEが増えた。64×2まで増やしても462.50→465.50 msでMSE 0.012296→0.017776。各画素のRGB二乗誤差が大きい上位100画素が誤差総量に占める割合は基準38.6%、変更96 sppで42.3%、128 sppで59.2%。単一の固定標本列であり、系統的な偏りや特定の材質が原因とは断定できない。

4 sppでの領域判定と方策の併用は、どのシーンでも方策だけの出力とMSEが同じ。Kitchen Vulkanではこの比較中のメモリ競合が大きく、時間の相乗効果は未確定。安定性を確認するまで方策を既定無効とする。

- 全発光色を半減させた4 sppの8組は、通常光量の対応する各画素のちょうど半分になった。最大絶対差0。光源比率の変更とは区別する。
- 64 sppのKitchenではVulkanの影クエリが1,146,626,467→398,206,238、継続が491,315,945→289,752,977。複数灯選択と経路生存率を同時に変更している。BathroomのDXRは影228,340,594→202,833,356、継続361,100,657→260,427,428。処理時間はほぼ同じなのでレイ本数から時間を予測しない。
- Haarの移動GPU時間と停止直後の旧参照MSEは、Bathroom DXRで6.668→6.748 ms、5.301→5.242、Kitchen DXRで6.028→6.240 ms、0.328→0.461、Bathroom Vulkanで6.734→10.793 ms、9.386→11.071、Kitchen Vulkanで9.085→9.116 ms、0.0514→0.0559。改善が安定せず既定採用は見送り。
- 予算実験ではVulkanで面光源と継続の乱数を一方ずつ変えた差の二乗から分散係数を推定。4→16標本でのGPU時間差を12で割り、費用を推定する。4+4相当の費用の下で V₁/n₁ + V₂/n₂ を最小にする整数を小範囲で列挙する。費用か分散が非正なら4+4に戻す。係数は相互作用のある推定器の感度であって、分散を完全に分離したものではない。
- Bathroomは4+4を維持。Kitchenは光源16・継続3を選んだが、往復測定で51.48→53.97 msと悪化。候補を棄却した。GPU常駐の単価が起動時の負荷で変わるのでオフライン校正の転用には再検証が必要。
- include/transport_budget.hpp はC++17だけで使える標本数選択と採否の関数。rt_transport_budget で自己検証できる。今回の2シーンともPythonの整数解と一致。Kitchenの独立参照MSEは0.1080→0.1296に増えた。accept は同じリビジョンで独立検証し、静止時間を短縮しつつ移動時間とMSEが悪化しない場合だけ許可する。呼出側がシーン、カメラ、光源の変更でリビジョンを変える。現状は校正用で、既定レンダリングを動的に書き換えない。

## 導入と再現

既存のDXR、Vulkanが有効なRelease構成を使用。DXRは rt_dxr と rt_transport_dxr、rt_projected_dxr、rt_haar_dxr、rt_live_shader をビルドし、Vulkanは rt_nri_vk_gbuffer_probe と rt_projected_vk をビルド。DXRの --transport-policy は今回のテクスチャ付き局所シェーダー専用。対象外は通常バイナリへフォールバック。Vulkanは cuts/policy.spv 等を --direct-shadow に指定する。policyで使う生存率を有効化するには両APIで --paired-rr を加える。履歴実験はDXR --haar-view、Vulkan --temporal-view と cuts/haar.spv。

実行はプロジェクトルートから行う。変換済みシーン、旧参照画像、Python、NumPy、glslangValidator、nvidia-smi を使用する。

~~~powershell
$d='experiments/renderer-performance'
python "$d/transport_sweep.py" >out/tsweep.log
python "$d/transport_audit.py" >out/taudit.log
python "$d/transport_budget.py" >out/tbudget.log
python "$d/transport_reference.py" >out/tref.log
python "$d/transport_sweep.py" --holdout >out/thold.log
python "$d/transport_match.py" >out/tmatch.log
python "$d/transport_match.py" --extend >>out/tmatch.log
python "$d/transport_report.py"
~~~

Artifact Studio向けには、既定方式を残したままシェーダー変種、シーン変更による履歴破棄、GPU時間、誤差を別々に扱う必要がある。現段階は本リポジトリでの検証で、Artifact Studio本体への組込みは行っていない。
