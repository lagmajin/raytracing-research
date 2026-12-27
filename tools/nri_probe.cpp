#include <NRI.h>
#include <Extensions/NRIDeviceCreation.h>
#include <Extensions/NRIHelper.h>
#include <Extensions/NRIRayTracing.h>

#include <cstring>
#include <iostream>

#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
extern "C" {
__declspec(dllexport) extern const UINT D3D12SDKVersion = 620;
__declspec(dllexport) extern const char* D3D12SDKPath = ".\\D3D12\\";
}
#endif

namespace {

bool selectApi(const char* value, nri::GraphicsAPI& api) {
    if (std::strcmp(value, "d3d12") == 0) {
        api = nri::GraphicsAPI::D3D12;
        return true;
    }
    if (std::strcmp(value, "vk") == 0 || std::strcmp(value, "vulkan") == 0) {
        api = nri::GraphicsAPI::VK;
        return true;
    }
    if (std::strcmp(value, "auto") == 0) {
#if defined(_WIN32)
        api = nri::GraphicsAPI::D3D12;
#else
        api = nri::GraphicsAPI::VK;
#endif
        return true;
    }
    return false;
}

} // namespace

int main(int argc, char** argv) {
    if (argc > 2) {
        std::cerr << "usage: rt_nri_probe [auto|d3d12|vk]\n";
        return 2;
    }

    nri::GraphicsAPI requestedApi{};
    if (!selectApi(argc == 2 ? argv[1] : "auto", requestedApi)) {
        std::cerr << "usage: rt_nri_probe [auto|d3d12|vk]\n";
        return 2;
    }
#if !defined(_WIN32)
    if (requestedApi == nri::GraphicsAPI::D3D12) {
        std::cerr << "nri_probe=failed reason=D3D12 backend is only built on Windows\n";
        return 2;
    }
#endif

    nri::DeviceCreationDesc creation{};
    creation.graphicsAPI = requestedApi;
    creation.enableNRIValidation = true;

    nri::Device* device = nullptr;
    const nri::Result createResult = nri::nriCreateDevice(creation, device);
    if (createResult != nri::Result::SUCCESS || device == nullptr) {
        std::cerr << "nri_probe=failed phase=create_device api="
                  << nri::nriGetGraphicsAPIString(requestedApi)
                  << " result=" << static_cast<int>(createResult) << "\n";
        return 1;
    }

    nri::CoreInterface core{};
    const nri::Result coreResult = nri::nriGetInterface(
        *device, "CoreInterface", sizeof(nri::CoreInterface), &core);
    if (coreResult != nri::Result::SUCCESS) {
        nri::nriDestroyDevice(device);
        std::cerr << "nri_probe=failed phase=get_core_interface result="
                  << static_cast<int>(coreResult) << "\n";
        return 1;
    }

    const nri::DeviceDesc& deviceDesc = core.GetDeviceDesc(*device);
    nri::RayTracingInterface rayTracing{};
    const nri::Result rtResult = nri::nriGetInterface(
        *device, "RayTracingInterface", sizeof(nri::RayTracingInterface), &rayTracing);
    const uint8_t rtTier = deviceDesc.tiers.rayTracing;
    const bool rtInterface = rtResult == nri::Result::SUCCESS;
    const bool rtPipeline = rtTier >= 1 && rtInterface;
    const bool rayQuery = rtTier >= 2 && rtInterface;

    std::cout << "nri_probe=ok api="
              << nri::nriGetGraphicsAPIString(deviceDesc.graphicsAPI)
              << " device=\"" << deviceDesc.adapterDesc.name << "\""
              << " nri_version=" << deviceDesc.nriVersion
              << " rt_tier=" << static_cast<unsigned>(rtTier)
              << " rt_interface=" << (rtInterface ? "available" : "unavailable")
              << " ray_pipeline=" << (rtPipeline ? "available" : "unavailable")
              << " ray_query=" << (rayQuery ? "available" : "unavailable")
              << "\n";

    nri::nriDestroyDevice(device);
    return 0;
}
