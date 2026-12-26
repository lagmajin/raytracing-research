# Light Linking と Shadow Linking

`.rt` シーンで `object NAME` を指定すると、以後の球・面・box・cylinder・OBJから生成される形状に同じ物体グループ名を付ける。次の `object` が出るまで名前を維持する。既存のシーンに名前を付けてもリンク規則がなければ描画は変わらない。光源は、発光面を含む物体グループ名で指定する。

```text
material wall diffuse .7 .7 .7
material lamp light 8 8 8
object room
quad wall -2 -2 0 4 0 0 0 4 0
object key_light
quad lamp -1 1 2 2 0 0 0 -2 0
object blocker
sphere wall 0 0 1 .3

light-link key_light include room
shadow-link key_light exclude blocker
```

`light-link LIGHT include|exclude OBJECT` はその光源から受光する対象を、`shadow-link LIGHT include|exclude OBJECT` はその光源の影を遮る対象を指定する。各光源について `include` が1つ以上ある場合、その一覧のみを許可し、`exclude` は許可より優先する。`include` がなければ全物体が許可対象で、`exclude` のみを除く。設定していない光源は全物体に有効。未知の名前、光源でないグループ、不正な操作はエラー。名前の同じ複数形状は同じグループになり、分割された発光面も同じ設定を共有する。64グループの固定制限はなく、ルールを指定したグループ数に応じてマスクを拡張する。CPU側の2種類のマスクは合わせて最大1 GiB、DXR側のリンク表は最大512 MiBで、32ビット添字にも制限される。

複数の物体に同じ指定を適用する場合、`object-set` で集合を定義し、リンクの対象に `@` と集合名を指定できる。

```text
object-set furniture chair table sofa
light-link key_light include @furniture
shadow-link key_light exclude @furniture
```

集合名とメンバーは空にできず、集合名の重複・同じ集合内のメンバー重複・存在しない物体はエラー。`object-set interior @furniture wall` のように、メンバーとして別の集合を参照することもできる。入れ子の集合は読み込み時に展開し、複数経路から同じ物体が現れても一つにまとめる。循環、64階層を超える参照、全展開集合で合計4194304件を超える物体所属はエラーになる。集合や物体を使用後に定義してもよく、includeされたファイルをまたいで参照できる。単一物体と集合の規則を混在でき、個別の `exclude` は集合の `include` より優先される。従来からある `@` で始まる物体名は、同名の集合がなければその物体を参照する。物体 `@furniture` と集合 `furniture` が両方あり、その対象やメンバーを指定した場合は曖昧としてエラーになる。

`object-set-prefix NAME PREFIX` は、名前が `PREFIX` で始まる物体を読み込み完了時に集める。たとえば `object-set-prefix furniture chair_` は `chair_01` と `chair_02` を同じ集合にする。集合は `@furniture` として光源側・物体側に使え、別の `object-set` からも参照できる。英大小文字は区別し、接頭辞に一致する物体がない場合や、集合名が既存の集合と重複する場合はエラー。光源側では一致した全物体が発光物体である必要がある。名前が `@` で始まる物体が集合と衝突する場合は通常の集合メンバーと同じく曖昧エラーになる。

同じ集合構文を光源側にも使える。集合内のすべての名前は発光面を含む `object` でなければならない。非発光物体や未定義の名前が混ざるとエラーになる。

```text
object-set lamps key_light fill_light
object-set furniture chair table sofa
light-link @lamps include @furniture
shadow-link @lamps exclude blocker
```

集合の各光源に対して通常の規則を適用するため、個別の光源の `exclude` も優先される。リンク規則や集合は定義前から参照でき、includeファイルをまたいでもよい。従来の `@` で始まる光源名は同名の集合がなければそのまま指定でき、双方が存在する曖昧な参照はエラーになる。CPUとDXR、Light Mixは同じ展開済みリンクを使う。

Shadow Linkingで除外した物体は、その光源への影レイだけで無視され、後ろにある別の遮蔽物は引き続き影を落とす。カメラ、通常の反射・屈折レイには引き続き見える。各リンクは非delta面での**直接照明とその影**に適用する。間接反射を通じて光が別の物体へ届くこと、カメラから見える光源や鏡・ガラス越しの光源像はそのまま残る。直接光の選択では光源全体から従来の確率で抽選し、リンクされない候補をゼロ寄与にする。

影レイだけの遮蔽物変更は通常のBSDF継続レイの可視性と異なる。リンク有効時は直接光をNEE単独で評価し、非delta面の直後にBSDF経由で光源へ到達した寄与を二重に加えない。カメラ・delta経路の光源像は残す。リンク未指定では既存のMIS方式を維持する。`--no-nee` や未対応の履歴・媒体・スペクトル・一部の最適化はリンク付きでエラーになる。

CPUはリンク付き影レイでBVH候補を光源別マスクで絞り、対応しない特殊化経路を使わない。DXRはリンク時専用shaderと非opaque候補の条件付きcommitを使う。CPU・DXRとも `opacity-map` と併用でき、三角形・四角形の受光面、遮蔽物、発光面にUV変換後のカットアウトを適用する。球は従来どおり不透明。DXRではRIS、wavefront、motion、スペクトル、特殊化などとの併用は未対応。物理的な光の伝搬を演出的に変更する機能であり、リンク先以外を通る間接光まで遮断するものではない。

リンクは [Light Mix](light-mix.md) の描画時にも反映される。Light Mixの保存後にリンク自体を変える場合は再描画する。

動作例:

```powershell
build/rt_render.exe scenes/light_linking_demo.rt out/linked-cpu.pfm 32 42 4
build/rt_dxr.exe scenes/light_linking_demo.rt out/linked-dxr.pfm 32 42 4 --no-stats
build/rt_light_mix.exe scenes/light_linking_demo.rt out/linked-mix-cpu 32 42 4
build/rt_dxr.exe scenes/light_linking_demo.rt out/linked-mix-dxr 32 42 4 --light-mix
python tools/light_mix_compose.py out/linked-mix-dxr out/linked-recomposed.pfm
```

Light Mixの出力先ディレクトリと合成先PFMは新規の名前を使う。
