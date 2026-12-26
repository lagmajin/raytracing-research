# DXR closest-hit と Sampler Feedback の試行：GPU TDR で停止

Issue #63 の [compute実験](sampler-feedback-runtime.md)を受け、`experiments/game/sampler_feedback_dxr.hlsl` は単一三角形への8レイ（5 hit / 3 miss）の closest-hit shader から、compute実験と同じ5つの `WriteSamplerFeedbackLevel` 要求を出す。`sampler_feedback_dxr.cpp` はBLAS/TLAS、computeとDXR各々の4×4 feedback decode、ヒット結果を比べるための**未完成の独立試験**。通常レンダラーに組み込まない。

## 観測と停止

- `dxc -T lib_6_5` によるraygeneration / closest-hit / miss shaderのコンパイルは成功した。DXIL dumpにも `TraceRay` と closest-hit の `dx.op.writeSamplerFeedbackLevel` が存在する。これはGPU実行成功を意味しない。
- Windows `10.0.26300.0`、NVIDIA RTX 4070 Ti、driver `32.0.16.2147`、D3D12 debug layer有効で実行したところ、2回目にはフェンス待ち後の `GetDeviceRemovedReason` が `0x887A0006`（DXGI_ERROR_DEVICE_HUNG）を返した。readbackの値は無効であり、ヒット結果やフィードバック値を評価しない。
- Application の Windows Error Reporting 記録には、実行時刻付近の `LiveKernelEvent 141`、`LKD_0x141_Tdr:6_IMAGE_nvlddmkm.sys_Ada` が2件ある。これはGPU watchdog / TDRと整合するが、個々のシェーダー命令や、GPU・ドライバー・呼び出しコードのどこが原因かを特定するものではない。
- DREDは試行時に有効化・採取しておらず、breadcrumbやpage fault情報はない。debug layerを有効にしたが、device removal後に正当な全情報を回収できたわけではないため、検証メッセージがないことを正しさの証明としない。

追加のGPU実行やシステム設定変更はせず停止した。誤った再実行を防ぐため、C++試験は既定ビルドでGPU作成前に終了コード77を返す。実験用のマクロでガードを外せるが、この記録は再実行を推奨するものではない。30秒のCPU待機上限と各64 MiBのbuffer制限はGPU watchdogの発生を防げない。

## 静的確認と未確定点

[Microsoftの仕様](https://microsoft.github.io/DirectX-Specs/d3d/SamplerFeedback.html)は `WriteSamplerFeedbackLevel` を非pixel shaderでも使えると記載する。今回のshaderに対するDXCのコンパイルも成功した。一方、同一command listにBLAS/TLAS構築、computeのfeedback書込み、DXR dispatch、decode/readbackをまとめており、フェンスやbreadcrumbで段階ごとに区切っていなかった。停止箇所をclosest-hit、Sampler Feedback、加速構造、shader table、同期、またはドライバーに絞ることはできない。過去の独立compute実験の成功は、今回のcommand listがcompute段階を完了した証拠ではない。

静的には各AS・scratch・shader table・feedbackリソースの寿命はdispatch完了まで保持され、BLASとTLASの構築後にUAV barrierがある。ただしレビューだけではアドレス、境界、ABI、driver固有の制約、同期の完全性は証明できない。DXR shader内の要求が実際に記録されたか、computeとの差、画像、性能、非居住texture、page streamingはすべて未検証。将来の切り分けは専用の隔離環境で、レイ追跡のみ、feedback書込みなし、段階別の実行・診断などに分け、再びdevice removalが出た時点で止める必要がある。
