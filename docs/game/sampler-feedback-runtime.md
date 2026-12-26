# Sampler Feedback の書込み・デコード実行

Issue #63 の[機能照会](sampler-feedback-probe.md)に続く、独立した D3D12 compute 実験。64×64・7 mip の通常の `R8G8B8A8_UNORM` texture と、mip region 16×16 の `SAMPLER_FEEDBACK_MIN_MIP_OPAQUE` を組にする。HLSL から point sampler と明示LODを使って5回 `WriteSamplerFeedbackLevel` を発行し、`R8_UINT` の4×4 texture にdecodeして readback する。初期clearと要求後の再clearはそれぞれ別のdecode結果で確認する。paired texture の色データ自体は参照しない。

要求の位置とLODは `(0,0):2,1`、`(1,0):3`、`(2,1):0`、`(3,3):4`。座標は4×4 feedback領域の番号で、複数要求には最も細かいmipが必要。**単一セルのみの更新を仮定しない。** [Microsoft の仕様](https://microsoft.github.io/DirectX-Specs/d3d/SamplerFeedback.html)では、特定のmipへの要求が対応する複数のmip-0領域に保守的に展開され得る。CPU側では、要求セルのみ更新する上限と、各mipについて揃えられた `2^LOD` 領域へ展開した下限を計算済みの配列として保持し、読み戻し16セルすべてがその範囲に入るか検査する。これはこの固定テストの範囲検査で、他のフィルタ・境界・ハードウェア一般についての完全な仕様適合検査ではない。

2026-12-26、Windows `10.0.26300.0`、NVIDIA GeForce RTX 4070 Ti、driver `32.0.16.2147`、Sampler Feedback Tier 0.9、Windows SDK `10.0.26100.0`、clang++ 22.1.3、DXC `1.9.0.5180` で実行。D3D12 debug layer有効の3回とも、error/corruptionは0件。初回clearと再clearはどちらも16/16が255。要求後のdecodeは各回次のとおりで、16/16がCPUの許容範囲内だった。

```text
1 1 2 2
1 1 0 2
2 2 2 2
2 2 2 2
```

実際には4セルへ5回要求したが、mip1/mip2などの保守的展開により単一セル更新と比べ14セルでより細かいmipが記録された。mip2要求が全面を2以下にするため、未使用セルが255のままとは限らない。最初の素朴なCPU参照はそこを考慮せず失敗し、仕様に照らして範囲を修正した。この差は検出精度・余分な読み込みへの影響があるものの、実際の転送量や画質は測っていない。

今回 `GetResourceAllocationInfo2` で得たopaque feedback配分は65,536バイト、4×4 R8の1枚のコピー可能readback footprintは行ピッチを含め772バイト。コピー用の3枚の中間texture・3個のreadback・target texture・descriptorなどの総VRAMは集計していない。アロケーション上限64 MiB、readback上限1 MiB、GPU待機上限30秒を設ける。機能照会失敗・非対応・debug layer不在は終了コード77、設定・実行・照合エラーは1とする。照会失敗を非対応と断定しない。

```powershell
dxc -T cs_6_5 -E main -O3 -Fo build/sampler_feedback_minimal.dxil experiments/game/sampler_feedback_minimal.hlsl
clang++ -std=c++17 -O2 experiments/game/sampler_feedback_run.cpp -o build/sampler_feedback_run.exe -ld3d12 -ldxgi
build/sampler_feedback_run.exe build/sampler_feedback_minimal.dxil --debug
```

`--debug` は任意。実際のテクスチャ読取り、タイルの非居住・ロード・page table、DXR shader、ray coneからのLOD、分割mipの全パターン、GPU時間、画像と転送費は未検証。computeで記録できたことをDXRステージでの成功や実際の性能改善と同一視しない。通常レンダラーには組み込まない。
