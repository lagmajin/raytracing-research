# 28〜38　Vulkanの材質共有、同期と並行計算

Windows、RTX 4070 Ti、621.47、Vulkan SDK 1.4.341.1。[生データ](measurements/studio-backlog.json)はvk28、vk28validationとmix30。前者はレンダラー、後者は専用試験で単位も異なる。

## 28〜29　常駐レンダラー

[Junkshop](junkshop-studio.md)のnative.rt、Release、1920×1080、上限12 spp、seed 42、ローカルキュー、毛髪AABBとLUT、間接光フィルタあり。各プロセスで1枚保存し、読戻しなし7枚のGPU時間中央値を順方向・逆方向で比較。画像のSHA-256は全条件一致。別実行でKhronos検証層の挿入を確認しVK_LAYER_VALIDATE_SYNC=1で4条件とも同期違反の報告なし。validationの時間は比較対象外。

|経路|順方向 ms|逆方向 ms|
|---|---:|---:|
|従来|314.97|307.55|
|材質IDでpartition|295.39|304.35|
|Barrier2のみに変更|309.30|306.78|
|Barrier2、compute storage間に限定|304.39|386.98|

既存のpartition版は先頭による材質取得とshuffleを行う。UVや交差は個別。今回、実際に選んだパイプラインと同期方式をreadyで照合し、同範囲のBarrier2を追加した。限定版は間接起動しない段間のみ。転送や全画面キューには適用しない。材質共有は約1〜6%短縮したが、機種や負荷をまたぐ再現性は不明。同期限定は逆順で悪化し、どちらも既定にしない。GPU時間は同期の待機時間だけを分離した値ではない。

## 28　材質IDを固定した試験

vk_mix.compは32レーン、64スレッド、1920×1080件、1件28語の材質レコードを全てハッシュ化。IDごとに同一の読出しを先頭にまとめ、結果を配る。4 IDは12・8・5・7レーンで、木材等のBSDFは評価しない。8回予熱後ABBA順で各20回。各分布の最終出力は全件一致。

|ID数|直接取得 µs|先頭共有 µs|
|---|---:|---:|
|1|29.15|51.90|
|4|29.97|52.21|
|32|134.70|138.26|

4 IDでは論理取得が896語から112語に減る一方、分類と28回の配布が必要。速度は悪化。実シーンとは入力局所性、分岐、利用フィールドが異なる。物理ロード回数は未測定。

## 30　Compute優先度

拡張名、機能ビット、コマンド取得と実行を確認。[優先度と抑制量](https://docs.vulkan.org/refpages/latest/refpages/source/VkComputeOccupancyPriorityParametersNV.html)を独立に変更。2本の同一ファミリーのキューへ上記4 IDを投入し、タイムライン信号で解放。直接取得＋128反復と共有＋512反復の整数演算。結果領域を分離し予熱中に方式間で全件一致を確認した。投入順交替、8回予熱後、各40回。各キュー時間はGPU、両方の完了は信号発行からデバイス待機終了までのCPU経過時間。P95は線形補間。異なるキューの時刻は引き算しない。

|設定|主GPU中央値 µs|副GPU中央値 µs|両完了中央値 µs|両完了P95 µs|
|---|---:|---:|---:|---:|
|設定なし|116.19|380.93|746.8|4618.7|
|双方0.5|115.94|380.83|741.1|7418.1|
|0.75対0.25|116.13|381.01|745.4|6009.5|
|同上、副の抑制0.5|116.30|756.82|1211.2|10845.3|

主キューの中央値はほぼ変わらず、副の抑制は逆効果。末尾の外れ値を含む。起動順・OSの待機と実際の同時占有率は分離できていない。初回試験は4試行ごとにBAR経由の大きなCPU照合を挟み、次の試行まで間隔が空いたため、照合を予熱内に移して再測定した。実レンダラーの交差・材質・影は依存するので、そのまま別キューに分離しない。独立した別処理との重畳は未検証。

## 再実行

~~~powershell
cmake --build build-hybrid-preview-vulkan --config Release --target rt_nri_vk_gbuffer_probe --parallel 2
$p='experiments/renderer-performance'
python $p/studio_gpu_trials.py out/interiors/studio/native.rt --api vulkan --modes base partition wide sync sync wide partition base
$d='out/mix30'
New-Item -ItemType Directory -Force $d
glslangValidator -V --target-env vulkan1.2 $p/vk_mix.comp -o $d/plain.spv
glslangValidator -V --target-env vulkan1.2 -DSHARE=1 $p/vk_mix.comp -o $d/shared.spv
clang++ -O2 -std=c++17 "-I$env:VULKAN_SDK/Include" $p/vk_mix.cpp "$env:VULKAN_SDK/Lib/vulkan-1.lib" -o $d/mix.exe
Push-Location $d
./mix.exe
Pop-Location
~~~

mix30のidsが0のときは2キュー、modeは表の上から0〜3。その他は0が直接、1が共有。検証層は別プロセスでVK_INSTANCE_LAYERS=VK_LAYER_KHRONOS_validationとVK_LAYER_VALIDATE_SYNC=1を設定。専用試験は64ビット時刻、32レーン、ホスト可視かつコヒーレントなローカル領域が必要。

## 参照元の確認

sub1の268〜270は再配置判定の再利用に変更範囲の保証を要し、大変更時は検査が純増する。271〜273は転送分割や先行投入の利益と遅延を区別。274〜276はCPU休眠時の期限超過と詳細計測の負担を扱う。このため固定入力で比較し、DXRのWork Graphsは段階計測を外して追試した。別系統のGPU計測値を本シーンに転用していない。更新されたIssue #10、#27、#98〜103の積分・残差推定は推定器を変えるため今回の同一画像比較から外した。#99の高輝度セル分離も未検証。

## 31〜32　小型推論のVulkan比較

[25番](transport-dxr-tests.md)と同じJunkshopの特徴量と重み。VK_NV_cooperative_vectorのhalf積和と、VK_NV_cooperative_matrix2の可変寸法を使った32行×16列、内積長16のサブグループ行列積。GPUの対応型・スコープ・粒度とSPIR-Vの積和命令を確認。FP32はpath_model.incを直接使用。入力変換、バイアス、ReLU、softmax、出力と同期を含む。CPUでの重み整形・入力準備と転送は除外。GPU単体のフィルタ係数推論で、最終画像やNRCの時間ではない。

各プロセスで予熱4回、ABBA順32回。各方式5プロセス、先行方式を交替。数値はプロセス内中央値の中央値。vkLinearのmatrix=0がVector、1がMatrix。比較先のFP32はそれぞれ同じプロセスで測定。

|方式|FP32 ms|half ms|係数RMSE|最大絶対差|
|---|---:|---:|---:|---:|
|Vector|0.230400|0.227328|0.000289868|0.00372386|
|Matrix 2|0.232960|0.233984|0.000289868|0.00372386|

Matrixの有効積和比は132/512。入力8と出力3を16に埋め、共有メモリも使用する。ハードウェア占有率は未計測。末尾17画素を除いた別実行で最終タイルの有効15レーンも評価し、両経路の係数和と未使用領域のゼロ保持を検査。初回のVectorはVulkanメモリモデルの有効化不足と複製定数の拡張要件で検証エラー。機能チェックを追加してReLUを要素別に変え、SPIR-V検証と同期検証を再実行して解消。短縮は小さく両者保留。

~~~powershell
# 25番のlinear_model.pyからfeatures.binとnetwork.binを作成しておく
$p='experiments/renderer-performance'
$d='out/coop25'
foreach($n in 0,1,2){
    glslangValidator -V --target-env vulkan1.3 "-DMODEL=$n" $p/vk_linear.comp -o $d/net$n.spv
    spirv-val --target-env vulkan1.3 $d/net$n.spv
}
clang++ -O2 -std=c++17 "-I$env:VULKAN_SDK/Include" $p/vk_linear.cpp "$env:VULKAN_SDK/Lib/vulkan-1.lib" -o $d/net.exe
Push-Location $d
./net.exe vector
./net.exe matrix
./net.exe vector tail
./net.exe matrix tail
Pop-Location
~~~

sub1 277は完了済み結果の先行回収。上位平均短縮は未確認で、ここでは別の未回収ジョブがない。Issue #99と#104〜106の座標変換・低ランク積分は推論の入力を固定した本試験の対象外。

## 33　クラスタBLAS

[VK_NV_cluster_acceleration_structure](https://docs.vulkan.org/features/latest/features/proposals/VK_NV_cluster_acceleration_structure.html)の機能ビットを確認し、Junkshopの連続した三角形を最大64枚ずつ49,199クラスタに分割。頂点は切り捨てなし、毛髪51,328 AABBは既存のBLASを使う。通常のTLASから両方を参照する。RT_STUDIO_CLAS=1で常駐Vulkanの標準native構成だけを対象にし、非対応時は通常版。実験スクリプトはフォールバックを測定成功と扱わない。

|clas33b、順方向 / 逆方向|通常|クラスタ|
|---|---:|---:|
|AS構築GPU ms|36.70 / 35.85|17.55 / 24.13|
|AS要求 B|222,167,808|173,799,808|
|追加の構築入力・参照 B|0|3,542,544|
|常駐描画GPU ms|299.51 / 301.79|366.50 / 368.96|

28番と同じ条件。要求量はスクラッチ、配置余白、ドライバ内部の確保を除く。ASだけで48,368,000 B減るが、1枚目の描画増分がすでに構築短縮分より大きい。描画時間は探索だけの計測ではない。連番分割の空間的重なりとシェーダーでのID復元費は未分離。両順序ともPFM差7,485画素、線形RGB差RMSE 4.5491e-5、最大0.05920。差の原因は未特定。速度・画質とも通常版の置換には不採用。

初回は毛髪を含む共通交差処理がクラスタ内番号をそのまま使い、2,071,189画素に差。誤った描画の時間は採用しない。geometryIndex×64とクラスタ内番号の和で復元し、65枚目だけが見える条件を追加した。単一・端数クラスタの専用試験は通常版とバイト一致。アドレス表の用途指定を修正後、小規模とJunkshopでKhronos同期検証の警告・エラーなし。small33とjunk33bは検証用、後者は単独実行なので通常版との比較にはclas33bを使う。

~~~powershell
cmake --build build-hybrid-preview-vulkan --config Release --target rt_nri_vk_gbuffer_probe --parallel 2
python tests/studio_clusters.py
python experiments/renderer-performance/studio_gpu_trials.py out/interiors/studio/native.rt --api vulkan --modes base clas clas base
~~~

sub1 278〜280の完了照会と待機抑制はCPU時間と期限超過のトレードオフがある。ここでは同期方式を変えず、GPU時刻と起動時間を区別した。sub1 #27の固定平面マスク、#99の方式共有はAS比較の対象外。

## 34　動的インスタンスとPTLAS

RTX 4070 Ti、621.47。vk_partitions.cppは256×256枚のパネルに同一の2三角形BLASを使う。移動は先頭M枚のx,zを0.25だけ変え、元に戻す往復。64枚×1,024区画で、連続する64枚をまとめる場合と、番号の剰余で分散する場合を比較。通常TLASの全構築とALLOW_UPDATEによる更新を別々に対照とした。PTLASは変更分だけWRITE_INSTANCEで上書き。両姿勢の入力を事前に常駐させたので、CPUでの差分抽出と転送費は含まない。

各条件4起動×24フレーム、先頭4枚を時間から除外。2枚ずつ先行方式を交替。1フレーム1,048,576本の正射影。GPUでインスタンスID、三角形番号、距離と重心座標2成分のビットを比較。さらに通常版のIDと距離を格子の解析値と照合。予熱込み延べ2,013,265,920組で不一致0。同じ2姿勢の反復であり、独立な20億光線や任意の形状での証明ではない。

|移動枚数|全構築|PTLAS連続|PTLAS分散|通常更新・連続試験|通常更新・分散試験|
|---:|---:|---:|---:|---:|---:|
|1|304.9|214.4|238.0|149.5|149.2|
|64|305.3|213.5|261.0|148.9|149.7|
|1,024|305.1|213.8|385.8|149.5|150.7|
|8,192|305.3|238.4|387.7|149.9|150.3|
|65,536|304.9|365.2|415.1|150.5|150.8|

単位µs、構築または更新と探索のGPU時間の和の中央値。全構築列は連続配置での対照、両PTLAS列は全構築との対比較。検査処理を除く。pt34.samples_usは通常構築または更新、通常探索、部分更新、部分探索の順。1,024枚で連続なら16区画、分散なら1,024区画に触れ、更新中央値117.2→265.6、探索102.0→120.6。分散は空間的なまとまりも変えるため、差を更新区画数のみに帰属できない。要求量は全構築19,757,312、通常更新22,730,496、PTLAS 16,645,376 B。通常更新より速い条件はなく、実シーンの既定にしない。

初回検証層で記述子型と同一バッファ内の範囲判別が問題になった。両方式ともデバイスアドレスで参照し、スクラッチを別確保。全構築・連続、通常更新・分散の両試験を再検証し警告・エラーなし。sub1 281は中間面、等重みの離散影で累積和を検討。時刻ごとに動くインスタンスや一般の光輸送へ直接適用できない。Issue #107の座標変換は今回の交差結果比較の範囲外。

## 35　SMごとのWavefront診断

RT_STUDIO_SM=1で標準Vulkan Studioに限定し、subgroupごとに有効レーン数をSM別に加算。最後の予備枠を含め4,112 Bを追加し、初回だけホストへコピー。計測フレームは毎回ゼロクリアと加算のみ。sm35.readyのsm番号_0、_1、_2は交差、材質、影の各段が受け取った仕事数で、実際のハードウェア命令数や停止時間ではない。

Junkshop、28番と同条件。60基すべて稼働し予備枠0。各合計62,497,874、44,703,536、29,390,881。SM間の母標準偏差÷平均は順・逆で交差2.24 / 2.00%、材質1.45 / 1.26%、影3.56 / 4.25%。最大値÷平均は影1.103 / 1.084。一部SMへの偏りだけで実行待ちの原因とは判定できない。通常319.26 / 330.04 ms、診断319.51 / 318.82 ms、PFM一致。計測負担は負荷変動から分離できず。Khronos同期検証で指摘なし。診断用として既定無効。

## 36　テクスチャのページ照会

Junkshopの33枚のマップはすべて1024角。studio.objの先頭1,048,576個の頂点UVをそのまま入力し、同寸法のサンプラでLOD 0、repeat、線形フィルタ、128角のページを照会。現行実装がバッファから手動で読む4テクセルのページを基準にする。8×8ページなのでアンカーや折返しの8ページ単位のずれは剰余で消える。[仕様](https://registry.khronos.org/OpenGL/extensions/NV/NV_shader_texture_footprint.txt)のマスクをそのまま比較できる。実際の可視ピクセルや圧縮後の格納位置、仮想メモリのページフォルトは測っていない。

|試験|手動の延べページ|照会の延べページ|欠落|余分|和集合での欠落|
|---|---:|---:|---:|---:|---:|
|頂点UV|1,062,016|1,062,022|0|6|0/469|
|ページ境界±半テクセル近傍|2,359,296|2,031,616|524,288|196,608|0/64|

手動側は補間係数0でもアクセス対象に含める。色の違いと同義ではない。境界の両側0.5テクセルからの差が0.01以内なら手動に戻すguardでは両入力で欠落・余分0。この幅は実験値。未知のフィルタや別機器での上界は未保証。fp36のABBA順40回×4起動、最初の4回の予熱は別。GPU中央値はUVで手動・照会とも9.216 µs、境界でも同じ。境界guard試験で手動17.408、併用17.920 µs。段階的なクロック変動の原因は未特定。SPIR-Vと同期検証を通過。現行SSBOには直接適用できず、単独の照会結果は読み落としがあるため採用しない。

## 34〜36の再実行

~~~powershell
$p='experiments/renderer-performance'
$d='out/probes'
New-Item -ItemType Directory -Force $d
foreach($name in 'partitions','pages'){
    $macro=if($name -eq 'pages'){'FOOTPRINT'}else{'PART'}
    $max=if($name -eq 'pages'){2}else{1}
    foreach($n in 0..$max){
        glslangValidator -V --target-env vulkan1.2 "-D$macro=$n" "$p/vk_$name.comp" -o "$d/p$n.spv"
        spirv-val --target-env vulkan1.2 "$d/p$n.spv"
    }
    clang++ -O2 -std=c++20 "-I$env:VULKAN_SDK/Include" "$p/vk_$name.cpp" "$env:VULKAN_SDK/Lib/vulkan-1.lib" -o "$d/bench.exe"
    Push-Location $d
    if($name -eq 'partitions'){
        foreach($layout in 'local','scatter'){foreach($mode in 'build','refit'){./bench.exe $layout $mode}}
    }else{
        ./bench.exe ../interiors/studio/studio.obj
        ./bench.exe ../interiors/studio/studio.obj guard
    }
    Pop-Location
}
cmake --build build-hybrid-preview-vulkan --config Release --target rt_nri_vk_gbuffer_probe --parallel 2
python $p/studio_gpu_trials.py out/interiors/studio/native.rt --api vulkan --modes base sm sm base
~~~

## 37　露光中の平行移動

RTX 4070 Ti、621.47。専用RTパイプラインで同じ矩形BLASを64×64個並べ、各セルの幅0.75、高さ1。時刻 t = 0, 1/8, …, 1 に x を t、z を t/2 移動。512²の平行光線を各時刻に発射した。通常TLASと traceRayEXT、行列モーションTLASと traceRayMotionNV を比較。各対照4プロセス、各12反復で先頭2回を除外し実行順を交替。GPUタイムスタンプ40組の中央値（µs）。合計には区間の隙間を含み各列の中央値の和とは異なる。入力準備・読戻しは含まない。

|対照|通常構築・更新|通常探索|通常合計|動的構築|動的探索|動的合計|
|---|---:|---:|---:|---:|---:|---:|
|9回構築|1022.910|272.672|1385.455|256.624|481.296|740.784|
|1構築＋8更新|231.120|271.280|504.544|257.632|480.432|741.776|

毎回構築より46.5%短縮、更新より47.0%増。TLAS要求量は通常構築1,236,224、更新対応1,422,336、動的2,359,936バイト。探索増を回収できず既定採用は保留。最終反復で2359296本のID・FP32距離を通常版と解析値で照合。画素xから時刻番号を引いた値が負か8で割った余りが6以上なら空、それ以外は対応するセルで距離2−t/2。全画素で9回中1〜8回ヒット。さらに1回の発射内で画素番号 mod 9 を時刻番号とした262144本も対応する時刻と一致。後者は1標本で、9標本との速度比較には使わない。回転、変形、放射輝度、実シーンの残像は未検証。

初回は構造体152バイトを連続配置し待機時に VK_ERROR_DEVICE_LOST。 [仕様](https://docs.vulkan.org/spec/latest/chapters/accelstructures.html)に合わせて配列間隔160バイトを静的検査し再発なし。更新版で同期検証も警告・エラーなし。

experiments/renderer-performance から Vulkan SDK 1.4.341.1 の glslangValidator -V --target-env vulkan1.2 で vk_motion.glsl を下表の4通りでコンパイルし各々 spirv-val --target-env vulkan1.2 で検査。clang++ -std=c++20 -O2 で vk_motion.cpp を Vulkan SDK の Include と Lib/vulkan-1.lib を指定してビルド。SPVのあるディレクトリから pt.exe build と pt.exe refit を実行。生データは studio-backlog.json の motion37。samples_us の列順は上表と同じ。

|出力|追加引数|
|---|---|
|CAMERA.spv|-S rgen -DCAMERA=1|
|MOTION.spv|-S rgen -DCAMERA=1 -DMOTION=1|
|CLOSEST.spv|-S rchit -DCLOSEST=1|
|rmiss.spv|-S rmiss|

sub1 f94daf7 までの rendering 282〜288 と本体 #108、#99、sub1 #22、#27 の追記を確認。段別依存範囲と疎な逆参照、発光変更の常駐更新は、古い影領域まで無効化する必要がある。視点の区間化・2枠保持・周期検出は往復に有利でも、跳躍や3区間以上の巡回で全ミスになり得る。合成列の計画再利用を透視投影や可視性の保証には使わず、今回は変換の一致だけを実測した。

## 38　共有カウンタの予約

[DXRの4列比較](transport-dxr-tests.md)に対応するVulkan版を RT_STUDIO_WAVE=ballot で追加。ローカル4分類は分類ごとの投票を行い、影と継続の同時予約は2つの独立した投票を行う。各列の総数を8ビットずつ詰め、非空subgroupごとに共有加算1回。各レーンはその旧値と自分より前の票数を足す。グループ全体が64件以下なので桁上がりはない。グループ間でこの上限を共有できない場合には使わない。

28番と同じJunkshopで1枚保存後、読戻しなし4枚のGPU時間中央値（ms）。通常318.19 / 317.13、subgroupAdd 331.06 / 327.21、投票323.49 / 322.01。PFMは6枚ともSHA-256一致。投票は加算より速いが通常より両順序で遅く、実験用に限定。SPIR-V検証成功。静的なOpGroupNonUniformIAddは8→4、投票版にOpGroupNonUniformBallotBitCountが6個。実行回数やSASSではない。ローカルは4分類が対象で、ストリーム分岐だけを変えた予備走は除外。

CPUでは幅4〜128の2冪、参加1〜64、空、全生存、両列へ同時出力、乱数、予約順の入替を含む15744ケースで順位の連続性と入力集合の一致を確認。全幅の実機試験とストリーム分岐のGPU実測は未実施。DXRは21番の結果を使用。sub1 289-credit と #22 の追記も確認。計画ID転送量の上界にGPUの変動費は含まれず、ここでの時間短縮の根拠には使えない。

再現はReleaseのrt_nri_vk_gbuffer_probeを再ビルド後、以下を実行。測定値はvk38。

```powershell
$p="experiments/renderer-performance"
python $p/check_wave_reservations.py
python $p/studio_gpu_trials.py out/interiors/studio/native.rt --api vulkan --count 4 --modes base wave ballot ballot wave base
```
