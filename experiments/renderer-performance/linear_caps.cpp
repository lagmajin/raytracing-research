// Build against Direct3D Agility 1.722.1-preview, separately from the renderer.
// Place the executable in the unpacked package root.
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <iostream>
#include <string>

extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion=D3D12_PREVIEW_SDK_VERSION;
__declspec(dllexport) extern const char* D3D12SDKPath=".\\build\\native\\bin\\x64\\";
}
using Microsoft::WRL::ComPtr;

int main(int argc,char** argv) {
    bool preview=argc==2 && std::string(argv[1])=="--preview";
    if(preview) {
        HRESULT hr=D3D12EnableExperimentalFeatures(1,&D3D12ExperimentalShaderModels,nullptr,nullptr);
        if(FAILED(hr)) { std::cerr<<"enable failed "<<hr<<"\n"; return 1; }
    }
    ComPtr<IDXGIFactory6> factory;
    if(FAILED(CreateDXGIFactory2(0,IID_PPV_ARGS(&factory)))) return 2;
    ComPtr<IDXGIAdapter1> adapter;
    if(FAILED(factory->EnumAdapterByGpuPreference(0,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,
                                                  IID_PPV_ARGS(&adapter)))) return 3;
    DXGI_ADAPTER_DESC1 desc{};
    adapter->GetDesc1(&desc);
    ComPtr<ID3D12Device> device;
    HRESULT hr=D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_1,IID_PPV_ARGS(&device));
    if(FAILED(hr)) { std::cerr<<"device failed "<<hr<<"\n"; return 4; }
    D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_HIGHEST_SHADER_MODEL};
    HRESULT shader=device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&sm,sizeof(sm));
    D3D12_FEATURE_DATA_LINEAR_ALGEBRA_SUPPORT tier{};
    HRESULT support=device->CheckFeatureSupport(D3D12_FEATURE_LINEAR_ALGEBRA_SUPPORT,&tier,sizeof(tier));
    for(auto in:{D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT16,D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT32})
    for(auto out:{D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT16,D3D12_LINEAR_ALGEBRA_DATATYPE_FLOAT32}) {
        D3D12_FEATURE_DATA_LINEAR_ALGEBRA_MATRIX_OPERATION_SUPPORT op{};
        op.OperationType=D3D12_LINEAR_ALGEBRA_OPERATION_TYPE_THREAD_VECTOR_MATRIX_MULTIPLY;
        auto& mul=op.ThreadVectorMatrixMultiply;
        mul.VectorInputType=mul.MatrixInputType=in;
        mul.VectorResultType=mul.BiasInputType=out;
        HRESULT query=device->CheckFeatureSupport(D3D12_FEATURE_LINEAR_ALGEBRA_MATRIX_OPERATION_SUPPORT,&op,sizeof(op));
        std::cout<<"{\"device\":"<<desc.DeviceId<<",\"preview\":"<<preview<<",\"sm_hr\":"<<shader
                 <<",\"sm\":"<<sm.HighestShaderModel<<",\"support_hr\":"<<support
                 <<",\"tier\":"<<tier.LinearAlgebraTier<<",\"in\":"<<in<<",\"out\":"<<out
                 <<",\"op_hr\":"<<query<<",\"flags\":"<<mul.SupportFlags<<"}\n";
    }
}
