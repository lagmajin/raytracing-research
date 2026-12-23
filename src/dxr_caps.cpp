#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <string>

using Microsoft::WRL::ComPtr;

// Select the matching app-local preview runtime through the D3D12 loader.
extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion = D3D12_PREVIEW_SDK_VERSION;
__declspec(dllexport) extern const char* D3D12SDKPath = ".\\D3D12\\";
}

static void printHr(const char* name, HRESULT hr) {
    std::cout << name << "=0x" << std::hex << static_cast<unsigned long>(hr) << std::dec << "\n";
}

int main(int argc, char** argv) {
    bool require = false, warp = false, noExperimental = false;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--require-dxr2") require = true;
        else if (arg == "--warp") warp = true;
        else if (arg == "--no-experimental") noExperimental = true;
        else { std::cerr << "usage: rt_dxr_caps [--warp] [--require-dxr2] [--no-experimental]\n"; return 2; }
    }
    if (warp) {
        wchar_t exe[32768]{};
        if (!GetModuleFileNameW(nullptr, exe, 32768)) return 1;
        auto dll = std::filesystem::path(exe).parent_path() / L"d3d10warp.dll";
        if (!LoadLibraryW(dll.c_str())) {
            std::cerr << "Cannot load preview WARP DLL, error=" << GetLastError() << "\n";
            return 1;
        }
    }
    std::cout << "Agility preview SDK=" << D3D12SDKVersion << "\n";
    const UUID features[] = {D3D12ExperimentalShaderModels, D3D12RaytracingPreview};
    HRESULT enable = noExperimental ? E_FAIL : D3D12EnableExperimentalFeatures(2, features, nullptr, nullptr);
    if (noExperimental) std::cout << "EnableExperimentalFeatures=skipped\n";
    else printHr("EnableExperimentalFeatures", enable);
    ComPtr<IDXGIFactory6> factory;
    HRESULT hr = CreateDXGIFactory2(0, IID_PPV_ARGS(&factory));
    if (FAILED(hr)) { printHr("CreateDXGIFactory2", hr); return 1; }
    bool supported = false, found = false;
    for (UINT i = 0;; ++i) {
        ComPtr<IDXGIAdapter1> adapter;
        if (warp) {
            if (i != 0) break;
            hr = factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter));
        } else {
            hr = factory->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, IID_PPV_ARGS(&adapter));
        }
        if (hr == DXGI_ERROR_NOT_FOUND) break;
        if (FAILED(hr)) { printHr("EnumAdapter", hr); break; }
        DXGI_ADAPTER_DESC1 desc{};
        if (FAILED(adapter->GetDesc1(&desc)) || (!warp && (desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE))) continue;
        char name[512]{};
        WideCharToMultiByte(CP_UTF8, 0, desc.Description, -1, name, sizeof(name), nullptr, nullptr);
        std::cout << "adapter=" << name << "\n";
        ComPtr<ID3D12Device> device;
        hr = D3D12CreateDevice(adapter.Get(), warp ? D3D_FEATURE_LEVEL_11_0 : D3D_FEATURE_LEVEL_12_1,
                               IID_PPV_ARGS(&device));
        printHr("CreateDevice", hr);
        if (FAILED(hr)) continue;
        found = true;
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 tier{};
        hr = device->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5, &tier, sizeof(tier));
        printHr("Options5", hr);
        std::cout << "raytracing_tier=" << unsigned(tier.RaytracingTier)/10 << "."
                  << unsigned(tier.RaytracingTier)%10 << "\n";
        ComPtr<ID3D12Device16> device16;
        hr = device.As(&device16);
        printHr("Device16", hr);
        if (SUCCEEDED(hr)) {
            D3D12_FEATURE_DATA_D3D12_OPTIONS_RAYTRACING2 options{};
            hr = device16->CheckFeatureSupport1(D3D12_FEATURE_D3D12_OPTIONS_RAYTRACING2, &options,
                                               sizeof(options), D3D12_PREVIEW_SDK_VERSION);
            printHr("OptionsRaytracing2", hr);
            std::cout << "clusters_and_ptlas=" << (SUCCEEDED(hr) && options.ClustersAndPTLASSupported)
                      << " compressed1_preferred=" << (SUCCEEDED(hr) && options.TemplateInstancePrefersCOMPRESSED1) << "\n";
            supported |= SUCCEEDED(enable) && SUCCEEDED(hr) && options.ClustersAndPTLASSupported;
        }
    }
    HMODULE core = GetModuleHandleW(L"D3D12Core.dll");
    wchar_t path[32768]{};
    if (core && GetModuleFileNameW(core, path, 32768)) {
        char utf8[65536]{};
        WideCharToMultiByte(CP_UTF8, 0, path, -1, utf8, sizeof(utf8), nullptr, nullptr);
        std::cout << "loaded_core=" << utf8 << "\n";
    } else {
        std::cout << "loaded_core=unknown\n";
    }
    std::cout << "dxr2_supported=" << supported << "\n";
    if (!found) return 1;
    return require && !supported ? 3 : 0;
}
