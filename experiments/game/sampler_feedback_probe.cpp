// Read-only D3D12 capability queries; does not create feedback resources.
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <iomanip>
#include <iostream>
using Microsoft::WRL::ComPtr;
static void hr(const char* label,HRESULT status) {
    std::cout<<label<<"_hr=0x"<<std::hex<<std::setw(8)<<std::setfill('0')<<static_cast<unsigned long>(status)<<std::dec<<'\n';
}
int main() {
    ComPtr<IDXGIFactory6> factory;
    HRESULT result=CreateDXGIFactory1(IID_PPV_ARGS(&factory));
    if(FAILED(result)) { hr("factory",result); return 1; }
    unsigned count=0;
    for(UINT i=0;;++i) {
        ComPtr<IDXGIAdapter1> adapter;
        result=factory->EnumAdapters1(i,&adapter);
        if(result==DXGI_ERROR_NOT_FOUND) break;
        if(FAILED(result)) { hr("enumeration",result); return 1; }
        DXGI_ADAPTER_DESC1 desc{}; result=adapter->GetDesc1(&desc);
        if(FAILED(result)) { hr("adapter_description",result); continue; }
        std::wcout<<L"adapter="<<desc.Description<<L" software="<<((desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)!=0)<<L'\n'; ++count;
        ComPtr<ID3D12Device> device;
        result=D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device));
        hr("create_device",result); if(FAILED(result)) continue;
        D3D12_FEATURE_DATA_D3D12_OPTIONS7 options{};
        result=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS7,&options,sizeof(options));
        hr("options7",result);
        if(SUCCEEDED(result)) std::cout<<"sampler_feedback_tier="<<unsigned(options.SamplerFeedbackTier)<<'\n';
        D3D12_FEATURE_DATA_SHADER_MODEL model{D3D_SHADER_MODEL_6_5};
        result=device->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL,&model,sizeof(model));
        hr("shader_model_6_5",result);
        if(SUCCEEDED(result)) std::cout<<"highest_shader_model_hex=0x"<<std::hex<<unsigned(model.HighestShaderModel)<<std::dec<<'\n';
        for(auto format:{DXGI_FORMAT_SAMPLER_FEEDBACK_MIN_MIP_OPAQUE,DXGI_FORMAT_SAMPLER_FEEDBACK_MIP_REGION_USED_OPAQUE}) {
            D3D12_FEATURE_DATA_FORMAT_SUPPORT support{}; support.Format=format;
            result=device->CheckFeatureSupport(D3D12_FEATURE_FORMAT_SUPPORT,&support,sizeof(support));
            std::cout<<"format="<<unsigned(format)<<'\n'; hr("format_support",result);
            if(SUCCEEDED(result)) std::cout<<"support1=0x"<<std::hex<<unsigned(support.Support1)<<" support2=0x"<<unsigned(support.Support2)<<std::dec<<'\n';
        }
    }
    if(!count) std::cout<<"no_adapters_enumerated\n";
}
