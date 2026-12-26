# 3MFの静的モデル入力

`tools/three_mf_to_rt.py` は3MFパッケージのコア仕様にある静的メッシュ、build配置、component階層を、`.rt` シーン断片とOBJファイルへ変換します。標準ライブラリのみで動作します。

```powershell
python tools/three_mf_to_rt.py part.3mf imported --material-prefix part
```

カメラ・画像サイズ・照明を記述した親シーンから `include imported/scene.rt` を指定します。材質名はシーン全体で共有するため、複数モデルには異なる `--material-prefix` を使います。

ZIP内の固定名を決め打ちせず、パッケージのstart relationshipが指すモデルを読みます。変換行列とcomponentの入れ子を適用し、三角形の頂点順序を保持します。座標数値はモデル指定の単位のままです。例えば `millimeter` の値は自動でメートルへ変換しません。生成シーンの先頭コメントに単位を記録します。コアの `basematerials` は表示用のsRGB `displaycolor` を線形拡散色に変換し、オブジェクト既定値と三角形単位の材質指定を保持します。指定がない場合は中間グレーです。

その他の材質・テクスチャ、base materialの不透明以外のα値や面内グラデーション、外部パーツ、製造拡張、発光情報は未対応で、検出時にエラーにします。OBJローダーで消えるほど小さい三角形や特異行列、循環component、破損ZIP、DTDも拒否します。DXRのfloat32頂点精度に問題がある場合は警告します。入力先と出力先は別とし、既存出力ディレクトリは上書きしません。

仕様: [3MF Core Specification](https://github.com/3MFConsortium/spec_core/blob/master/3MF%20Core%20Specification.md)。
