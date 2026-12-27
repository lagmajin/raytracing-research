# Stochastic texture pair CPU 短縮実行

CPU 既存バイナリで CLI と出力 JSON の整合を短時間確認する例。画質や性能の結論を出す測定条件ではない。

```powershell
python experiments/game/benchmark_stochastic_texture_pair.py `
  --backend cpu `
  --out out/game/stochastic-texture-pair-cpu-short `
  --width 8 --spp 2 --shared-spp 3 --reference-spp 4 `
  --seeds 1709 1877 2027 2357
```

実行時の確認事項:

- `report.json` に `spp: 2` と `shared_spp: 3` が記録され、各行も filtered は 2 SPP、shared は 3 SPP。
- 各 seed の filtered/shared 行が対になり、実行順は seed 順で filtered→shared、shared→filtered と交互。
- 4 seed、計 8 行を確認。CPU renderer は正常終了。
- 短縮出力先は `out/game/stochastic-texture-pair-cpu-short`。

この実行では MSE の shared/filtered 平均比は 1.013、render time 比は 1.485 だった。各 mode の SPP が異なる小規模動作確認値であり、測定誤差や実行時間のばらつきも評価していないため、性能差の根拠にはしない。
