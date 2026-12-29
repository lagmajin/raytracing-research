#pragma once
#include <vulkan/vulkan.h>
#include <algorithm>
#include <chrono>
#include <cstring>
#include <fstream>
#include <iostream>
#include <vector>
#define OK(x)                                                                                                \
    do {                                                                                                     \
        auto r_ = (x);                                                                                       \
        if (r_ != VK_SUCCESS) {                                                                              \
            std::cerr << #x << " " << r_ << "\n";                                                            \
            return 1;                                                                                        \
        }                                                                                                    \
    } while (0)
using U = uint32_t;

// Common setup for the standalone compute probes. A single storage buffer
// holds read-only inputs followed by disjoint output spans.
struct VulkanProbe {
    VkInstance instance{};
    VkPhysicalDevice gpu{};
    VkPhysicalDeviceSubgroupProperties sg{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SUBGROUP_PROPERTIES};
    VkPhysicalDeviceProperties2 props{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &sg};
    std::vector<VkExtensionProperties> ext;
    VkDevice d{};
    U family = 0;
    VkBuffer buf{};
    VkDeviceSize bytes = 0;
    VkDeviceMemory memory{};
    U *words = nullptr;
    VkDescriptorSetLayout layout{};
    VkDescriptorPool pool{};
    VkDescriptorSet set{};
    VkPipelineLayout root{};
    VkPipeline pipes[2]{};
    VkCommandPool cmdPool{};
    VkCommandBuffer cmd[2]{};
    bool has(const char *name) const {
        return std::any_of(ext.begin(), ext.end(),
                           [&](auto &e) { return !std::strcmp(e.extensionName, name); });
    }
    int init() {
        VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
        app.apiVersion = VK_API_VERSION_1_3;
        VkInstanceCreateInfo create{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
        create.pApplicationInfo = &app;
        OK(vkCreateInstance(&create, nullptr, &instance));
        U n = 0;
        OK(vkEnumeratePhysicalDevices(instance, &n, nullptr));
        std::vector<VkPhysicalDevice> devices(n);
        OK(vkEnumeratePhysicalDevices(instance, &n, devices.data()));
        for (auto d : devices) {
            VkPhysicalDeviceProperties p;
            vkGetPhysicalDeviceProperties(d, &p);
            if (p.vendorID == 0x10de && p.apiVersion >= VK_API_VERSION_1_3) {
                gpu = d;
                break;
            }
        }
        if (!gpu)
            return 77;
        vkGetPhysicalDeviceProperties2(gpu, &props);
        std::cerr << props.properties.deviceName << " subgroup " << sg.subgroupSize << "\n";
        OK(vkEnumerateDeviceExtensionProperties(gpu, nullptr, &n, nullptr));
        ext.resize(n);
        OK(vkEnumerateDeviceExtensionProperties(gpu, nullptr, &n, ext.data()));
        return 0;
    }
    int open(void *chain, const char **names, U count, U queues) {
        U n = 0;
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, nullptr);
        std::vector<VkQueueFamilyProperties> families(n);
        vkGetPhysicalDeviceQueueFamilyProperties(gpu, &n, families.data());
        while (family < n &&
               (!(families[family].queueFlags & VK_QUEUE_COMPUTE_BIT) ||
                families[family].queueCount < queues || families[family].timestampValidBits != 64))
            ++family;
        if (family == n)
            return 77;
        float weights[] = {.5f, .5f};
        VkDeviceQueueCreateInfo qci{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
        qci.queueFamilyIndex = family;
        qci.queueCount = queues;
        qci.pQueuePriorities = weights;
        VkDeviceCreateInfo dc{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, chain};
        dc.pQueueCreateInfos = &qci;
        dc.queueCreateInfoCount = 1;
        dc.enabledExtensionCount = count;
        dc.ppEnabledExtensionNames = names;
        OK(vkCreateDevice(gpu, &dc, nullptr, &d));
        return 0;
    }
    int allocate(VkDeviceSize requested, VkBufferUsageFlags usage = 0) {
        if (requested > props.properties.limits.maxStorageBufferRange)
            return 77;
        bytes = requested;
        VkBufferCreateInfo bc{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
        bc.size = requested;
        bc.usage = VK_BUFFER_USAGE_STORAGE_BUFFER_BIT | usage;
        OK(vkCreateBuffer(d, &bc, nullptr, &buf));
        VkMemoryRequirements req;
        vkGetBufferMemoryRequirements(d, buf, &req);
        VkPhysicalDeviceMemoryProperties mem;
        vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
        VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        VkMemoryAllocateFlagsInfo flagsInfo{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_FLAGS_INFO};
        if (usage & VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT) {
            flagsInfo.flags = VK_MEMORY_ALLOCATE_DEVICE_ADDRESS_BIT;
            alloc.pNext = &flagsInfo;
        }
        alloc.allocationSize = req.size;
        U flags = VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT | VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                  VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        U &type = alloc.memoryTypeIndex;
        while (type < mem.memoryTypeCount && (!(req.memoryTypeBits & (1u << type)) ||
                                              (mem.memoryTypes[type].propertyFlags & flags) != flags))
            ++type;
        if (type == mem.memoryTypeCount)
            return 77;
        OK(vkAllocateMemory(d, &alloc, nullptr, &memory));
        OK(vkBindBufferMemory(d, buf, memory, 0));
        void *ptr;
        OK(vkMapMemory(d, memory, 0, req.size, 0, &ptr));
        words = static_cast<U *>(ptr);
        return 0;
    }
    int makePipelines(const char *first, const char *second, VkDeviceSize outputBytes = 0,
                      const VkDescriptorImageInfo *sampler = nullptr) {
        const VkShaderStageFlags stage = first ? VK_SHADER_STAGE_COMPUTE_BIT : VK_SHADER_STAGE_RAYGEN_BIT_KHR;
        VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 1, stage};
        VkDescriptorSetLayoutCreateInfo lc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        VkDescriptorSetLayoutBinding bindings[] = {
            binding, {1, VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, 1, VK_SHADER_STAGE_COMPUTE_BIT}};
        lc.bindingCount = sampler ? 2 : 1;
        lc.pBindings = bindings;
        OK(vkCreateDescriptorSetLayout(d, &lc, nullptr, &layout));
        VkDescriptorPoolSize sizes[] = {{binding.descriptorType, 1}, {bindings[1].descriptorType, 1}};
        VkDescriptorPoolCreateInfo pc{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        pc.maxSets = 1;
        pc.poolSizeCount = lc.bindingCount;
        pc.pPoolSizes = sizes;
        OK(vkCreateDescriptorPool(d, &pc, nullptr, &pool));
        VkDescriptorSetAllocateInfo sa{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        sa.descriptorPool = pool;
        sa.descriptorSetCount = 1;
        sa.pSetLayouts = &layout;
        OK(vkAllocateDescriptorSets(d, &sa, &set));
        VkDescriptorBufferInfo bi{buf, 0, outputBytes ? outputBytes : bytes};
        VkWriteDescriptorSet write{VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET};
        write.dstSet = set;
        write.descriptorType = binding.descriptorType;
        write.descriptorCount = 1;
        write.pBufferInfo = &bi;
        vkUpdateDescriptorSets(d, 1, &write, 0, nullptr);
        if (sampler) {
            write.dstBinding = 1;
            write.pBufferInfo = nullptr;
            write.descriptorType = bindings[1].descriptorType;
            write.pImageInfo = sampler;
            vkUpdateDescriptorSets(d, 1, &write, 0, nullptr);
        }
        VkPushConstantRange push{stage, 0, 12};
        VkPipelineLayoutCreateInfo pl{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        pl.setLayoutCount = pl.pushConstantRangeCount = 1;
        pl.pSetLayouts = &layout;
        pl.pPushConstantRanges = &push;
        OK(vkCreatePipelineLayout(d, &pl, nullptr, &root));
        for (U i = 0; first && i < 2; ++i) {
            std::ifstream f(i ? second : first, std::ios::binary | std::ios::ate);
            if (!f || f.tellg() <= 0 || size_t(f.tellg()) % 4)
                return 2;
            std::vector<U> code(size_t(f.tellg()) / 4);
            f.seekg(0);
            if (!f.read((char *)code.data(), code.size() * 4))
                return 2;
            VkShaderModuleCreateInfo mc{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
            mc.codeSize = code.size() * 4;
            mc.pCode = code.data();
            VkComputePipelineCreateInfo cp{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
            cp.layout = root;
            cp.stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
            cp.stage.stage = VK_SHADER_STAGE_COMPUTE_BIT;
            cp.stage.pName = "main";
            OK(vkCreateShaderModule(d, &mc, nullptr, &cp.stage.module));
            OK(vkCreateComputePipelines(d, VK_NULL_HANDLE, 1, &cp, nullptr, &pipes[i]));
            vkDestroyShaderModule(d, cp.stage.module, nullptr);
        }
        VkCommandPoolCreateInfo ci{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
        ci.queueFamilyIndex = family;
        OK(vkCreateCommandPool(d, &ci, nullptr, &cmdPool));
        VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
        ca.commandPool = cmdPool;
        ca.commandBufferCount = 2;
        OK(vkAllocateCommandBuffers(d, &ca, cmd));
        return 0;
    }
    void destroy() {
        vkDestroyCommandPool(d, cmdPool, nullptr);
        for (auto p : pipes)
            vkDestroyPipeline(d, p, nullptr);
        vkDestroyPipelineLayout(d, root, nullptr);
        vkDestroyDescriptorPool(d, pool, nullptr);
        vkDestroyDescriptorSetLayout(d, layout, nullptr);
        vkUnmapMemory(d, memory);
        vkDestroyBuffer(d, buf, nullptr);
        vkFreeMemory(d, memory, nullptr);
        vkDestroyDevice(d, nullptr);
    }
};
