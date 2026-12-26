# .rt の box と cylinder

`.rt` に `box` と Y 軸円柱 `cylinder` を追加した。どちらも Scene::load 時に既存の三角形 primitive へ展開するので、CPU と DXR は同じ面データ、交差判定、材質を使う。

```text
box <material> <center-x> <center-y> <center-z> <size-x> <size-y> <size-z>
cylinder <material> <center-x> <center-y> <center-z> <radius> <height> <segments>
```

Box は中心と各軸方向の全幅を指定し、6 面を各 2 三角形にする。各面の winding は外向き。Cylinder は Y 軸に沿い、中心を高さの中央として側面を `2 * segments` 三角形、上下の蓋を各 `segments` 三角形にする。半径と高さは有限の正数、segments は 3 以上 512 以下。Box の各サイズも有限の正数である必要がある。未知の材質や余分なトークンは既存の parser と同様にエラーになる。

Box の各面は 0..1 の UV 正方形全体へ写す。対角線で分割した2三角形は共有頂点の UV が一致し、面内に連続する。円柱側面は周方向 `u` と高さ方向 `v` を 0..1 に割り当て、蓋は円盤を UV の単位正方形へ写す。周方向の終点は開始点と同じ位置を再利用し、UV だけ 1 と 0 に分かれる。展開時に各三角形へ材質 ID を複製する。Light 材質も三角形 emitter として登録され、Mitsuba 参照では同じ三角形メッシュに area emitter を付ける。

寸法・中心は有限値でなければならず、寸法は正数である必要がある。有限値でも、中心の浮動小数点精度に対して寸法が小さく頂点が潰れる場合や、演算結果が非有限になる場合は読み込み時に拒否する。

これは円柱を多角形近似する宣言であり、segments を増やすと形状誤差は下がる一方、面数と BVH primitive 数は線形に増える。数値例として segments=24 の円柱は 96 三角形を生成する。解析的な円柱交差ではなく既存の三角形経路を再利用する設計である。Mitsuba 参照スクリプトも同じ位置・winding の三角形へ展開する。

例は [solids.rt](../scenes/solids.rt)。

## CPU・DXR・Mitsuba の小解像度比較

`tools/check_scene_parity.py` は入力シーンを変更せず、`size` だけを一時コピー上で小さくして CPU、任意の DXR、Mitsuba 3 をレンダーする。コピーを元シーンと同じディレクトリに置くため、相対パスを使う CPU 側のシーンでも参照先の基準は保たれる。幅は `--width` で指定し、高さは元シーンのアスペクト比から丸めて求める。

```powershell
.venv/Scripts/python.exe tools/check_scene_parity.py scenes/solids.rt `
  --cpu build/rt_render.exe --dxr build/rt_dxr.exe --output out/solids-parity `
  --width 128 --spp 8 --reference-spp 32 --seed 1 --depth 6
```

この例では `out/solids-parity.cpu.pfm`、`.dxr.pfm`、`.mitsuba.pfm` と `.json` を作る。JSON に各画像の有限値確認と、CPU/Mitsuba・DXR/Mitsuba・CPU/DXR の MSE、RMSE、relative RMSE、relative L2、平均差 RGB、最大絶対差を記録する。Monte Carlo 推定なので差分は比較指標であり、画素の完全一致判定ではない。`--dxr` は省略できる。Mitsuba 参照が対応しない材質は、比較開始前に名前と種類を示してエラーにする。

軽い統合確認は `python tests/scene_parity_cli.py build/rt_render.exe`。旧 Cornell、新しい solids、PLY 変換器で作った合成シーンを小さくレンダーする。NumPy または Mitsuba 3 が無い環境では標準の skip code 77 で終了する。
