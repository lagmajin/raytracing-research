# Mitsuba 3 と DXR の収束動画

`tools/convergence_video.py` は、同じ `.rt` シーンについて Mitsuba と DXR の複数spp出力を別々に計測し、取得済み画像だけを使う左右比較MP4を作る。動画は測定後にエンコードするため、エンコード負荷をレンダー時間へ混ぜない。各画像は指定sppを最初から描画し、完了後に表示を更新する。架空の中間画像は生成しない。

```powershell
.\.venv\Scripts\python.exe tools/convergence_video.py scenes/cornell.rt `
  --out out/convergence --spp 1 2 4 8 16 32
```

## 予備結果

RTX 4070 Ti、Windows、Mitsuba 3.9.1 `scalar_rgb`、`scenes/cornell.rt`（64×64）、depth 8、seed 24701で取得した。DXRは `build-agility/rt_dxr.exe`、固定カメラ層化、Mitsubaは `.rt` から作るperspective path sceneを使う。数値seedは同じだが、両者の標本列が対応するわけではない。

| spp | DXR累積実経過 (ms) | DXR dispatch (ms) | DXR relRMSE | Mitsuba累積実経過 (ms) | Mitsuba relRMSE |
|---:|---:|---:|---:|---:|---:|
| 1 | 493.1 | 0.0492 | 0.4194 | 21.7 | 0.3806 |
| 2 | 976.3 | 0.0829 | 0.3092 | 25.0 | 0.2981 |
| 4 | 1443.1 | 0.1505 | 0.1045 | 30.2 | 0.2118 |
| 8 | 1932.2 | 0.2826 | 0.1376 | 43.7 | 0.1317 |
| 16 | 2448.6 | 0.5581 | 0.0402 | 69.0 | 0.0968 |
| 32 | 2945.4 | 1.0854 | 0.0665 | 108.5 | 0.0840 |

相対RMSEは `||image-reference||₂ / ||reference||₂` を線形RGBで計算した。参照は別seed 25710のMitsuba 1024 sppで、生成時間は1.159秒。DXRのRMSEはspp増加に対し単調には下がらなかった。この短い系列と有限spp参照だけから、収束率や画質優劣を一般化しない。

## 時間と公平性の範囲

Mitsubaはシーン構築後、各sppを同じプロセス内で独立に再描画した。累積時刻はシーン構築19.17 msと各render時間の合計である（Python起動とMitsuba importは除外）。DXRはspp点ごとに新しいプロセスを起動し、シーン準備とAS構築を繰り返した。各起動の実経過は約467〜516 ms、GPU AS構築は約0.166〜0.175 ms、dispatchは表の通りだった。したがってこの動画のDXR時刻はプロセス起動込みの繰り返し描画であり、Mitsubaの単一プロセス時刻と同条件の速度比較ではない。GPU dispatchだけをMitsubaの時間と比べてもいけない。

MP4は `out/convergence/convergence.mp4`、個別PFMと全条件・測定時刻・RMSEは `out/convergence/manifest.json` に保存する。`out/` はgit管理対象外。今回のMP4は512×312、30 fps、約3秒。左にDXR、右にMitsubaを置き、各点で実測累積時間、spp、参照相対RMSEを表示する。両レンダラーはGPU競合を避けて別々に走らせた。

次は常駐DXR側で累積経過時間の途中出力を取り、毎spp点でのプロセス再起動・AS構築を外す。続いて複数seed、固定時間と固定sppの比較、色空間・サンプラ・MIS等の差分表を追加する。現在は動画生成の配線と1シーンの記録を確認した段階で、Issue #25の完了条件は満たしていない。
