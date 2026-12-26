# Issue #63: Sampler Feedback 機能照会

`experiments/game/sampler_feedback_probe.cpp` はDXGIアダプターごとに D3D12 device を作成し、`D3D12_FEATURE_D3D12_OPTIONS7`、shader model 6.5、2種類のopaque sampler feedback formatの `D3D12_FEATURE_FORMAT_SUPPORT` を照会します。HRESULTを常に表示し、失敗した照会値は出しません。失敗は未確認であって非対応の証明ではありません。Basic Render Driverなどのソフトウェアアダプターも別に列挙します。

Windows、NVIDIA GeForce RTX 4070 Ti、driver 32.0.16.2147、clang-cl `/O2 /MD` での照会では、全HRESULTは0、SamplerFeedbackTierは数値90（Tier 0.9）、shader model 6.5の要求に対する応答は `0x65`。opaque format 189/190 のsupport1は `0x1020`、support2は `0x8000` でした。Microsoft Basic Render Driverはソフトウェアとして表示され、tier数値100、同shader modelおよび同format flagsを返しました。shader modelの回答は6.5を要求した際の結果で、実機の最大値を示すものではありません。

この照会は機能フラグを読んだだけです。feedback textureやsamplerの作成、シェーダーによる記録、DXRステージの実行、結果のresolve、タイル常駐、画質、VRAM、GPU時間は検証していません。対応tierだけから要求した全使用方法が成功するとは結論できません。失敗理由やフォーマットの各ビットを解釈する際は実行環境のSDKと[Microsoft仕様](https://github.com/microsoft/DirectX-Specs/blob/master/d3d/SamplerFeedback.md)に照らして確認してください。
