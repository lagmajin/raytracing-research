// Run from the directory containing the two exports from linear_model.py.
#include "vk_probe.hpp"
#include <cmath>
constexpr U pixels = 1920 * 1080, params = 112, passes = 32;
struct Linear : VulkanProbe {
    int run(bool matrix, U count) {
        if (auto rc = init())
            return rc;
        const char *names[] = {VK_NV_COOPERATIVE_VECTOR_EXTENSION_NAME,
                               VK_KHR_COOPERATIVE_MATRIX_EXTENSION_NAME,
                               VK_NV_COOPERATIVE_MATRIX_2_EXTENSION_NAME};
        if (!has(names[matrix]) || (matrix && !has(names[2])))
            return 77;
        VkPhysicalDeviceCooperativeVectorFeaturesNV vf{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_VECTOR_FEATURES_NV};
        VkPhysicalDeviceCooperativeMatrix2FeaturesNV m2{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_MATRIX_2_FEATURES_NV};
        VkPhysicalDeviceCooperativeMatrixFeaturesKHR mf{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_MATRIX_FEATURES_KHR, &m2};
        VkPhysicalDeviceVulkan13Features f13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
        f13.pNext = matrix ? (void *)&mf : (void *)&vf;
        VkPhysicalDeviceVulkan12Features f12{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES, &f13};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &f12};
        vkGetPhysicalDeviceFeatures2(gpu, &features);
        if (!f12.vulkanMemoryModel || !f12.shaderFloat16 || !f13.maintenance4)
            return 77;
        U n = 0;
        bool supported = false;
        constexpr auto half = VK_COMPONENT_TYPE_FLOAT16_KHR;
        if (matrix) {
            auto query =
                (PFN_vkGetPhysicalDeviceCooperativeMatrixFlexibleDimensionsPropertiesNV)vkGetInstanceProcAddr(
                    instance, "vkGetPhysicalDeviceCooperativeMatrixFlexibleDimensionsPropertiesNV");
            if (!query || !mf.cooperativeMatrix || !m2.cooperativeMatrixFlexibleDimensions ||
                !f12.vulkanMemoryModel)
                return 77;
            OK(query(gpu, &n, nullptr));
            std::vector<VkCooperativeMatrixFlexibleDimensionsPropertiesNV> types(
                n, {VK_STRUCTURE_TYPE_COOPERATIVE_MATRIX_FLEXIBLE_DIMENSIONS_PROPERTIES_NV});
            OK(query(gpu, &n, types.data()));
            for (auto &t : types)
                if (t.AType == half && t.BType == half && t.CType == half && t.ResultType == half &&
                    !t.saturatingAccumulation) {
                    std::cerr << "granularity " << t.MGranularity << " " << t.NGranularity << " "
                              << t.KGranularity << " scope " << t.scope << " size " << t.workgroupInvocations
                              << "\n";
                    supported |= t.scope == VK_SCOPE_SUBGROUP_KHR && 32 % t.MGranularity == 0 &&
                                 16 % t.NGranularity == 0 && 16 % t.KGranularity == 0;
                }
            if (sg.subgroupSize != 32)
                return 77;
        } else {
            VkPhysicalDeviceCooperativeVectorPropertiesNV vp{
                VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COOPERATIVE_VECTOR_PROPERTIES_NV};
            VkPhysicalDeviceProperties2 p{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &vp};
            vkGetPhysicalDeviceProperties2(gpu, &p);
            auto query = (PFN_vkGetPhysicalDeviceCooperativeVectorPropertiesNV)vkGetInstanceProcAddr(
                instance, "vkGetPhysicalDeviceCooperativeVectorPropertiesNV");
            if (!query || !vf.cooperativeVector || vp.maxCooperativeVectorComponents < 16 ||
                !(vp.cooperativeVectorSupportedStages & VK_SHADER_STAGE_COMPUTE_BIT))
                return 77;
            OK(query(gpu, &n, nullptr));
            std::vector<VkCooperativeVectorPropertiesNV> types(
                n, {VK_STRUCTURE_TYPE_COOPERATIVE_VECTOR_PROPERTIES_NV});
            OK(query(gpu, &n, types.data()));
            for (auto &t : types)
                supported |= t.inputType == half && t.inputInterpretation == half &&
                             t.matrixInterpretation == half && t.biasInterpretation == half &&
                             t.resultType == half;
            vf.cooperativeVectorTraining = false;
        }
        if (!supported)
            return 77;
        f12 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_2_FEATURES, &f13};
        f12.shaderFloat16 = true;
        f12.vulkanMemoryModel = true;
        f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES, f13.pNext};
        f13.maintenance4 = true;
        if (auto rc = open(&f12, names + matrix, matrix ? 2 : 1, 1))
            return rc;
        if (auto rc = allocate(4 * (params + 16 * pixels)))
            return rc;
        auto read = [](const char *path, U *base, size_t bytes) {
            std::ifstream f(path, std::ios::binary);
            return f.read((char *)base, bytes) && f.peek() == EOF;
        };
        if (!read("network.bin", words, 424) || !read("features.bin", words + params, 32 * pixels))
            return 2;
        for (U k = 0; k < 2; ++k)
            for (U i = count; i < pixels; ++i)
                std::fill_n(words + params + 8 * pixels + 4 * (k * pixels + i), 4, 0u);
        if (auto rc = makePipelines("net0.spv", matrix ? "net2.spv" : "net1.spv"))
            return rc;
        VkQueryPoolCreateInfo qc{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qc.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qc.queryCount = 2 * passes;
        VkQueryPool query;
        OK(vkCreateQueryPool(d, &qc, nullptr, &query));
        VkCommandBuffer c = cmd[0];
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        OK(vkBeginCommandBuffer(c, &begin));
        vkCmdResetQueryPool(c, query, 0, 2 * passes);
        vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 0, nullptr);
        VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        mb.dstAccessMask = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT;
        for (U i = 0; i < passes + 4; ++i) {
            U mode = ((i + 1) / 2) % 2;
            U args[] = {mode * pixels, count, 0};
            vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipes[mode]);
            vkCmdPushConstants(c, root, VK_SHADER_STAGE_COMPUTE_BIT, 0, 12, args);
            if (i >= 4)
                vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, 2 * (i - 4));
            vkCmdDispatch(c, (count + 31) / 32, 1, 1);
            vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT,
                                 VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, 0, 1, &mb, 0, nullptr, 0, nullptr);
            if (i >= 4)
                vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, 2 * (i - 4) + 1);
        }
        mb.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &mb,
                             0, nullptr, 0, nullptr);
        OK(vkEndCommandBuffer(c));
        VkQueue q;
        vkGetDeviceQueue(d, family, 0, &q);
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &c;
        OK(vkQueueSubmit(q, 1, &submit, VK_NULL_HANDLE));
        OK(vkQueueWaitIdle(q));
        uint64_t ticks[passes * 2];
        OK(vkGetQueryPoolResults(d, query, 0, passes * 2, sizeof(ticks), ticks, 8,
                                 VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
        std::vector<float> result(8 * pixels);
        std::memcpy(result.data(), words + params + 8 * pixels, 32 * pixels);
        for (U k = 0; k < 2; ++k)
            for (U i = count; i < pixels; ++i)
                for (U j = 0; j < 4; ++j)
                    if (result[(k * pixels + i) * 4 + j] != 0)
                        return 4;
        double err = 0, peak = 0;
        for (U i = 0; i < count; ++i) {
            auto a = result.data() + 4 * i, b = a + 4 * pixels;
            for (auto x : {a, b})
                if (!(std::abs(x[0] + x[1] + x[2] - 1) < 1e-5))
                    return 3;
            for (U j = 0; j < 3; ++j) {
                double delta = double(a[j]) - b[j];
                err += delta * delta;
                peak = std::max(peak, std::abs(delta));
            }
        }
        std::cout << "{\"matrix\":" << matrix << ",\"count\":" << count
                  << ",\"rmse\":" << std::sqrt(err / (3 * count)) << ",\"max\":" << peak << ",\"abba_ms\":[";
        for (U i = 0; i < passes; ++i)
            std::cout << (i ? "," : "")
                      << (ticks[2 * i + 1] - ticks[2 * i]) * props.properties.limits.timestampPeriod * 1.e-6;
        std::cout << "]}\n";
        vkDestroyQueryPool(d, query, nullptr);
        destroy();
        vkDestroyInstance(instance, nullptr);
        return 0;
    }
};
int main(int argc, char **argv) {
    return Linear{}.run(argc > 1 && std::string(argv[1]) == "matrix", argc > 2 ? pixels - 17 : pixels);
}
