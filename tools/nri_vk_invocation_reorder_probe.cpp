#include <NRI.h>
#include <Extensions/NRIDeviceCreation.h>
#include <Extensions/NRIWrapperVK.h>

#include <vulkan/vulkan.h>

#include <cstring>
#include <iostream>
#include <string>
#include <vector>

namespace {

constexpr const char* kSerExtension = VK_NV_RAY_TRACING_INVOCATION_REORDER_EXTENSION_NAME;

struct Candidate {
    VkPhysicalDevice physical = VK_NULL_HANDLE;
    VkPhysicalDeviceProperties properties{};
    uint32_t queueFamily = UINT32_MAX;
    bool extension = false;
    bool feature = false;
};

bool hasExtension(VkPhysicalDevice physical, const char* name) {
    uint32_t count = 0;
    if (vkEnumerateDeviceExtensionProperties(physical, nullptr, &count, nullptr) != VK_SUCCESS)
        return false;
    std::vector<VkExtensionProperties> extensions(count);
    if (vkEnumerateDeviceExtensionProperties(physical, nullptr, &count, extensions.data()) != VK_SUCCESS)
        return false;
    for (const VkExtensionProperties& extension : extensions) {
        if (std::strcmp(extension.extensionName, name) == 0)
            return true;
    }
    return false;
}

Candidate inspect(VkPhysicalDevice physical) {
    Candidate candidate{};
    candidate.physical = physical;
    vkGetPhysicalDeviceProperties(physical, &candidate.properties);
    candidate.extension = hasExtension(physical, kSerExtension);
    if (candidate.extension) {
        VkPhysicalDeviceRayTracingInvocationReorderFeaturesNV reorder{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_INVOCATION_REORDER_FEATURES_NV};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
        features.pNext = &reorder;
        vkGetPhysicalDeviceFeatures2(physical, &features);
        candidate.feature = reorder.rayTracingInvocationReorder == VK_TRUE;
    }

    uint32_t familyCount = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &familyCount, nullptr);
    std::vector<VkQueueFamilyProperties> families(familyCount);
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &familyCount, families.data());
    for (uint32_t i = 0; i < familyCount; ++i) {
        const VkQueueFlags required = VK_QUEUE_GRAPHICS_BIT | VK_QUEUE_COMPUTE_BIT;
        if (families[i].queueCount && (families[i].queueFlags & required) == required) {
            candidate.queueFamily = i;
            break;
        }
    }
    return candidate;
}

void destroyNri(nri::Device*& device) {
    if (device) {
        nri::nriDestroyDevice(device);
        device = nullptr;
    }
}

} // namespace

int main(int argc, char** argv) {
    const bool enable = argc == 2 && std::strcmp(argv[1], "--enable-ser") == 0;
    if (argc > 2 || (argc == 2 && !enable)) {
        std::cerr << "usage: rt_nri_vk_ser_probe [--enable-ser]\n";
        return 2;
    }

    VkApplicationInfo application{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    application.pApplicationName = "rt_nri_vk_ser_probe";
    application.applicationVersion = 1;
    application.pEngineName = "raytracing-research";
    application.engineVersion = 1;
    application.apiVersion = VK_API_VERSION_1_2;
    VkInstanceCreateInfo instanceInfo{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    instanceInfo.pApplicationInfo = &application;

    VkInstance instance = VK_NULL_HANDLE;
    VkResult result = vkCreateInstance(&instanceInfo, nullptr, &instance);
    if (result != VK_SUCCESS) {
        std::cerr << "nri_vk_ser=failed phase=create_instance vk_result=" << result << "\n";
        return 1;
    }

    uint32_t physicalCount = 0;
    result = vkEnumeratePhysicalDevices(instance, &physicalCount, nullptr);
    if (result != VK_SUCCESS || physicalCount == 0) {
        std::cerr << "nri_vk_ser=failed phase=enumerate_devices vk_result=" << result << "\n";
        vkDestroyInstance(instance, nullptr);
        return 1;
    }
    std::vector<VkPhysicalDevice> physicalDevices(physicalCount);
    result = vkEnumeratePhysicalDevices(instance, &physicalCount, physicalDevices.data());
    if (result != VK_SUCCESS) {
        std::cerr << "nri_vk_ser=failed phase=enumerate_devices vk_result=" << result << "\n";
        vkDestroyInstance(instance, nullptr);
        return 1;
    }

    std::vector<Candidate> candidates;
    candidates.reserve(physicalCount);
    for (VkPhysicalDevice physical : physicalDevices)
        candidates.push_back(inspect(physical));
    auto selected = candidates.begin();
    for (auto it = candidates.begin(); it != candidates.end(); ++it) {
        if (it->extension && it->feature) {
            selected = it;
            break;
        }
    }
    const Candidate& candidate = *selected;
    const bool supported = candidate.extension && candidate.feature && candidate.queueFamily != UINT32_MAX;
    std::cout << "nri_vk_ser=query device=\"" << candidate.properties.deviceName << "\""
              << " api_version=" << VK_VERSION_MAJOR(candidate.properties.apiVersion) << "."
              << VK_VERSION_MINOR(candidate.properties.apiVersion)
              << " vendor_id=0x" << std::hex << candidate.properties.vendorID << std::dec
              << " extension=" << (candidate.extension ? "available" : "unavailable")
              << " feature=" << (candidate.feature ? "available" : "unavailable")
              << " queue=" << (candidate.queueFamily != UINT32_MAX ? "available" : "unavailable")
              << " opt_in=" << (enable ? "enabled" : "query_only") << "\n";
    if (!supported) {
        std::cout << "nri_vk_ser=unsupported extension=" << kSerExtension
                  << " reason=" << (!candidate.extension ? "device_extension_missing" :
                       !candidate.feature ? "feature_not_supported" : "graphics_compute_queue_missing")
                  << "\n";
        vkDestroyInstance(instance, nullptr);
        return enable ? 3 : 0;
    }
    if (!enable) {
        vkDestroyInstance(instance, nullptr);
        return 0;
    }

    // VK_NV_ray_tracing_invocation_reorder depends on the KHR ray tracing
    // pipeline, which in turn depends on acceleration structure and deferred
    // host operations. The feature chain explicitly opts into SER.
    const char* deviceExtensions[] = {
        VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME,
        VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,
        VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME,
        VK_KHR_RAY_TRACING_MAINTENANCE_1_EXTENSION_NAME,
        VK_NV_RAY_TRACING_INVOCATION_REORDER_EXTENSION_NAME,
    };
    for (const char* extension : deviceExtensions) {
        if (!hasExtension(candidate.physical, extension)) {
            std::cout << "nri_vk_ser=unsupported extension=" << extension
                      << " reason=dependency_missing\n";
            vkDestroyInstance(instance, nullptr);
            return 3;
        }
    }
    const float priority = 1.0f;
    VkDeviceQueueCreateInfo queueInfo{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    queueInfo.queueFamilyIndex = candidate.queueFamily;
    queueInfo.queueCount = 1;
    queueInfo.pQueuePriorities = &priority;
    VkPhysicalDeviceRayTracingInvocationReorderFeaturesNV reorder{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_INVOCATION_REORDER_FEATURES_NV};
    reorder.rayTracingInvocationReorder = VK_TRUE;
    VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    deviceInfo.pNext = &reorder;
    deviceInfo.queueCreateInfoCount = 1;
    deviceInfo.pQueueCreateInfos = &queueInfo;
    deviceInfo.enabledExtensionCount = static_cast<uint32_t>(std::size(deviceExtensions));
    deviceInfo.ppEnabledExtensionNames = deviceExtensions;

    VkDevice vkDevice = VK_NULL_HANDLE;
    result = vkCreateDevice(candidate.physical, &deviceInfo, nullptr, &vkDevice);
    if (result != VK_SUCCESS) {
        std::cerr << "nri_vk_ser=failed phase=enable_extension vk_result=" << result << "\n";
        vkDestroyInstance(instance, nullptr);
        return 1;
    }

    nri::QueueFamilyVKDesc queueFamily{};
    queueFamily.queueNum = 1;
    queueFamily.queueType = nri::QueueType::GRAPHICS;
    queueFamily.familyIndex = candidate.queueFamily;
    const char* enabledDeviceExtensions[] = {
        VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME,
        VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME,
        VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME,
        VK_KHR_RAY_TRACING_MAINTENANCE_1_EXTENSION_NAME,
        VK_NV_RAY_TRACING_INVOCATION_REORDER_EXTENSION_NAME,
    };
    nri::DeviceCreationVKDesc nriCreation{};
    nriCreation.vkBindingOffsets = {};
    nriCreation.vkExtensions.deviceExtensions = enabledDeviceExtensions;
    nriCreation.vkExtensions.deviceExtensionNum = static_cast<uint32_t>(std::size(enabledDeviceExtensions));
    nriCreation.vkInstance = instance;
    nriCreation.vkDevice = vkDevice;
    nriCreation.vkPhysicalDevice = candidate.physical;
    nriCreation.queueFamilies = &queueFamily;
    nriCreation.queueFamilyNum = 1;
    nriCreation.minorVersion = static_cast<uint8_t>(VK_VERSION_MINOR(candidate.properties.apiVersion));
    nriCreation.enableNRIValidation = true;

    nri::Device* nriDevice = nullptr;
    const nri::Result nriResult = nri::nriCreateDeviceFromVKDevice(nriCreation, nriDevice);
    if (nriResult != nri::Result::SUCCESS || !nriDevice) {
        std::cerr << "nri_vk_ser=failed phase=nri_wrap result=" << static_cast<int>(nriResult) << "\n";
        vkDestroyDevice(vkDevice, nullptr);
        vkDestroyInstance(instance, nullptr);
        return 1;
    }
    nri::CoreInterface core{};
    const nri::Result coreResult = nri::nriGetInterface(*nriDevice, "CoreInterface", sizeof(core), &core);
    if (coreResult != nri::Result::SUCCESS) {
        std::cerr << "nri_vk_ser=failed phase=nri_core_interface result=" << static_cast<int>(coreResult) << "\n";
        destroyNri(nriDevice);
        vkDestroyDevice(vkDevice, nullptr);
        vkDestroyInstance(instance, nullptr);
        return 1;
    }
    const nri::DeviceDesc& desc = core.GetDeviceDesc(*nriDevice);
    std::cout << "nri_vk_ser=enabled extension=" << kSerExtension
              << " feature=true api=VK device=\"" << desc.adapterDesc.name
              << "\" nri_version=" << desc.nriVersion
              << " processing=not_dispatched reason=shader_instruction_probe_not_implemented\n";

    destroyNri(nriDevice);
    vkDestroyDevice(vkDevice, nullptr);
    vkDestroyInstance(instance, nullptr);
    return 0;
}
