# 材質別にまとめた後、何を一度だけ計算できるか

DXR・Vulkan の追加候補。文献調査時点で以下の式や表現を採用した経路は確認できなかった。どちらも近似であり、このリポジトリでの速度・誤差は未測定。レイの交差前に順序を変え、交差後に元の画素へ戻すだけでは、シェーディング時の材質のまとまりは変わらない。以下は単独で試してから材質別の評価キューとの併用を調べる。

## 1. 粗い金属の多重散乱を視線側の係数にまとめる

[Emmanuel Turquin, Practical multiple scattering compensation for microfacet models, §3.1](https://blog.selfshadow.com/publications/turquin/ms_comp_final.pdf)

- 現状の [DXR ggxWeight](../shaders/pathtrace.hlsl) と [Vulkan scattering](../shaders/nri_hybrid_direct_shadow.comp) は補償が有効な場合、視線と入射光の両方で方向アルベドを評価し、単一散乱に補償項を加算する。まず現在の式のまま視線側だけをヒットごとに再利用し、コンパイラによる移動と重複しないか調べる。
- 文献の式9は Fresnel を 1 とした場合、単一散乱を視線側の方向アルベドで割る。これをヒット単位で事前計算すると、同じ視線・法線・粗さで光方向を N 回評価する場合の方向アルベド評価回数は、視線側の再利用後の N+1 回から 1 回になる。論理回数の試算であり速度倍率ではない。視線依存の係数なので材質 ID だけでレーン間共有しない。
- 半球積分が一致してもローブの形は変わり、一般に相反性も崩れる。着色金属には吸収を含めた別検証が要る。まず白色炉、斜入射、粗い金属板で検証し、双方向法・透過は対象から外す。補償無効のヒットに削減余地はない。
- Kitchen で補償有効率を先に測る。現行、視線側だけ再利用、文献近似の3条件で直接光と継続経路を同じ評価式に揃え、PDF を固定して比較する。32 spp 以上の参照に対する金属部分の線形 RGB 誤差とバウンス別 GPU 時間を記録する。

## 2. 金属の Fresnel 曲線を材質係数と角度基底に分ける

[Belcour・Bati・Barla, Bringing an Accurate Fresnel to Real-Time Rendering: a Preintegrable Decomposition, SIGGRAPH 2020 コース](https://belcour.github.io/blog/research/publication/2020/08/26/brdf-fresnel-decompo.html)

- [OpenPBR の金属端点](../include/openpbr_metal.inc) は RGB Schlick。文献では角度依存の表現を分解し、環境照明の事前積分表を RG から RGBA に拡張する。同解像度・同じチャネル精度なら表の容量は2倍。現在の Schlick より高速とは仮定しない。
- 用途は複素屈折率から金属反射を評価する高品質経路。材質側係数を事前計算し、同一材質かつ係数が一定のときだけ共有する。粗さ・視線に依存する参照は各ヒットで行う。方向別の直接光や遮蔽付き環境光に事前積分値をそのまま代入しない。
- 既知の光学定数を持つ金属片で複素 Fresnel、Schlick、基底近似を比較する。斜角の色差、粗さ別の反射エネルギー、LUT 帯域、追加レジスタと GPU 時間を測る。Kitchen の RGB 基本色だけから消衰係数を一意に決められないため、光学定数が未指定なら現行経路を保つ。

実験の優先順は1の式を保つ再利用、1の近似、2の高品質経路。各候補は [GPU 常駐時の比較条件](dxr-resident.md) に合わせ、ソート・転送込みで DXR と Vulkan の採否を別々に判断する。
