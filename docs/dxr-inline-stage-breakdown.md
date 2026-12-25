# DXR inline 通常経路の stage 内訳（resident）

Issue #23 の「どこを高速化すべきか」を通常 inline 経路（非 wavefront）で確認するため、既存の GPU timestamp / wall / copy-wait 計測を 256²/512² で並べた。wavefront の per-dispatch probe（`docs/wavefront-primary.md`）と補完関係にあり、shadow stage ablation（`docs/dxr-shadow-stage-ablation.md`）のような HLSL 切り分けではない。

## 条件

- RTX 4070 Ti / NVIDIA driver 621.47 / Windows 11 / Release `rt_dxr.exe` (DXR 1.1 inline)
- cornell / many_lights / specular（`scenes/*.rt` を 256²/512² にした一時 scene）
- 32 spp, max depth 6, `--no-stats --static-no-stats --resident 31`
- GPU dispatch timestamp = render dispatch 範囲（AS build / PSO / readback / ファイル保存を含まない）。`copy` = output+counter readback copy の GPU timestamp、`wait` = submit 後の fence wait を含む CPU wall（同一 process 内 resident 31 回の中央値）。`gpu_as_build_ms` = process 内で 1 回の AS build timestamp。

## 結果（中央値, ms）

| res | scene | dispatch (GPU) | copy (GPU) | wait (CPU wall) | AS build (GPU, 1回) |
|---:|---|---:|---:|---:|---:|
| 256 | cornell | 2.825 | 0.037 | 2.918 | 0.167 |
| 256 | many_lights | 1.544 | 0.038 | 1.665 | 0.198 |
| 256 | specular | 2.348 | 0.038 | 2.514 | 0.159 |
| 512 | cornell | 8.736 | 0.160 | 8.943 | 0.158 |
| 512 | many_lights | 5.786 | 0.158 | 6.015 | 0.202 |
| 512 | specular | 8.931 | 0.159 | 9.132 | 0.156 |

生データ: [dxr-inline-stage-breakdown-256-512.json](measurements/dxr-inline-stage-breakdown-256-512.json)

## 読み（限定）

- resident steady-state では dispatch が支配し、readback copy は 256² で ~0.04ms / 512² で ~0.16ms、AS build は 1 回あたり ~0.16–0.20ms（解像度ではなく scene 内容に依存する傾向は shadow-stage-ablation の観察と整合）だった。
- これは「dispatch 外の固定費が小さい」ことの確認で、dispatch 内のどの計算（shadow/material/NEE 等）が支配かは分解しない（shadow だけは `docs/dxr-shadow-stage-ablation.md` の biased ablation で上限 26–28% を観測済み）。
- 1 GPU / 1 driver / 2 解像度 / 3 scene / 固定 seed・設定の GPU 実測。32 spp・depth 6 の通常 inline 経路に限定し、他 GPU・他シーン・画質改善量・CPU 実装へは一般化しない。Nsight GPU counter（lane/cache/spill）は未測定。
