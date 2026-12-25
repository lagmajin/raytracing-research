# 空区間 shadow culling の屋根汚染を高さ対応で解消する

2026-12-25。From: lagmajin/raytracing-research。CPU `ClearSegments`（XZ 2値占有による保守的 shadow-ray 省略）を対象に、コスト負けしていた閉じた屋根付き部屋で構造的に不発だった原因を切り分け、光源面より上の遮蔽を占有から除外する1行の保守フィルタで損益分岐を動かした結果を記録する。GPU/DXR と Mitsuba 参照は本変更では未測定。

## 背景

`ClearSegments` は全光源が同じ高さの水平 quad で、シーンが ±8 以内の箱、XZ 広がりが 0.1 以上、上向きの急な影区間という制約で、影レイ区間が遮蔽 XZ セルを通らない場合に cast を省略する（`Scene::segments`、`trace()` の NEE shadow 分岐）。ビルドは XZ 128² の 2D prefix（`clear_bytes=66564` = 129² uint32）と、床・天井・占有上端の高さを持つ。

36灯の開いたグリッド（`many_lights.rt`）では従来から作動し、`light36.md` の CPU 側知見（空区間判定で影を約 59% 削減し CPU 短縮、GPU 4分担は約 8% 悪化）と整合する。一方、屋根付きの閉じた1灯室（`cornell.rt`、`rough.rt`）では prefix が構築されるのに `certified=0` で、ビルドと参照の費用だけが残り、paired 時間比が 1.01–1.02 と誤差範囲で短縮が安定しなかった（`edit.md` の「短縮は 9 回中 5 回・損益分岐条件が未確定・GPU 未測定」に対応する構造的原因の1つ）。

## 原因

閉室ではランプ（例: cornell `y=1.98`）のすぐ上に部屋全体を覆う白い天井 quad（`y=2.0`）がある。ビルドは光源 quad を `Light` として除外した後、この天井を非光源の遮蔽として XZ 全セルにマークしていた。`clear()` は XZ 2値占有と単一の上端高 `data[5]` しか見ないため、光源終点より上にある天井が影区間（受光点→ランプ）を遮らないにもかかわらず全セルが占有扱いとなり、`a.y > data[5]` の早期除外も働かず、常に `false`（cast へフォールバック）になる。

診断（修正前、`--clear-segments`、seed 6100、spp32、depth4、Release）:

| scene | clear_bytes | certified | shadow_rays |
|---|---:|---:|---:|
| cornell | 66564 | 0 | 230,342 |
| many_lights | 66564 | 72,811 | 83,240 |

## 修正

`ClearSegments::build` の遮蔽ループで、全光源共通面 `plane` より完全に上に下端がある非光源 occluder を XZ 占有へ追加する前に除外する。

```cpp
if (b.lo.y > plane + 1e-4) continue;
```

- 光源 quad 自体は従来どおり `Kind::Light` として別途除外済み。
- 壁・柱・球のように下端が光源面以下に掛かる occluder は保持する（`b.lo.y <= plane`）。これらは上向き影区間を遮り得るため。
- 光源面とほぼ共面（1e-4 以内）の occluder も保持して保守的に倒す。
- 制約外（光源が水平 quad でない・複数高さ、medium 有り、箱の外、XZ 広がり不足）では従来どおり prefix を空にして cull しない。`clear()` が false を返せば通常の shadow cast（Embree では `occludedToEmitter`）へフォールバックする。

光源終点より上の遮蔽は、その光源への上向き NEE 影区間の t 範囲（最大 y ≈ `plane`）と交わらないため、除外しても false clear は増えない。DXR/HLSL の wavefront 経路は CPU の `segments` を消費しない。

## 実測

Release `build/rt_render.exe`、i7-13700KF / Windows、64²、spp32、depth4、`scenes/*.rt`。base と `--clear-segments` を同一 seed・同一プロセス群で順序交互に実行する end-to-end の paired パイロット。固定光路・process-pair bootstrap ではなく、絶対 ms は実行バッチ間の負荷で非比較。バッチ内の時間比と影本数・PFM ハッシュだけを比較した。

修正前パイロット（seed 6100–6106、7 対）:

| scene | base/clear ms 中央値 | 比（範囲） | shadow 本数 | clear 速い対 | PFM SHA |
|---|---|---|---|---:|---|
| cornell | 258.9 / 262.5 | 1.019 (0.945–1.070) | 230,179→230,179 (0%) | 3/7 | 7/7 一致 |
| rough | 269.0 / 272.4 | 1.013 (0.953–1.041) | 230,179→230,179 (0%) | 1/7 | 7/7 一致 |
| many_lights | 387.8 / 337.1 | 0.863 (0.774–1.096) | 155,827→83,172 (-46.6%) | 6/7 | 7/7 一致 |

修正後（cornell/rough は seed 6200 台、many_lights は 3 対。別バッチなので絶対 ms は前後で比較しない）:

| scene | 対数 | base/clear ms 中央値 | 比 | shadow 本数 | 影削減 | clear 速い | PFM SHA | certified |
|---|---:|---|---:|---|---:|---:|---|---:|
| cornell | 7 | 176.4 / 153.1 | 0.854 | 230,430→93,115 | -59.6% | 7/7 | 7/7 一致 | 137,398 |
| rough | 5 | 172.4 / 160.3 | 0.907 | 230,416→92,893 | -59.7% | 4/5 | 5/5 一致 | 137,545 |
| many_lights | 3 | 260.2 / 230.2 | 0.909 | 156,138→83,248 | -46.7% | 3/3 | 3/3 一致 | 72,890 |

`--clear-segments` は既存の opt-in フラグで既定動作・JSON 出力キーは変更していない。PFM は base と clear で全ペア SHA256 が一致し、culling が画素値を変えないことを確認した。

## 正しさのゲート

- `cmake --build build`（全 46 ターゲット、`rt_dxr.exe` 含む）成功。
- `ctest --test-dir build` 16/16 パス。`emitter_cv` は遮蔽球区間で `segments.clear()==false`、開けた室で `accepted>10000`、256 seed の単一散乱解析推定 `18/(π d2²)` を検証。屋根が光源より上にある回帰ケースを追加し、修正後は中央の上向き影区間が clear 認定されることを固定した。`replay_paths` ほか既存テストも緑。
- Embree レーン: `cmake --build build-embree --target rt_embree rt_embree_tests`、`ctest -R embree` で embree_geometry / embree_frame 2/2 パス。共有 `ClearSegments` の CPU Embree バックエンド回帰なし。

## 未測定・破綻条件

- DXR/GPU 実機タイミングと Mitsuba 3 scalar_rgb 参照 RMSE は本変更では未測定。`ClearSegments` は CPU `trace()`/Scene 専用で、DXR の HLSL wavefront 経路は CPU の `segments` を消費しない。`light36.md` の GPU 4 分担 +8% は別系統の GPU 側現象で、CPU の culling 短縮が GPU でも出るとは主張しない。
- paired パイロットは 7/5/3 対の end-to-end で、固定光路・process bootstrap の 95% 区間ではない。many_lights の修正前パイロットでは 1 対の時間比が 1 を跨いだ。影本数と PFM 一致は厳密、時間の小さい差は repo の基準で断定しない。
- 光源が水平 quad でない・複数高さ、medium 有り、箱の外、XZ 広がり不足では build が prefix を空にして cull しない。球/メッシュ光源や屋根のない開いた形状、下方光源には適用外。
- 計測出力は一時ディレクトリに出して実行後削除。非公開データ・外部参照 repo のコードは含まない。

## 再現

Release ビルド後、repo 直下から:

```powershell
.\build\rt_render.exe scenes\cornell.rt $env:TEMP\b.pfm 32 6100 4
.\build\rt_render.exe scenes\cornell.rt $env:TEMP\c.pfm 32 6100 4 --clear-segments
```

出力 JSON の `shadow_rays` / `certified` / `clear_bytes` と PFM の SHA256 を base/clear で比較する。`many_lights.rt`・`rough.rt` も同様。ctest は `ctest --test-dir build --output-on-failure`。
