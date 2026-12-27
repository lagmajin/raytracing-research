#include <NRI.h>
#include <Extensions/NRIDeviceCreation.h>
#include <Extensions/NRIWrapperVK.h>

#include <vulkan/vulkan.h>

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

constexpr const char* kSerExtension = VK_NV_RAY_TRACING_INVOCATION_REORDER_EXTENSION_NAME;
constexpr uint32_t kDispatchWidth = 64;

struct Candidate {
    VkPhysicalDevice physical = VK_NULL_HANDLE;
    VkPhysicalDeviceProperties properties{};
    uint32_t queueFamily = UINT32_MAX;
    bool extension = false;
    bool feature = false;
    bool rayPipeline = false;
    bool accelerationStructure = false;
    bool bufferDeviceAddress = false;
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
        VkPhysicalDeviceRayTracingPipelineFeaturesKHR rayPipeline{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR accelerationStructure{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
        VkPhysicalDeviceVulkan12Features vulkan12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2};
        features.pNext = &vulkan12;
        vulkan12.pNext = &accelerationStructure;
        accelerationStructure.pNext = &rayPipeline;
        rayPipeline.pNext = &reorder;
        vkGetPhysicalDeviceFeatures2(physical, &features);
        candidate.feature = reorder.rayTracingInvocationReorder == VK_TRUE;
        candidate.rayPipeline = rayPipeline.rayTracingPipeline == VK_TRUE;
        candidate.accelerationStructure = accelerationStructure.accelerationStructure == VK_TRUE;
        candidate.bufferDeviceAddress = vulkan12.bufferDeviceAddress == VK_TRUE;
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

struct DispatchObjects {
    VkDevice device = VK_NULL_HANDLE;
    VkBuffer outputBuffer = VK_NULL_HANDLE;
    VkDeviceMemory outputMemory = VK_NULL_HANDLE;
    void* outputMapped = nullptr;
    VkBuffer sbtBuffer = VK_NULL_HANDLE;
    VkDeviceMemory sbtMemory = VK_NULL_HANDLE;
    void* sbtMapped = nullptr;
    VkDescriptorSetLayout descriptorLayout = VK_NULL_HANDLE;
    VkDescriptorPool descriptorPool = VK_NULL_HANDLE;
    VkPipelineLayout pipelineLayout = VK_NULL_HANDLE;
    VkShaderModule shader = VK_NULL_HANDLE;
    VkPipeline pipeline = VK_NULL_HANDLE;
    VkCommandPool commandPool = VK_NULL_HANDLE;
    VkFence fence = VK_NULL_HANDLE;

    ~DispatchObjects() {
        if (outputMapped) vkUnmapMemory(device, outputMemory);
        if (sbtMapped) vkUnmapMemory(device, sbtMemory);
        if (fence) vkDestroyFence(device, fence, nullptr);
        if (commandPool) vkDestroyCommandPool(device, commandPool, nullptr);
        if (pipeline) vkDestroyPipeline(device, pipeline, nullptr);
        if (shader) vkDestroyShaderModule(device, shader, nullptr);
        if (pipelineLayout) vkDestroyPipelineLayout(device, pipelineLayout, nullptr);
        if (descriptorPool) vkDestroyDescriptorPool(device, descriptorPool, nullptr);
        if (descriptorLayout) vkDestroyDescriptorSetLayout(device, descriptorLayout, nullptr);
        if (sbtBuffer) vkDestroyBuffer(device, sbtBuffer, nullptr);
        if (sbtMemory) vkFreeMemory(device, sbtMemory, nullptr);
        if (outputBuffer) vkDestroyBuffer(device, outputBuffer, nullptr);
        if (outputMemory) vkFreeMemory(device, outputMemory, nullptr);
    }
};

void requireVk(VkResult result, const char* phase) {
    if (result != VK_SUCCESS)
        throw std::runtime_error(std::string(phase) + " failed with VkResult=" + std::to_string(result));
}

std::vector<uint32_t> loadSpirv(const char* path) {
    std::ifstream stream(path, std::ios::binary | std::ios::ate);
    if (!stream)
        throw std::runtime_error(std::string("cannot open SPIR-V: ") + path);
    const std::streamsize bytes = stream.tellg();
    if (bytes <= 0 || bytes % sizeof(uint32_t) != 0)
        throw std::runtime_error(std::string("invalid SPIR-V byte length: ") + path);
    std::vector<uint32_t> code(static_cast<size_t>(bytes) / sizeof(uint32_t));
    stream.seekg(0);
    if (!stream.read(reinterpret_cast<char*>(code.data()), bytes))
        throw std::runtime_error(std::string("cannot read SPIR-V: ") + path);
    return code;
}

uint32_t hostCoherentMemoryType(VkPhysicalDevice physical, uint32_t typeBits) {
    VkPhysicalDeviceMemoryProperties properties{};
    vkGetPhysicalDeviceMemoryProperties(physical, &properties);
    const VkMemoryPropertyFlags required = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
    for (uint32_t i = 0; i < properties.memoryTypeCount; ++i) {
        if ((typeBits & (1u << i)) &&
            (properties.memoryTypes[i].propertyFlags & required) == required)
            return i;
    }
    throw std::runtime_error("no HOST_VISIBLE|HOST_COHERENT memory type for deterministic readback");
}

void createHostBuffer(DispatchObjects& objects, VkPhysicalDevice physical, VkDeviceSize size,
                      VkBufferUsageFlags usage, bool deviceAddress, VkBuffer& buffer,
                      VkDeviceMemory& memory, void*& mapped) {
    VkBufferCreateInfo bufferInfo{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    bufferInfo.size = size;
    bufferInfo.usage = usage;
    bufferInfo.sharingMode = VK_SHARING_MODE_EXCLUSIVE;
    requireVk(vkCreateBuffer(objects.device, &bufferInfo, nullptr, &buffer), "vkCreateBuffer");
    VkMemoryRequirements requirements{};
    vkGetBufferMemoryRequirements(objects.device, buffer, &requirements);
    VkMemoryAllocateFlagsInfo flags{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};
    if (deviceAddress)
        flags.flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
    VkMemoryAllocateInfo allocation{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    allocation.pNext = deviceAddress ? &flags : nullptr;
    allocation.allocationSize = requirements.size;
    allocation.memoryTypeIndex = hostCoherentMemoryType(physical, requirements.memoryTypeBits);
    requireVk(vkAllocateMemory(objects.device, &allocation, nullptr, &memory), "vkAllocateMemory");
    requireVk(vkBindBufferMemory(objects.device, buffer, memory, 0), "vkBindBufferMemory");
    requireVk(vkMapMemory(objects.device, memory, 0, requirements.size, 0, &mapped), "vkMapMemory");
}

VkDeviceAddress alignAddress(VkDeviceAddress value, VkDeviceSize alignment) {
    return (value + alignment - 1) & ~(alignment - 1);
}

std::vector<uint32_t> dispatchRaygen(VkPhysicalDevice physical, VkDevice device, uint32_t queueFamily,
                                     const char* spirvPath) {
    DispatchObjects objects{};
    objects.device = device;
    const std::vector<uint32_t> code = loadSpirv(spirvPath);
    VkShaderModuleCreateInfo shaderInfo{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
    shaderInfo.codeSize = code.size() * sizeof(uint32_t);
    shaderInfo.pCode = code.data();
    requireVk(vkCreateShaderModule(device, &shaderInfo, nullptr, &objects.shader), "vkCreateShaderModule");

    VkDescriptorSetLayoutBinding binding{};
    binding.binding = 0;
    binding.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    binding.descriptorCount = 1;
    binding.stageFlags = VK_SHADER_STAGE_RAYGEN_BIT_KHR;
    VkDescriptorSetLayoutCreateInfo descriptorLayoutInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
    descriptorLayoutInfo.bindingCount = 1;
    descriptorLayoutInfo.pBindings = &binding;
    requireVk(vkCreateDescriptorSetLayout(device, &descriptorLayoutInfo, nullptr, &objects.descriptorLayout),
              "vkCreateDescriptorSetLayout");
    VkPipelineLayoutCreateInfo layoutInfo{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
    layoutInfo.setLayoutCount = 1;
    layoutInfo.pSetLayouts = &objects.descriptorLayout;
    requireVk(vkCreatePipelineLayout(device, &layoutInfo, nullptr, &objects.pipelineLayout), "vkCreatePipelineLayout");

    VkDescriptorPoolSize poolSize{VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1};
    VkDescriptorPoolCreateInfo poolInfo{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
    poolInfo.maxSets = 1;
    poolInfo.poolSizeCount = 1;
    poolInfo.pPoolSizes = &poolSize;
    requireVk(vkCreateDescriptorPool(device, &poolInfo, nullptr, &objects.descriptorPool), "vkCreateDescriptorPool");
    VkDescriptorSetAllocateInfo setAllocation{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
    setAllocation.descriptorPool = objects.descriptorPool;
    setAllocation.descriptorSetCount = 1;
    setAllocation.pSetLayouts = &objects.descriptorLayout;
    VkDescriptorSet descriptorSet = VK_NULL_HANDLE;
    requireVk(vkAllocateDescriptorSets(device, &setAllocation, &descriptorSet), "vkAllocateDescriptorSets");
    createHostBuffer(objects, physical, sizeof(uint32_t) * kDispatchWidth,
                     VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, false,
                     objects.outputBuffer, objects.outputMemory, objects.outputMapped);
    VkDescriptorBufferInfo bufferInfo{objects.outputBuffer, 0, sizeof(uint32_t) * kDispatchWidth};
    VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
    write.dstSet = descriptorSet;
    write.dstBinding = 0;
    write.descriptorCount = 1;
    write.descriptorType = VK_DESCRIPTOR_TYPE_STORAGE_BUFFER;
    write.pBufferInfo = &bufferInfo;
    vkUpdateDescriptorSets(device, 1, &write, 0, nullptr);

    VkPipelineShaderStageCreateInfo stage{VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO};
    stage.stage = VK_SHADER_STAGE_RAYGEN_BIT_KHR;
    stage.module = objects.shader;
    stage.pName = "main";
    VkRayTracingShaderGroupCreateInfoKHR group{VK_STRUCTURE_TYPE_RAY_TRACING_SHADER_GROUP_CREATE_INFO_KHR};
    group.type = VK_RAY_TRACING_SHADER_GROUP_TYPE_GENERAL_KHR;
    group.generalShader = 0;
    group.closestHitShader = VK_SHADER_UNUSED_KHR;
    group.anyHitShader = VK_SHADER_UNUSED_KHR;
    group.intersectionShader = VK_SHADER_UNUSED_KHR;
    VkRayTracingPipelineCreateInfoKHR pipelineInfo{VK_STRUCTURE_TYPE_RAY_TRACING_PIPELINE_CREATE_INFO_KHR};
    pipelineInfo.stageCount = 1;
    pipelineInfo.pStages = &stage;
    pipelineInfo.groupCount = 1;
    pipelineInfo.pGroups = &group;
    pipelineInfo.maxPipelineRayRecursionDepth = 1;
    pipelineInfo.layout = objects.pipelineLayout;
    auto createPipelines = reinterpret_cast<PFN_vkCreateRayTracingPipelinesKHR>(
        vkGetDeviceProcAddr(device, "vkCreateRayTracingPipelinesKHR"));
    auto getGroupHandles = reinterpret_cast<PFN_vkGetRayTracingShaderGroupHandlesKHR>(
        vkGetDeviceProcAddr(device, "vkGetRayTracingShaderGroupHandlesKHR"));
    auto cmdTraceRays = reinterpret_cast<PFN_vkCmdTraceRaysKHR>(
        vkGetDeviceProcAddr(device, "vkCmdTraceRaysKHR"));
    if (!createPipelines || !getGroupHandles || !cmdTraceRays)
        throw std::runtime_error("required VK_KHR_ray_tracing_pipeline command is unavailable");
    requireVk(createPipelines(device, VK_NULL_HANDLE, VK_NULL_HANDLE, 1, &pipelineInfo, nullptr, &objects.pipeline),
              "vkCreateRayTracingPipelinesKHR");

    VkPhysicalDeviceRayTracingPipelinePropertiesKHR rayProperties{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_PROPERTIES_KHR};
    VkPhysicalDeviceProperties2 properties{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2};
    properties.pNext = &rayProperties;
    vkGetPhysicalDeviceProperties2(physical, &properties);
    const VkDeviceSize stride = (rayProperties.shaderGroupHandleSize + rayProperties.shaderGroupHandleAlignment - 1) /
                                rayProperties.shaderGroupHandleAlignment * rayProperties.shaderGroupHandleAlignment;
    const VkDeviceSize sbtSize = stride + rayProperties.shaderGroupBaseAlignment;
    createHostBuffer(objects, physical, sbtSize,
                     VK_BUFFER_USAGE_SHADER_BINDING_TABLE_BIT_KHR | VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT,
                     true, objects.sbtBuffer, objects.sbtMemory, objects.sbtMapped);
    std::vector<uint8_t> handle(rayProperties.shaderGroupHandleSize);
    requireVk(getGroupHandles(device, objects.pipeline, 0, 1, handle.size(), handle.data()),
              "vkGetRayTracingShaderGroupHandlesKHR");
    VkBufferDeviceAddressInfo addressInfo{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO};
    addressInfo.buffer = objects.sbtBuffer;
    const VkDeviceAddress rawAddress = vkGetBufferDeviceAddress(device, &addressInfo);
    const VkDeviceAddress sbtAddress = alignAddress(rawAddress, rayProperties.shaderGroupBaseAlignment);
    const VkDeviceSize sbtOffset = sbtAddress - rawAddress;
    std::memcpy(static_cast<uint8_t*>(objects.sbtMapped) + sbtOffset, handle.data(), handle.size());
    VkStridedDeviceAddressRegionKHR raygenRegion{sbtAddress, stride, stride};
    VkStridedDeviceAddressRegionKHR emptyRegion{};

    VkCommandPoolCreateInfo commandPoolInfo{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    commandPoolInfo.queueFamilyIndex = queueFamily;
    commandPoolInfo.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    requireVk(vkCreateCommandPool(device, &commandPoolInfo, nullptr, &objects.commandPool), "vkCreateCommandPool");
    VkCommandBufferAllocateInfo commandAllocation{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
    commandAllocation.commandPool = objects.commandPool;
    commandAllocation.level = VK_COMMAND_BUFFER_LEVEL_PRIMARY;
    commandAllocation.commandBufferCount = 1;
    VkCommandBuffer commandBuffer = VK_NULL_HANDLE;
    requireVk(vkAllocateCommandBuffers(device, &commandAllocation, &commandBuffer), "vkAllocateCommandBuffers");
    VkFenceCreateInfo fenceInfo{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
    requireVk(vkCreateFence(device, &fenceInfo, nullptr, &objects.fence), "vkCreateFence");
    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    requireVk(vkBeginCommandBuffer(commandBuffer, &begin), "vkBeginCommandBuffer");
    vkCmdBindPipeline(commandBuffer, VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR, objects.pipeline);
    vkCmdBindDescriptorSets(commandBuffer, VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR, objects.pipelineLayout,
                            0, 1, &descriptorSet, 0, nullptr);
    cmdTraceRays(commandBuffer, &raygenRegion, &emptyRegion, &emptyRegion, &emptyRegion,
                 kDispatchWidth, 1, 1);
    requireVk(vkEndCommandBuffer(commandBuffer), "vkEndCommandBuffer");
    VkQueue queue = VK_NULL_HANDLE;
    vkGetDeviceQueue(device, queueFamily, 0, &queue);
    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    submit.commandBufferCount = 1;
    submit.pCommandBuffers = &commandBuffer;
    requireVk(vkQueueSubmit(queue, 1, &submit, objects.fence), "vkQueueSubmit");
    requireVk(vkWaitForFences(device, 1, &objects.fence, VK_TRUE, 30'000'000'000ull), "vkWaitForFences");
    const auto* values = static_cast<const uint32_t*>(objects.outputMapped);
    return std::vector<uint32_t>(values, values + kDispatchWidth);
}

void destroyNri(nri::Device*& device) {
    if (device) {
        nri::nriDestroyDevice(device);
        device = nullptr;
    }
}

} // namespace

int main(int argc, char** argv) {
    const bool enableOnly = argc == 2 && std::strcmp(argv[1], "--enable-ser") == 0;
    const bool dispatch = argc == 4 && std::strcmp(argv[1], "--dispatch") == 0;
    const bool enable = enableOnly || dispatch;
    if (argc > 4 || (argc == 2 && !enableOnly) || (argc == 4 && !dispatch) || argc == 3) {
        std::cerr << "usage: rt_nri_vk_ser_probe [--enable-ser | --dispatch baseline.spv ser.spv]\n";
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
    if (dispatch && (!candidate.rayPipeline || !candidate.accelerationStructure || !candidate.bufferDeviceAddress)) {
        std::cout << "nri_vk_ser=unsupported reason=ray_pipeline_or_acceleration_structure_feature_missing"
                  << " ray_pipeline=" << candidate.rayPipeline
                  << " acceleration_structure=" << candidate.accelerationStructure
                  << " buffer_device_address=" << candidate.bufferDeviceAddress << "\n";
        vkDestroyInstance(instance, nullptr);
        return 3;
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
    VkPhysicalDeviceRayTracingPipelineFeaturesKHR rayPipeline{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR};
    rayPipeline.rayTracingPipeline = dispatch ? VK_TRUE : VK_FALSE;
    VkPhysicalDeviceAccelerationStructureFeaturesKHR accelerationStructure{
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR};
    accelerationStructure.accelerationStructure = dispatch ? VK_TRUE : VK_FALSE;
    VkPhysicalDeviceVulkan12Features vulkan12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES};
    vulkan12.bufferDeviceAddress = dispatch ? VK_TRUE : VK_FALSE;
    vulkan12.pNext = &accelerationStructure;
    accelerationStructure.pNext = &rayPipeline;
    rayPipeline.pNext = &reorder;
    VkDeviceCreateInfo deviceInfo{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    deviceInfo.pNext = &vulkan12;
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
    if (dispatch) {
        try {
            const std::vector<uint32_t> baseline = dispatchRaygen(candidate.physical, vkDevice,
                                                                  candidate.queueFamily, argv[2]);
            const std::vector<uint32_t> reordered = dispatchRaygen(candidate.physical, vkDevice,
                                                                   candidate.queueFamily, argv[3]);
            uint32_t exactMatches = 0;
            uint64_t checksum = 0;
            for (uint32_t i = 0; i < kDispatchWidth; ++i) {
                exactMatches += baseline[i] == reordered[i];
                checksum += reordered[i];
            }
            std::cout << "nri_vk_ser=dispatch extension=" << kSerExtension
                      << " api=VK device=\"" << desc.adapterDesc.name << "\""
                      << " width=" << kDispatchWidth << " baseline=complete ser=complete"
                      << " exact_matches=" << exactMatches << " checksum=" << checksum
                      << " result=" << (exactMatches == kDispatchWidth ? "pass" : "fail") << "\n";
        } catch (const std::exception& exception) {
            std::cerr << "nri_vk_ser=failed phase=dispatch reason=\"" << exception.what() << "\"\n";
            destroyNri(nriDevice);
            vkDestroyDevice(vkDevice, nullptr);
            vkDestroyInstance(instance, nullptr);
            return 1;
        }
    } else {
        std::cout << "nri_vk_ser=enabled extension=" << kSerExtension
                  << " feature=true api=VK device=\"" << desc.adapterDesc.name
                  << "\" nri_version=" << desc.nriVersion
                  << " processing=not_requested\n";
    }

    destroyNri(nriDevice);
    vkDestroyDevice(vkDevice, nullptr);
    vkDestroyInstance(instance, nullptr);
    return 0;
}
