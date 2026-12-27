# 補助画像出力

## 描画標本に対応するデノイズガイド

CPU `rt_render` と DXR `rt_dxr` は `--denoise-aov PREFIX` で、beauty の各経路で実際に使った一次交差から `PREFIX.albedo.pfm` と `PREFIX.normal.pfm` を同時に出力できる。新しい交差レイや乱数は追加せず、同じサンプルを画素ごとに平均する。既定の画素中心ガイド `rt_aov` や GPU の `--probe 7` とは別の出力であり、`PREFIX` の出力が既存なら停止する。

```powershell
build/rt_render.exe scenes/cornell.rt out/beauty.pfm 64 42 6 --camera-iid --denoise-aov out/denoise
build/rt_dxr.exe scenes/cornell.rt out/gpu-beauty.pfm 64 42 6 --camera-iid --denoise-aov out/gpu-denoise
```

`--emission-aov out/emission.raw` はCPU・DXRとも同じ一次標本の直接発光を top-down little-endian float32 RGBで記録し、`--denoise-aov`、環境NEE、Light Linking、透過マップと併用できる。鏡などを経由した発光は含めない。DXRは発光AOVだけでも同一のガイドシェーダーを使用し、追加で3面のfloat4出力と同サイズのreadbackを確保する。1920×1080ならそれぞれ94.92 MiB、合計189.84 MiBで、beauty、CPU側の画像、シーンは含まない理論値。`--emission-aov` と Light Mixの同時指定はDXRでは拒否する。

albedo は一次可視面の材質色と実際にサンプルしたベースカラーテクスチャの積で、発光面・unlit・miss では0。鏡や屈折面の材質色はガイドとしての近似であり、後続面を追いかけたアルベドではない。normal は法線マップ適用後の一次面のワールド空間法線をカメラ側へ向け、miss を0として平均する。両方とも全標本数で割るため、シルエットでは被覆率を含み、平均法線の長さは1未満になりうる。通常の beauty の乱数を変えない。RGBの静止した表面シーン向けで、ボリューム、分光、モーション、履歴再利用、パケット経路には対応しない。CPU・DXRとも環境 NEE との併用が可能。DXR は Light Mix などの併用を拒否し、ガイド出力時は統計を無効にする。DXRの一時バッファとreadbackを含む見積りは最大1 GiB。[OIDN の予備比較](oidn.md)ではガイド付きが色のみより悪い条件もあり、画質改善を保証しない。

`rt_aov` は `.rt` シーンを読み、画素ごとにカメラからのレイを1本だけ画素中心へ飛ばして補助画像を出力する。サンプル数、乱数シード、積分深度の設定はなく、これは経路追跡レンダーや OIDN のノイズガイド生成とは目的が異なる。静止したシーンの可視面属性を確認・後処理するための画像である。

DXR の `--probe 7` も同じ画素中央レイから `.primitive.u32le` と `.material.u32le` を出力し、既存の `id_matte.py` で object 名または material 名を選択できる。`<output>.json` に画像寸法、scene順の名前表、primitive→material 対応と ID ファイル規約を記録する。`.aov.raw` は従来どおり64 byte/画素を保ち、ID plane の追加は GPU output buffer と readback buffer に各16 byte/画素（合計32 byte/画素）。1920×1080 なら各31.64 MiB、合計63.28 MiBの理論増分。CPU側のID配列と出力ファイルは合計8 byte/画素を使う。probe 7 が既に計算している中心一次交差を保存するため、追加レイはない。beauty の複数 jitter 標本から作る coverage ではなく、CPU `rt_aov` と同じ中央レイ判定。実行は resident inline surface、`--no-stats`、最大1024 spp など probe 7 の条件に従う。`--compact-faces` も scene primitive 順へIDを戻す。

既存 `.aov.raw` の4枚目の float4 plane には、中心レイ交差の view-space depth が入っている。CPU `rt_aov` の depth は正規化カメラレイに沿った距離なので、同じ画素中心で計算したレイ方向 `d` と camera forward `f` を使い、`viewZ / dot(d, f)` に戻して比較できる。`.aov.raw` の形や内容を変えず、新しいレイも追加しない。`tests/dxr_id_aov_cli.py` は CPU primitive ID と距離を probe 7 と比較し、通常 face 順と compact face 順の双方を確認する。32×24 の球・四角形シーンでは ID が完全一致し、最大距離差は `1.3301295e-5`、比較許容値は `5e-5` だった。この値はその固定試験シーンの実測であり、より広い座標範囲や grazing ray の誤差上限ではない。

```powershell
build/rt_dxr.exe scenes/cornell.rt out/dxr-id.pfm 4 42 6 --probe 7 --no-stats --resident 1
python tools/id_matte.py out/dxr-id.pfm --object-name floor --output out/dxr-floor.png
python tools/id_matte.py out/dxr-id.pfm --material-name white --output out/dxr-white.png
```

DXR ID・距離 AOV smoke test は GPU が使える環境で明示的に実行する。通常の CTest には登録していない。

probe 7 の一次 Hit 再利用比較は、1 spp・`--resident 1` に限定して `--camera-center` と `--camera-center-no-reuse` を使う。両方とも画素中心をbeautyに使い、同じ乱数列を消費する。前者はガイド用に既に求めた `centerHit` を一次bounceへ渡し、後者は同じレイを一次bounceで再交差する対照である。DXR GPUカウンターはガイド照会を含め、対照で2×画素数、再利用で1×画素数の一次交差呼び出しを確認する。これは照会数の削減であり、同率のGPU時間短縮を意味しない。

RTX 4070 Ti の32×24 smoke sceneでは両モードのbeauty PFMとprimitive/material IDが完全一致した。`.aov.raw` の最大差は `2.3841858e-7`（float32の丸め差）で、テスト許容値は `5e-6`。`tests/dxr_id_aov_cli.py` が再利用有無、照会数、出力 parity を確認する。この試験は中心レイの同一交差だけを対象とし、jitterされた一次レイ、複数 spp、レンズ効果、時間方向のサンプルには適用できない。通常の複数標本レンダーで中心Hitを使い回すと別のレイの交差結果を誤って流用するため、CLIもその組合せを拒否する。

GPU時間もRTX 4070 Tiで比較した。`scenes/cornell.rt` の `size 64 64` だけを `size 512 512` に置き換えた一時sceneを使い、depth 5、1 spp、seed 987、`--no-stats --resident 1` で9 process pairを交互順に実行した。GPU dispatch時間の中央値は再利用 `0.302080 ms`、再交差対照 `0.329728 ms`、pairごとの対照/再利用比の中央値は `1.1204`（再利用側が中央値で約8.4%短い）。対照に `0.612352 ms` の外れ値が1件あり、同一scene・単一機器の短い計測なので一般的な高速化率とはみなさない。512²では一次交差呼び出し数が対照524,288から再利用262,144へ半減した。計測コマンドは次の2つを各pairで順序交替して実行する。

```powershell
build/rt_dxr.exe cornell-512.rt out/reuse.pfm 1 987 5 --probe 7 --no-stats --resident 1 --camera-center
build/rt_dxr.exe cornell-512.rt out/control.pfm 1 987 5 --probe 7 --no-stats --resident 1 --camera-center-no-reuse
```

```text
python tests/dxr_id_aov_cli.py build/rt_dxr.exe build/rt_aov.exe
```

```text
rt_aov scene.rt output/frame
# prefixに既存ファイルがある場合、明示的に置き換える
rt_aov scene.rt output/frame --overwrite
# 4x4画素内サンプルの疎なobject coverageも出力する（16標本/画素）
rt_aov scene.rt output/frame_coverage --object-coverage-grid 4
# beauty/renderと同じtop-left座標でAOV群を切り出す
rt_aov scene.rt output/roi --region 8 12 16 12 --region-output crop
```

`--region X Y WIDTH HEIGHT` はscene canvas内の正の矩形を選びます。`--region-output full`（既定）は従来どおり全画面寸法を保ち、矩形外をmiss/zeroで埋めます。`--region-output crop` は6枚のPFM、material/primitive ID、任意のobject coverageを矩形寸法で出力します。crop JSONの`width`/`height`はPFM寸法、`canvas_width`/`canvas_height`は元canvas、`region`は元canvasでのtop-left原点と矩形寸法です。coverageのpixel indexは出力画像のrow-major順で、crop時はcrop左上をindex 0とします。object coverageの各画素内グリッドも元canvasの画素位置を使います。入力sceneの解像度やcameraは変えず、切り出す画素だけを中央レイ評価します。

`python tests/aov_region_cli.py build/rt_aov.exe` は6枚のAOV値、2枚のID、疎coverage recordのすべてについて、crop出力をfull出力の同じ矩形と完全一致で比較し、crop寸法とJSON原点も確認します。

出力先の親ディレクトリは必要に応じて作られる。既定では、出力セットのいずれかがすでに存在すると書き込み前に停止し既存ファイルを保護する。置き換えが意図された場合だけ `--overwrite` を指定する。次のファイルが作られる。

成功時の標準出力には画像寸法、ヒット画素数、ミス画素数を表示する。ヒットとミスの合計が全画素数になるので、空画像や想定外のカメラ範囲をすぐ確認できる。

| ファイル | 内容 |
| --- | --- |
| `frame.material.u32le` | 可視面の材質配列インデックス |
| `frame.primitive.u32le` | 可視面のプリミティブ配列インデックス |
| `frame.depth.pfm` | カメラレイ上の交差距離 |
| `frame.position.pfm` | world 空間の交差位置 XYZ |
| `frame.normal.pfm` | 補間されたシェーディング法線 XYZ |
| `frame.geometric_normal.pfm` | 補間前の向き付き幾何法線 XYZ |
| `frame.albedo.pfm` | 線形空間の材質色とアルベドテクスチャの積 |
| `frame.uv.pfm` | プリミティブ UV を R,G に格納し B は0 |
| `frame.object_coverage.u32le` | オプション。画素/プリミティブごとのヒット数を持つ疎な3×uint32レコード |
| `frame.json` | 画像寸法、材質/プリミティブ名と primitive-material 対応、値の規約 |

## ID の読み方

2つの ID ファイルはヘッダーなしの row-major 配列で、画素あたり little-endian の符号なし32-bit整数を1個格納する。値は `.rt` 読み込み後の配列添字である。したがって有効なプリミティブ ID は `scene.primitives` の添字、材質 ID はそのプリミティブの `material` 添字を表す。ID 0 は有効な最初の要素としてそのまま保存する。ミスは `0xffffffff` なので0と衝突しない。JSON の `materials` 配列には材質 ID と同じ順序で名前を、`primitive_objects` 配列にはプリミティブ ID と同じ順序で `object` 名を格納する。`primitive_materials` はプリミティブ ID ごとの材質 ID。object 名が未指定のプリミティブは空文字列。寸法と規約も JSON に記載される。

`--object-coverage-grid N` は各画素を N×N の等間隔セルに分け、セル中央の決定的なカメラレイで可視プリミティブを数える。N は1〜16。`.object_coverage.u32le` はヘッダーなしの little-endian uint32 3個（top-down row-major pixel index、primitive ID、sample count）を1レコードとし、ミスと0件レコードを省略し、各 pixel/primitive 組を一度だけ記録する。`frame.json` の `object_coverage.samples_per_pixel` は N²。無効な alpha-cutout を通過した最初の面が数えられる。これは規則格子による被覆近似であり、ランダムまたは unbiased な面積積分ではない。

## 連続値の読み方

PFM は RGB float32 で、行は PFM 規約どおり下から格納される。深度は画素中心から交差点までのレイパラメータ `t`。カメラレイは単位長なので、これはシーン単位でのカメラからの距離であり、カメラ前方軸への投影深度ではない。ミスは0である。PFMに変換する各AOV値が有限float32で表現できない（overflowまたはfloat32変換で0に丸められる非ゼロ値）場合は、部分出力を作らずエラーにする。非ゼロのsubnormal値は保持する。AOV画素バッファはfloat32で保持し、doubleの中間配列より小さくする。6枚のRGB値と2枚のIDだけを数える理論上のメモリは、画素あたり152 byteから80 byteへ減る（約47%減）。Scene/BVHなどのメモリはこの比較に含まない。書き出しはPFMの行とIDのチャンク単位で行うため、高解像度時も画素ごとの小さなファイル書き込みを避ける。320×240の場合、ファイル書き込み呼び出し数は従来の614,400回（PFM 6面とID 2面を画素単位）から、理論上1,478回（PFMの行1,440回とIDチャンク38回）に減る。これは呼び出し数の算術比較であり、処理時間の高速化率を示す実測ではない。ファイル形式とrow orderは変わらない。

法線は交差時のシェーディング法線で、三角形メッシュの頂点法線がある場合は補間され、単位長に正規化される。幾何法線と区別すること。UV はプリミティブが返す生 UV であり、材質の UV scale/offset やテクスチャ変換を適用する前の値である。ミス画素の法線と UV は `(0,0,0)`。

位置は world 空間のヒット点をシーン単位の XYZ で記録する。幾何法線は球面の外向き法線、または面の頂点・平滑法線を補間する前の向き付き面法線である。アルベドは線形 float RGB の `Material.color` と、拡散・unlit 材質で有効な albedo map の積。テクスチャは通常の mip 0、コアと同じ材質 UV scale/offset を使う。map がない場合は色をそのまま保存する。ミス画素の3チャンネルはすべて `(0,0,0)`。

交差にはコアの full-hit クエリを使う。このため不透明度テクスチャのカットアウトを適用した後の最初の可視面を記録し、UV とスムーズ法線も hit payload から得る。ボリューム有効シーンは対象外としてエラーにする。出力は画素中心の決定的な primary-hit 属性であり、二次レイ、材質色、ライティング、アンチエイリアス、被写界深度サンプリングを含まない。

標準ライブラリだけの CLI smoke test はビルド済み実行ファイルを第1引数に渡す。

```text
python tests/aov_cli.py path/to/rt_aov
```

## PNG プレビュー

`tools/preview_aov.py` は AOV の prefix と JSON に書かれた寸法・ファイル規約を読み、チャンネルごとの PNG と一覧シートを作る。既定の出力先は `<prefix>_preview`。numpy と Pillow が必要。

```text
python tools/preview_aov.py out/solids/aov
python tools/preview_aov.py out/solids/aov --depth-scale log --output-dir out/solids/aov_preview_log
python tools/preview_aov.py out/frame_001 --depth-scale log --depth-range 0.1 20 --position-range -2 2 -1 3 -4 4 --output-dir out/frame_001_preview
python tools/preview_aov.py out/solids/aov --output-dir out/solids/aov_preview --overwrite
```

既定ではPNGセット内に既存ファイルがひとつでもあると、どのファイルも書き換えず停止する。置き換えが意図された場合だけ `--overwrite` を指定する。

`material.png` と `primitive.png` は ID ごとの決定的な疑似色で、ミスは黒、ID 0 は明るい赤で表示する。`depth.png` は既定では画像内ヒット深度の最小値から最大値を表示範囲にする。`--depth-scale log` では `log1p(depth)` を使う。複数画像を同じ尺度で比べる場合は `--depth-range NEAR FAR` でシーン単位の固定範囲を指定でき、シートの深度ラベルにも範囲を表示する。ミスは黒、固定範囲で全ヒットが同距離ならその値に対応する灰色、自動範囲で全ヒットが同距離なら中間灰色になる。`normal.png` と `geometric_normal.png` は法線成分を `[-1,1]` から `[0,1]` に写し、ミスを黒にする。`position.png` は既定ではヒット座標の各軸をその画像内の最小・最大で `[0,1]` に写す。複数画像の位置色を比較する場合は `--position-range XMIN XMAX YMIN YMAX ZMIN ZMAX` で共通world-space範囲を指定できる。シートの位置ラベルにも X/Y/Z の指定範囲を表示する。この指定は位置・幾何法線・アルベドの3チャンネルセットを持つメタデータでのみ使える。一定軸の自動表示は中間値、固定範囲外の値は端へクランプ、ミスは黒。`albedo.png` は線形 albedo を IEC sRGB transfer function で表示し、0から1にクランプする。`uv.png` は U,V の小数部を R,G に表示し、繰り返し UV をタイルとして見せる。`sheet.png` は利用可能なチャンネルをラベル付きで3列に並べ、下部に材質IDの疑似色・名前・可視画素数の凡例を付ける。旧形式の5チャンネルメタデータもその5枚と材質凡例で表示できる。

プレビュー時は PFM の bottom-up 行を top-down に直し、各 PFM と ID 配列の寸法が JSON と一致することを確認する。PFM に NaN や無限値がある場合は、チャンネル名を示して PNG 作成前に停止する。材質名一覧が明示されている場合は visible material ID が一覧の範囲内か検証し、`material_count` がある場合は JSON整数であること、名前一覧があればその長さと一致すること、visible ID が範囲内であることを確認する。`primitive_count` があるメタデータでは、visible primitive ID がその範囲内か検証する。個数キーがない旧メタデータは引き続き読み込める。JSON寸法とmiss IDは整数型であることも検証し、`8.0` のような小数表現を丸めて受理しない。実行例として `python tests/preview_aov_cli.py path/to/rt_aov` が一時 `.rt` シーンを生成して CLI を検証する。numpy または Pillow がない環境では終了コード77でスキップする。

## ID から白黒マットを作る

`tools/id_matte.py` は材質名、材質 ID、またはプリミティブ ID をひとつ以上選び、該当画素を白、その他を黒にした8-bit grayscale PNGを出力する。selection option は同じ種類を繰り返して複数IDを指定する。出力先は既定で `<prefix>.matte.png` だが、`--output` で変更できる。既存ファイルへの上書きは拒否する。

```text
python tools/id_matte.py out/solids/aov --material-name floor --output out/solids/floor.png
python tools/id_matte.py out/solids/aov --material-id 0 --material-id 2 --invert
python tools/id_matte.py out/solids/aov --primitive-id 3 --primitive-id 7
python tools/id_matte.py out/solids/aov --object-name chair --object-name table
python tools/id_matte.py out/frame_coverage --object-name chair --coverage --output out/chair-coverage.png
python tools/id_matte.py out/frame_coverage --material-name painted-metal --coverage --output out/metal-coverage.png
python tools/id_matte.py out/solids/aov --material-name floor --overlay out/solids/beauty.png --outline-color "#00ff00" --output out/solids/floor-outline.png
```

材質名は AOV JSON の `materials`（互換名 `material_names` も受理）、object 名は `primitive_objects` と照合する。`--object-name` は同名 object に属する全プリミティブを選ぶ。材質名が重複して曖昧な場合、未知の名前や範囲外 ID、不正なメタデータ・IDファイルはエラーにする。寸法や件数は小数・真偽値を数値へ丸めず、JSON整数としてのみ受理する。材質IDの範囲はメタデータの材質名一覧または `material_count` で確認し、両方がある場合は件数と名前数の一致も検査する。現行 `rt_aov` の JSON は `primitive_count` を記録し、プリミティブ ID の範囲を正確に検査する。総数の記録がない旧形式は、primitive ID のuint32範囲とmiss予約値を検査する。旧形式ではシーン総数を得られないため、未可視の有効なIDを空マットとして受理する場合がある。

選択結果は miss を除くヒットIDとの完全一致で作るため、ID 0 は有効な最初のIDとして背景ミスと区別される。`--invert` は画像全体のマットを反転するので、選択外に miss 画素も含めて白くする。`--coverage` を `--object-name` または `--material-name` と併用すると、事前に `rt_aov --object-coverage-grid N` が作った標本数を N² で割り、部分値を0〜255のグレースケールPNGへ丸める。材質 coverage は `primitive_materials` を介して同じ primitive sample 記録を集約するため、追加交差はない。格子標本の追加交差は N²×width×height 本で、N=4なら既存AOVの中心レイに対し追加16本/画素。疎レコードはヒットした pixel/primitive 組ごとに12 byteを使うため、重なりや高いNで増え、最悪では全標本が異なるプリミティブに当たると画素あたり12×N² byteになる。規則格子は細い形状や斜め境界に対してエイリアスし、サンプル数を増やしても位置に応じた誤差が残る。透過材質の層、DOF、モーションブラーは未対応で、Cryptomatte の代わりではない。Arnold の Cryptomatte は透明度・被写界深度・モーションブラーを含む matte と複数 ID 層を出力する（[公式資料](https://help.autodesk.com/cloudhelp/ENU/AR-Core/files/ac-shading/arnold_user_guide_ac_shading_ac_cryptomatte_shader_html.html)）。サンプル位置が異なる beauty のシルエットと完全一致する保証もない。DXR の統計 JSON にも primitive object 名表を記録するが、この CLI は `rt_aov` の ID 画像を使い、DXR の per-pixel ID 出力は別機能として未実装。numpy または Pillow がない環境では終了コード77でスキップする。

`--overlay existing.png` を付けると、選択マットの白領域の内側境界を色付きで重ねたPNGを出力する。既定色は赤 `#FF3030`。`--outline-color` は `#RRGGBB` または `R,G,B` を受け付け、各チャンネルは0から255。既定の出力名は `<prefix>.matte-outline.png`。元PNGの寸法が AOV と一致しない場合は拒否し、入力PNGは変更しない。RGBA入力では通常画素のalphaを保ち、輪郭画素だけalphaを255にして透明背景上でも見えるようにする。輪郭画素数も出力する。マットの白黒PNGを作る場合は `--overlay` を省略する。

```text
python tests/id_matte_cli.py path/to/rt_aov
```
