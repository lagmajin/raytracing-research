#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <iostream>
#include <iomanip>

using Microsoft::WRL::ComPtr;
static void hrValue(const char* name,HRESULT hr) {
    std::cout<<name<<"=0x"<<std::hex<<std::setw(8)<<std::setfill('0')<<static_cast<unsigned>(hr)<<std::dec<<'\n';
}
int main() {
    ComPtr<IDXGIFactory6> factory;
    HRESULT hr=CreateDXGIFactory2(0,IID_PPV_ARGS(&factory));
    if(FAILED(hr)) { hrValue("factory",hr); return 1; }
    unsigned found=0;
    for(UINT i=0;;++i) {
        ComPtr<IDXGIAdapter1> adapter;
        hr=factory->EnumAdapterByGpuPreference(i,DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE,IID_PPV_ARGS(&adapter));
        if(hr==DXGI_ERROR_NOT_FOUND) break;
        if(FAILED(hr)) { hrValue("enum_adapter",hr); return 1; }
        DXGI_ADAPTER_DESC1 desc{};
        if(FAILED(adapter->GetDesc1(&desc)) || (desc.Flags&DXGI_ADAPTER_FLAG_SOFTWARE)) continue;
        ++found;
        char name[1024]{};
        WideCharToMultiByte(CP_UTF8,0,desc.Description,-1,name,sizeof(name),nullptr,nullptr);
        std::cout<<"adapter="<<name<<"\nvendor_id=0x"<<std::hex<<desc.VendorId<<" device_id=0x"<<desc.DeviceId<<std::dec<<'\n';
        LARGE_INTEGER driver{};
        hr=adapter->CheckInterfaceSupport(__uuidof(IDXGIDevice),&driver);
        if(SUCCEEDED(hr)) {
            const auto bits=static_cast<unsigned long long>(driver.QuadPart);
            std::cout<<"driver_version="<<((bits>>48)&0xffff)<<'.'<<((bits>>32)&0xffff)<<'.'<<((bits>>16)&0xffff)<<'.'<<(bits&0xffff)<<'\n';
        } else hrValue("driver_version_query",hr);
        ComPtr<ID3D12Device> device;
        hr=D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_12_0,IID_PPV_ARGS(&device));
        hrValue("create_device",hr);
        if(FAILED(hr)) { std::cout<<"work_graphs=unknown\n"; continue; }
        D3D12_FEATURE_DATA_D3D12_OPTIONS21 options{};
        hr=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS21,&options,sizeof(options));
        hrValue("options21",hr);
        if(FAILED(hr)) std::cout<<"work_graphs=unknown (feature query failed)\n";
        else {
            const unsigned tier=static_cast<unsigned>(options.WorkGraphsTier);
            std::cout<<"work_graphs_tier="<<tier<<"\nwork_graphs="<<(tier==0?"not_supported":tier>=10?"supported":"unknown_tier")<<'\n';
        }
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 ray{};
        hr=device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5,&ray,sizeof(ray));
        hrValue("options5",hr);
        if(SUCCEEDED(hr)) std::cout<<"raytracing_tier="<<unsigned(ray.RaytracingTier)<<'\n';
    }
    if(!found) std::cout<<"adapter=none\n";
    HMODULE core=GetModuleHandleW(L"D3D12Core.dll");
    wchar_t path[32768]{};
    if(core && GetModuleFileNameW(core,path,32768)) {
        char output[65536]{};
        WideCharToMultiByte(CP_UTF8,0,path,-1,output,sizeof(output),nullptr,nullptr);
        std::cout<<"loaded_core="<<output<<'\n';
    } else std::cout<<"loaded_core=unknown\n";
    return 0;
}
