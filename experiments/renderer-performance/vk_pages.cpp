// Exercise the footprint unit with the 1024x1024 repeat-wrapped layout of
// Junkshop's albedo maps. No texel values are read by a footprint query.
#include "vk_probe.hpp"
#include <array>
#include <bit>
#include <sstream>
#include <string>
constexpr U N = 1024 * 1024, passes = 40;
struct Pages : VulkanProbe {
    int run(const char *path, bool guard) {
        if (auto rc = init())
            return rc;
        const char *extName = VK_NV_SHADER_IMAGE_FOOTPRINT_EXTENSION_NAME;
        if (!has(extName))
            return 77;
        VkPhysicalDeviceShaderImageFootprintFeaturesNV footprint{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_SHADER_IMAGE_FOOTPRINT_FEATURES_NV};
        VkPhysicalDeviceFeatures2 f{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &footprint};
        vkGetPhysicalDeviceFeatures2(gpu, &f);
        if (!footprint.imageFootprint)
            return 77;
        if (auto rc = open(&footprint, &extName, 1, 1))
            return rc;
        if (auto rc = allocate(24 * N))
            return rc;
        std::vector<float> uv(N * 2);
        std::vector<U> ids(N);
        U material = 0, n = 0;
        std::ifstream obj(path);
        std::string line;
        while (n < N && std::getline(obj, line)) {
            if (line.starts_with("usemtl ")) {
                if (!line.starts_with("usemtl mapStudio") ||
                    !(std::istringstream(line.substr(16)) >> material) || material >= 33)
                    return 2;
            } else if (line.starts_with("vt ")) {
                if (!(std::istringstream(line.substr(3)) >> uv[2 * n] >> uv[2 * n + 1]))
                    return 2;
                ids[n++] = material;
            }
        }
        if (n != N)
            return 2;
        std::memcpy(words, uv.data(), N * 8);
        VkImageCreateInfo info{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
        info.imageType = VK_IMAGE_TYPE_2D;
        info.extent = {1024, 1024, 1};
        info.format = VK_FORMAT_R8G8B8A8_UNORM;
        info.mipLevels = info.arrayLayers = 1;
        info.samples = VK_SAMPLE_COUNT_1_BIT;
        info.usage = VK_IMAGE_USAGE_SAMPLED_BIT;
        VkImage image;
        OK(vkCreateImage(d, &info, nullptr, &image));
        VkMemoryRequirements req;
        vkGetImageMemoryRequirements(d, image, &req);
        VkPhysicalDeviceMemoryProperties mem;
        vkGetPhysicalDeviceMemoryProperties(gpu, &mem);
        VkMemoryAllocateInfo alloc{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
        alloc.allocationSize = req.size;
        U &type = alloc.memoryTypeIndex;
        while (type < mem.memoryTypeCount &&
               (!(req.memoryTypeBits & (1u << type)) ||
                !(mem.memoryTypes[type].propertyFlags & VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)))
            ++type;
        if (type == mem.memoryTypeCount)
            return 77;
        VkDeviceMemory tex;
        OK(vkAllocateMemory(d, &alloc, nullptr, &tex));
        OK(vkBindImageMemory(d, image, tex, 0));
        VkImageViewCreateInfo vi{VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
        vi.image = image;
        vi.viewType = VK_IMAGE_VIEW_TYPE_2D;
        vi.format = info.format;
        vi.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkDescriptorImageInfo desc{};
        desc.imageLayout = VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
        OK(vkCreateImageView(d, &vi, nullptr, &desc.imageView));
        VkSamplerCreateInfo si{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        si.minFilter = si.magFilter = VK_FILTER_LINEAR;
        si.addressModeU = si.addressModeV = si.addressModeW = VK_SAMPLER_ADDRESS_MODE_REPEAT;
        OK(vkCreateSampler(d, &si, nullptr, &desc.sampler));
        if (auto rc = makePipelines("p0.spv", guard ? "p2.spv" : "p1.spv", 0, &desc))
            return rc;
        VkQueue q;
        vkGetDeviceQueue(d, family, 0, &q);
        VkQueryPoolCreateInfo qc{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qc.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qc.queryCount = passes * 2;
        VkQueryPool query;
        OK(vkCreateQueryPool(d, &qc, nullptr, &query));
        for (U boundary : {0, 1}) {
            OK(vkResetCommandPool(d, cmdPool, 0));
            auto c = cmd[0];
            VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            OK(vkBeginCommandBuffer(c, &begin));
            if (!boundary) {
                VkImageMemoryBarrier b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
                b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
                b.image = image;
                b.subresourceRange = vi.subresourceRange;
                b.newLayout = desc.imageLayout;
                b.dstAccessMask = VK_ACCESS_SHADER_READ_BIT;
                vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                                     VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 0, nullptr, 0, nullptr, 1, &b);
            }
            vkCmdResetQueryPool(c, query, 0, passes * 2);
            vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 0, nullptr);
            U args[] = {boundary, 0, 0};
            vkCmdPushConstants(c, root, VK_SHADER_STAGE_COMPUTE_BIT, 0, 12, args);
            VkMemoryBarrier b{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            b.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            b.dstAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            for (U i = 0; i < passes + 4; ++i) {
                vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipes[(i + 1) / 2 % 2]);
                if (i >= 4)
                    vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, (i - 4) * 2);
                vkCmdDispatch(c, N / 64, 1, 1);
                vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                     VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &b, 0, nullptr, 0, nullptr);
                if (i >= 4)
                    vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, (i - 4) * 2 + 1);
            }
            b.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1,
                                 &b, 0, nullptr, 0, nullptr);
            OK(vkEndCommandBuffer(c));
            VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            submit.commandBufferCount = 1;
            submit.pCommandBuffers = &c;
            OK(vkQueueSubmit(q, 1, &submit, VK_NULL_HANDLE));
            OK(vkQueueWaitIdle(q));
            std::array<uint64_t, passes * 2> t;
            OK(vkGetQueryPoolResults(d, query, 0, qc.queryCount, sizeof(t), t.data(), 8,
                                     VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
            std::vector<uint64_t> masks(N * 2);
            std::memcpy(masks.data(), words + N * 2, N * 16);
            U manual = 0, hardware = 0, missing = 0, extra = 0, lost = 0, unique = 0;
            std::array<uint64_t, 33> expected{}, actual{};
            for (U i = 0; i < N; ++i) {
                auto a = masks[i], b = masks[i + N];
                if (!a || !b)
                    return 3;
                manual += std::popcount(a);
                hardware += std::popcount(b);
                missing += std::popcount(a & ~b);
                extra += std::popcount(b & ~a);
                U pageSet = boundary ? 0 : ids[i];
                expected[pageSet] |= a;
                actual[pageSet] |= b;
            }
            for (U i = 0; i < 33; ++i) {
                unique += std::popcount(expected[i]);
                lost += std::popcount(expected[i] & ~actual[i]);
            }
            std::cout << "{\"boundary\":" << boundary << ",\"guard\":" << guard << ",\"queries\":" << N
                      << ",\"manual\":" << manual << ",\"hardware\":" << hardware
                      << ",\"missing\":" << missing << ",\"extra\":" << extra << ",\"unique\":" << unique
                      << ",\"lost\":" << lost << ",\"abba_us\":[";
            for (U i = 0; i < passes; ++i)
                std::cout << (i ? "," : "")
                          << (t[2 * i + 1] - t[2 * i]) * props.properties.limits.timestampPeriod / 1000.;
            std::cout << "]}\n";
        }
        vkDestroyQueryPool(d, query, nullptr);
        vkDestroySampler(d, desc.sampler, nullptr);
        vkDestroyImageView(d, desc.imageView, nullptr);
        vkDestroyImage(d, image, nullptr);
        vkFreeMemory(d, tex, nullptr);
        destroy();
        vkDestroyInstance(instance, nullptr);
        return 0;
    }
};
int main(int argc, char **argv) {
    return argc >= 2 ? Pages{}.run(argv[1], argc == 3 && std::string(argv[2]) == "guard") : 2;
}
