// Standalone Vulkan 1.3 probe. One shared read-only table, disjoint outputs.
// A timeline gate releases both queues after both submissions are on the device.
#include "vk_probe.hpp"
constexpr U pixels = 1920 * 1080, table = 65536 * 28;
struct Mix : VulkanProbe {
    int run() {
        if (auto rc = init())
            return rc;
        U required = VK_SUBGROUP_FEATURE_PARTITIONED_BIT_NV | VK_SUBGROUP_FEATURE_SHUFFLE_BIT |
                     VK_SUBGROUP_FEATURE_BALLOT_BIT | VK_SUBGROUP_FEATURE_BASIC_BIT;
        if (sg.subgroupSize != 32 || !(sg.supportedStages & VK_SHADER_STAGE_COMPUTE_BIT) ||
            (sg.supportedOperations & required) != required)
            return 77;
        const char *names[] = {VK_NV_SHADER_SUBGROUP_PARTITIONED_EXTENSION_NAME,
                               VK_NV_COMPUTE_OCCUPANCY_PRIORITY_EXTENSION_NAME};
        if (!has(names[0]))
            return 77;
        VkPhysicalDeviceComputeOccupancyPriorityFeaturesNV occ{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_COMPUTE_OCCUPANCY_PRIORITY_FEATURES_NV};
        VkPhysicalDeviceTimelineSemaphoreFeatures timeline{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_TIMELINE_SEMAPHORE_FEATURES, has(names[1]) ? &occ : nullptr};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &timeline};
        vkGetPhysicalDeviceFeatures2(gpu, &features);
        if (!timeline.timelineSemaphore)
            return 77;
        if (!occ.computeOccupancyPriority)
            timeline.pNext = nullptr;
        if (auto rc = open(&timeline, names, 1 + occ.computeOccupancyPriority, 2))
            return rc;
        auto priority = (PFN_vkCmdSetComputeOccupancyPriorityNV)vkGetDeviceProcAddr(
            d, "vkCmdSetComputeOccupancyPriorityNV");
        std::cerr << "computeOccupancyPriority=" << occ.computeOccupancyPriority
                  << " cmd=" << (priority != nullptr) << "\n";
        if (auto rc = allocate(4 * (table + 2 * pixels)))
            return rc;
        for (U i = 0; i < table; ++i)
            words[i] = (i * 2654435761u) ^ (i >> 3);
        if (auto rc = makePipelines("plain.spv", "shared.spv"))
            return rc;
        VkQueryPoolCreateInfo qc{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qc.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qc.queryCount = 4;
        VkQueryPool query;
        OK(vkCreateQueryPool(d, &qc, nullptr, &query));
        VkSemaphoreTypeCreateInfo st{VK_STRUCTURE_TYPE_SEMAPHORE_TYPE_CREATE_INFO};
        st.semaphoreType = VK_SEMAPHORE_TYPE_TIMELINE;
        VkSemaphoreCreateInfo sc{VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO, &st};
        VkSemaphore gate;
        OK(vkCreateSemaphore(d, &sc, nullptr, &gate));
        uint64_t serial = 0;
        using Clock = std::chrono::steady_clock;
        for (U ids : {1, 4, 32, 0}) {
            bool dual = ids == 0;
            if (dual && (!priority || !occ.computeOccupancyPriority))
                continue;
            std::vector<U> reference;
            for (U it = 0; it < (dual ? 168u : 48u); ++it) {
                ++serial;
                OK(vkResetCommandPool(d, cmdPool, 0));
                U mode = dual ? (it % 4 + it / 4) % 4 : ((it + 1) / 2) % 2;
                for (U k = 0; k <= U(dual); ++k) {
                    U q = dual ? (k ^ ((it / 4) % 2)) : 0;
                    VkCommandBuffer c = cmd[q];
                    VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
                    OK(vkBeginCommandBuffer(c, &begin));
                    vkCmdResetQueryPool(c, query, 2 * q, 2);
                    if (dual && mode) {
                        VkComputeOccupancyPriorityParametersNV p{
                            VK_STRUCTURE_TYPE_COMPUTE_OCCUPANCY_PRIORITY_PARAMETERS_NV};
                        p.occupancyPriority = mode == 1 ? .5f : q ? .25f : .75f;
                        p.occupancyThrottling = mode == 3 && q ? .5f : 0.f;
                        priority(c, &p);
                    }
                    U args[] = {dual ? 4 : ids, table + (dual ? q : mode) * pixels,
                                dual ? (q ? 512u : 128u) : 0u};
                    vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipes[dual ? q : mode]);
                    vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 0, nullptr);
                    vkCmdPushConstants(c, root, VK_SHADER_STAGE_COMPUTE_BIT, 0, 12, args);
                    vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, query, 2 * q);
                    vkCmdDispatch(c, pixels / 64, 1, 1);
                    vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, 2 * q + 1);
                    VkMemoryBarrier mb{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
                    mb.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
                    mb.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
                    vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT,
                                         0, 1, &mb, 0, nullptr, 0, nullptr);
                    OK(vkEndCommandBuffer(c));
                    VkQueue queue;
                    vkGetDeviceQueue(d, family, q, &queue);
                    VkTimelineSemaphoreSubmitInfo ti{VK_STRUCTURE_TYPE_TIMELINE_SEMAPHORE_SUBMIT_INFO};
                    ti.waitSemaphoreValueCount = 1;
                    ti.pWaitSemaphoreValues = &serial;
                    VkPipelineStageFlags stage = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
                    VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO, &ti};
                    submit.waitSemaphoreCount = submit.commandBufferCount = 1;
                    submit.pWaitSemaphores = &gate;
                    submit.pWaitDstStageMask = &stage;
                    submit.pCommandBuffers = &c;
                    OK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
                }
                VkSemaphoreSignalInfo signal{VK_STRUCTURE_TYPE_SEMAPHORE_SIGNAL_INFO};
                signal.semaphore = gate;
                signal.value = serial;
                auto start = Clock::now();
                OK(vkSignalSemaphore(d, &signal));
                OK(vkDeviceWaitIdle(d));
                double wall = std::chrono::duration<double, std::micro>(Clock::now() - start).count();
                if (dual && it == 0)
                    reference.assign(words + table, words + table + 2 * pixels);
                if (dual && it > 0 && it < 4 && std::memcmp(reference.data(), words + table, 8 * pixels))
                    return 4;
                uint64_t t[4]{};
                OK(vkGetQueryPoolResults(d, query, 0, dual ? 4 : 2, sizeof(t), t, 8,
                                         VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
                double us = props.properties.limits.timestampPeriod * .001;
                if (it >= 8)
                    std::cout << "{\"ids\":" << ids << ",\"mode\":" << mode
                              << ",\"q0_us\":" << (t[1] - t[0]) * us << ",\"both_us\":" << wall
                              << ",\"q1_us\":" << (t[3] - t[2]) * us << "}\n";
            }
            if (!dual && std::memcmp(words + table, words + table + pixels, 4 * pixels))
                return 3;
        }
        vkDestroySemaphore(d, gate, nullptr);
        vkDestroyQueryPool(d, query, nullptr);
        destroy();
        vkDestroyInstance(instance, nullptr);
        return 0;
    }
};
int main() { return Mix{}.run(); }
