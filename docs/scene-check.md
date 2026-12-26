# `.rt` シーンの静的診断

`tools/check_rt_scene.py` は renderer の `.rt` ファイルを読み取り専用で検査します。material の先行定義、geometry 参照、行の引数数と数値、基本的な camera/size 条件、外部 asset の存在を確認します。元の scene と asset は書き換えません。

`include file.rt` はその行を含むファイルのディレクトリから解決し、内容をその場で展開して検査します。material 定義は展開順に共有します。asset の相対pathも各行を含むファイルを基準に解決します。include の循環と、root を含めて同時に開くファイルが64件を超える chain は、include 元のファイルと行番号を示してエラーにします。

```powershell
python tools/check_rt_scene.py scenes/solids.rt
python tools/check_rt_scene.py scenes/solids.rt --json
```

relative asset path は `.rt` ファイルのあるディレクトリを基準に解決します。scene directory の外へ解決する asset は `external_asset` warning として表示します。外部ファイルが存在しない場合は warning と `missing_asset` error の両方を報告します。warning だけなら終了コードは 0、error がひとつでもあれば 1 です。JSON 出力には各診断の severity、code、行番号、説明、参照文字列が入ります。

対象は scene file 自身の記述と asset path の存在確認です。OBJ の頂点・face 内容、MaterialX の node 接続、PFM のヘッダーや値を再実装して検査するものではありません。renderer の実行時検証を代替せず、解決できない material と missing path を早い段階で見つける補助です。`.rt` と同じ whitespace token 規則・`#` コメントを使い、引用符で囲んだ空白入り path は renderer が扱えないため特別扱いしません。

`tests/check_rt_scene_cli.py` は Python 標準ライブラリだけで、一時 scene を使って正常入力、nested include、include内の相対asset、外部 asset warning、未解決 material、循環と深さ上限、missing asset、不正行、JSON出力、元ファイル保護を確認します。
