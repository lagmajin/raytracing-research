# DXR eager-shadows probe (zero-contribution skip on/off)

Issue #23/#1 関連の小さい確認。通常 inline DXR 経路で `--eager-shadows`（直接光寄与がゼロでも shadow ray を評価）を有効にしたときの dispatch 時間を、既定（ゼロ寄与 shadow skip 有効）と比較した。shadow traversal 自体を消す biased ablation（`docs/dxr-shadow-stage-ablation.md`）とは別で、こちらは実際の shadow ray を余分に実行する。

## 条件

- RTX 4070 Ti / NVIDIA driver 621.47 / Windows 11 / Release `rt_dxr.exe` (DXR 1.1 inline)
- cornell / many_lights / specular（256²/512² 一時 scene）
- 32 spp, max depth 6, `--no-stats --static-no-stats --resident 31`
- 3 seeds (101, 202, 303), mode ごとに同一 process 条件で個別実行
- GPU dispatch timestamp median（AS/PSO/readback 除外）。shadow ray カウンタは `--no-stats` のため計時 run では未収集。

挙動確認（cornell 64², 32 spp, depth 6, seed 101, resident 3, stats 有効）: default `shadow_rays=319776, zero_skipped=107773` / eager `shadow_rays=427549, zero_skipped=0`（eager はゼロ寄与候補も trace する）。

## 結果（GPU dispatch median ms / eager/default）

| scene | 256 def | 256 eager | 256 ratio | 512 def | 512 eager | 512 ratio |
|---|---:|---:|---:|---:|---:|---:|
| cornell | 2.524 | 2.615 | 1.014 (0.864–1.173) | 7.420 | 9.384 | 1.239 (1.175–1.297) |
| many_lights | 1.570 | 1.889 | 1.204 (1.112–1.217) | 6.017 | 5.949 | 0.989 (0.884–1.144) |
| specular | 2.554 | 2.536 | 0.987 (0.810–1.086) | 8.655 | 9.173 | 1.039 (0.995–1.112) |

ratio は seed ごとの eager/default の中央値（括弧内は 3 seed の min–max）。

## 読み（限定）

- この 3-seed probe では比が 1.0 をまたぎ、安定した高速化/悪化は確認できない（cornell 512 は eager が遅いが、many_lights 512 / specular 256 は逆）。ゼロ寄与 skip を外す追加 shadow ray のコストが、この規模・条件ではノイズ/実行ばらつきに埋もれるケースがある。
- 「skip が効いている/いない」の性能結論にはしない。shadow-stage-ablation（visibility を全可視化して traversal を外す biased 上限 26–28%）より直接的な比較ではあるが、seed 数・解像度・scene が小さく、統計的判定には不足。
- 1 GPU / 1 driver / 3 scenes / 2 resolutions / 3 seeds / 固定設定のみ。画質は同一設定なら同じ（eager はゼロ寄与を余分に trace するだけ）だが、この probe では画像比較はしていない。

生データ: [dxr-eager-shadows-256-512.json](measurements/dxr-eager-shadows-256-512.json)

## 直接寄与が厳密に0の影レイを省く

面光源の影レイを出す直前に、パス重み `beta` または材質 `tint` のRGBが厳密に0か調べる。どちらかが全チャンネル0なら、有限値の `DIRECT_TERM`、emitter radiance、可視性との積も0となり、遮蔽の有無は寄与を変えない。`unitValue` 単体の0判定は使わない。積の丸めやアンダーフローを理由に値を0と見なすと、後続の大きな放射輝度との積が非0となる場合を除外できないためである。条件成立時だけ `intersect` を省き、既存の影用RNG判定は同じ位置で実行するため後続サンプル列をずらさない。統計では `zero_skipped` に加算する。非有限の値を含むシーンは対象外。

旧版と変更版のHLSLを別々のDXILへコンパイルして比較した。RTX 4070 Ti、64×64、depth 2、black diffuse plane＋白いarea light、stats 16 spp・5 seed。black面は直接寄与が常に0で、旧版は65,194〜65,201本の影レイを発行、変更版は0本にした。PFMは5 seed全てbyte一致。32 spp・resident 7のdispatch中央値は旧0.109472 ms、新0.082944 ms（約24.2%減）。この人工的な全黒面では影レイ発行を全て省けたため、差が見えた。

Cornellでも同じseedで比較し、16 sppの影レイ数は旧・新で各seed一致（約50,150本）、PFMも全seed一致した。32 spp residentの時間中央値は0.235776 / 0.234976 msで差は約0.3%。通常の非ゼロ寄与シーンの高速化は確認できない。ゼロ寄与の見逃しを減らす安全な条件追加であり、全シーンの影レイ数を減らす案ではない。

## 黒色area emitterを選んだとき

通常のゼロ寄与条件に、RGBが厳密に0のarea emitterを加えた。C++は `GQuad.pad0` の上位bitをマークとして使う。uniform/power/grid/treeのindexやCDFとして読む箇所ではbitを外してから解釈し、`pad1` のtriangle bitとは分離した。Light Mixでは同じbitを使わない。Light Mixのlayer index経路でマークを有効にしたときlayer PFMが変わったため、Light Mixでは黒色 emitterの早期終了を無効にして全layerのPFM一致を保つ。

RTX 4070 Ti、64×64、depth 2、16 spp、5 seed。Cornellに黒RGBの面光源を1枚追加し、uniform light samplingで比較した。seedごとのPFMは全てbyte一致。statsのshadow-ray中央値は49,274→25,106（49.1%減）、`zero_skipped` は14,405→38,545になった。resident 7 dispatchのpaired 35 timestamp比中央値は0.9291（変更版約7.1%短縮、範囲0.9076–0.9569）。絶対中央値は0.130048→0.119808 ms。

黒lightは次の二行を `scenes/cornell.rt` のコピーへ加えた（既存のwhite lampとは重ならない天井位置）。stats比較は `rt_dxr.exe mixed.rt output.pfm 16 SEED 2 --light-sampling uniform`、時間比較は同じコマンドへ `--no-stats --static-no-stats --resident 7` を付ける。旧・変更HLSLは別DXILへコンパイルし、同じ実行ファイルへ順に読み込ませて比べた。

```text
material blacklight light 0 0 0
quad blacklight 0.48 1.98 -0.325 0.65 0 0 0 0 0.65
```

白いarea emitterだけのCornellではPFM byte一致。resident timestampの中央値は0.113664→0.112640 ms、paired比中央値0.9921で、差は短いdispatchのばらつき範囲にある。したがって効果は黒色lightをuniformで選択する通常経路に限る。power、tree、grid、spatialのライト選択でもPFMは一致し、linked-light場面とLight Mixの出力PFMも全ファイル一致した。これらは選択・出力契約の確認であり、別方式の速度効果は測っていない。

`--sequence` の temporal unit-light path も早期終了の対象外にした。この経路は直接寄与を `unitValue * intensity[lightGroup]` で集計するため、material RGB が0でもシーケンス光量からの可視性寄与が残り得る。8×8、4個の黒色 emitter、拡散受光面と遮蔽物、4 spp、depth 2、6フレームの `full` sequence では、誤った上位bit適用で影レイ 808→0、`zero_skipped` 0→808となり、6枚すべてのPFMが変わった。`!temporal` guardを加えた結果はフラグなし基準と6/6枚 byte一致し、両方で影レイ808・zero skip 0だった。これは出力契約の回帰検査であり、性能比較ではない。

## 寄与しない emitter sample の proposal PDF

selected emitter の receiver cosine または emitter 側投影面積が0なら、直接寄与はなく、後段で `proposalPdf` と材質 tint は使用されない。両者を `contributes` 分岐の内側へ移す候補を試した。数式上はゼロ寄与候補の評価を省くが、分岐・レジスタ配置がGPU時間に与える影響は別に測る必要がある。

RTX 4070 Ti、64×64、64 spp、depth 4、uniform sampling、表向き／裏向きの白色と黒色 emitter を混在させ、5 seed・各5 resident dispatchを比較した。通常経路は 92,768 shadow rays / 92,582 zero skips、`--eager-shadows` は 185,350 / 0。旧版と候補版のPFMおよび全カウンタは各モード・全seedで一致したが、paired resident timestamp比の中央値は両モードとも候補/旧版=1.000（中央値 0.266240 ms と 0.305152 ms）。改善を示す差はなかったため、HLSL変更は採用せず元の式順に戻した。Light Mix、多数light/link、linked sequence、black-emitter temporal regressionも候補版で通過した。
