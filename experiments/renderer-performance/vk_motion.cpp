// Nine deterministic shutter times. Compare rebuilding or refitting the
// regular TLAS at each time against one matrix-motion TLAS.
#include "vk_panel.hpp"
#include <array>
#include <string>
#include <bit>
using D = VkDeviceSize;
using Instance = VkAccelerationStructureInstanceKHR;
// The Vulkan array stride is 160 bytes even though the C struct is 152.
struct alignas(16) Motion {
    VkAccelerationStructureMotionInstanceNV value{};
};
static_assert(sizeof(Motion) == 160 && offsetof(Motion, value) == 0);
constexpr U count = 4096, times = 9, pixels = 512 * 512;
constexpr D output = (2ull * times + 1) * pixels * 8;
struct MotionProbe : PanelProbe {
    int run(bool refit) {
        if (auto rc = init())
            return rc;
        const char *names[] = {
            VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME, VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME,
            VK_KHR_RAY_TRACING_PIPELINE_EXTENSION_NAME, VK_NV_RAY_TRACING_MOTION_BLUR_EXTENSION_NAME};
        for (auto name : names)
            if (!has(name))
                return 77;
        VkPhysicalDeviceRayTracingMotionBlurFeaturesNV mf{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_MOTION_BLUR_FEATURES_NV};
        VkPhysicalDeviceRayTracingPipelineFeaturesKHR rt{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR, &mf};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR af{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR, &rt};
        VkPhysicalDeviceBufferDeviceAddressFeatures ba{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES, &af};
        VkPhysicalDeviceFeatures2 features{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &ba};
        vkGetPhysicalDeviceFeatures2(gpu, &features);
        if (!mf.rayTracingMotionBlur || !rt.rayTracingPipeline || !af.accelerationStructure ||
            !ba.bufferDeviceAddress)
            return 77;
        mf.rayTracingMotionBlurPipelineTraceRaysIndirect = false;
        rt = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_FEATURES_KHR, &mf, VK_TRUE};
        af = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR, &rt, VK_TRUE};
        ba = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES, &af, VK_TRUE};
        VkPhysicalDeviceRayTracingPipelinePropertiesKHR rp{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_TRACING_PIPELINE_PROPERTIES_KHR};
        VkPhysicalDeviceAccelerationStructurePropertiesKHR ap{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR, &rp};
        VkPhysicalDeviceProperties2 hw{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &ap};
        vkGetPhysicalDeviceProperties2(gpu, &hw);
        if (ap.maxInstanceCount < count || rp.maxRayDispatchInvocationCount < pixels)
            return 77;
        if (auto rc = open(&ba, names, 4, 1))
            return rc;
#define LOAD(name)                                                                                           \
    auto name = reinterpret_cast<PFN_##name>(vkGetDeviceProcAddr(d, #name));                                 \
    if (!name)                                                                                               \
    return 77
        LOAD(vkGetAccelerationStructureBuildSizesKHR);
        LOAD(vkCreateAccelerationStructureKHR);
        LOAD(vkGetAccelerationStructureDeviceAddressKHR);
        LOAD(vkDestroyAccelerationStructureKHR);
        LOAD(vkCmdBuildAccelerationStructuresKHR);
        LOAD(vkCreateRayTracingPipelinesKHR);
        LOAD(vkGetRayTracingShaderGroupHandlesKHR);
        LOAD(vkCmdTraceRaysKHR);
#undef LOAD
        configurePanels(count, refit, true, vkGetAccelerationStructureBuildSizesKHR);
        D cursor = output;
        auto reserve = [&](D bytes, D alignment = 256) {
            D start = (cursor + alignment - 1) & ~(alignment - 1);
            cursor = start + bytes;
            return start;
        };
        D vertices = reserve(sizeof(panel)), normal = reserve(count * times * sizeof(Instance)),
          dual = reserve(count * sizeof(Motion));
        D storage[3], scratchSize = 0;
        for (U i = 0; i < 3; ++i) {
            storage[i] = reserve(sizes[i].accelerationStructureSize);
            scratchSize = std::max({scratchSize, sizes[i].buildScratchSize, sizes[i].updateScratchSize});
        }
        U align = ap.minAccelerationStructureScratchOffsetAlignment;
        D scratch = reserve(scratchSize + align);
        U handle = rp.shaderGroupHandleSize;
        D stride = (handle + rp.shaderGroupBaseAlignment - 1) & ~D(rp.shaderGroupBaseAlignment - 1);
        if (stride > rp.maxShaderGroupStride)
            return 77;
        D sbt = reserve(6 * stride + rp.shaderGroupBaseAlignment);
        if (auto rc =
                allocate(cursor, VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT |
                                     VK_BUFFER_USAGE_SHADER_BINDING_TABLE_BIT_KHR |
                                     VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR |
                                     VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR))
            return rc;
        VkBufferDeviceAddressInfo bi{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, nullptr, buf};
        D base = vkGetBufferDeviceAddress(d, &bi);
        scratch = (base + scratch + align - 1) & ~D(align - 1);
        sbt = (base + sbt + rp.shaderGroupBaseAlignment - 1) & ~D(rp.shaderGroupBaseAlignment - 1);
        D addresses[3];
        VkAccelerationStructureMotionInfoNV mi{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_MOTION_INFO_NV,
                                               nullptr, count, 0};
        for (U i = 0; i < 3; ++i) {
            VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
            ci.buffer = buf;
            ci.offset = storage[i];
            ci.size = sizes[i].accelerationStructureSize;
            ci.type = builds[i].type;
            if (i == 2) {
                ci.pNext = &mi;
                ci.createFlags = VK_ACCELERATION_STRUCTURE_CREATE_MOTION_BIT_NV;
            }
            OK(vkCreateAccelerationStructureKHR(d, &ci, nullptr, &builds[i].dstAccelerationStructure));
            builds[i].scratchData.deviceAddress = scratch;
            VkAccelerationStructureDeviceAddressInfoKHR ai{
                VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR, nullptr,
                builds[i].dstAccelerationStructure};
            addresses[i] = vkGetAccelerationStructureDeviceAddressKHR(d, &ai);
        }
        geom[0].geometry.triangles.vertexData.deviceAddress = base + vertices;
        std::memcpy(words + vertices / 4, panel, sizeof(panel));
        std::vector<Instance> frames(count * times);
        std::vector<Motion> moving(count);
        for (U i = 0; i < count; ++i) {
            for (U j = 0; j < times; ++j) {
                auto &v = frames[j * count + i];
                v.mask = 255;
                v.instanceCustomIndex = i + 1;
                v.accelerationStructureReference = addresses[0];
                v.transform.matrix[0][0] = v.transform.matrix[1][1] = v.transform.matrix[2][2] = 1;
                v.transform.matrix[0][3] = float(i % 64) + float(j) / 8;
                v.transform.matrix[1][3] = float(i / 64);
                v.transform.matrix[2][3] = float(j) / 16;
            }
            moving[i].value.type = VK_ACCELERATION_STRUCTURE_MOTION_INSTANCE_TYPE_MATRIX_MOTION_NV;
            auto &v = moving[i].value.data.matrixMotionInstance;
            v.mask = 255;
            v.instanceCustomIndex = i + 1;
            v.accelerationStructureReference = addresses[0];
            v.transformT0 = frames[i].transform;
            v.transformT1 = frames[(times - 1) * count + i].transform;
        }
        std::memcpy(words + normal / 4, frames.data(), frames.size() * sizeof(Instance));
        std::memcpy(words + dual / 4, moving.data(), moving.size() * sizeof(Motion));
        if (auto rc = makePipelines(nullptr, nullptr, output))
            return rc;
        VkStridedDeviceAddressRegionKHR regions[2][3]{}, empty{};
        for (U m = 0; m < 2; ++m) {
            VkPipelineShaderStageCreateInfo stages[3]{};
            VkRayTracingShaderGroupCreateInfoKHR groups[3]{};
            const char *files[] = {m ? "MOTION.spv" : "CAMERA.spv", "rmiss.spv", "CLOSEST.spv"};
            VkShaderStageFlagBits bits[] = {VK_SHADER_STAGE_RAYGEN_BIT_KHR, VK_SHADER_STAGE_MISS_BIT_KHR,
                                            VK_SHADER_STAGE_CLOSEST_HIT_BIT_KHR};
            for (U i = 0; i < 3; ++i) {
                std::ifstream file(files[i], std::ios::binary | std::ios::ate);
                if (!file || file.tellg() <= 0 || size_t(file.tellg()) % 4)
                    return 2;
                std::vector<U> code(size_t(file.tellg()) / 4);
                file.seekg(0);
                if (!file.read((char *)code.data(), code.size() * 4))
                    return 2;
                VkShaderModuleCreateInfo mc{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
                mc.codeSize = code.size() * 4;
                mc.pCode = code.data();
                auto &stage = stages[i];
                stage.sType = VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO;
                stage.stage = bits[i];
                stage.pName = "main";
                OK(vkCreateShaderModule(d, &mc, nullptr, &stage.module));
                auto &g = groups[i];
                g.sType = VK_STRUCTURE_TYPE_RAY_TRACING_SHADER_GROUP_CREATE_INFO_KHR;
                g.type = i == 2 ? VK_RAY_TRACING_SHADER_GROUP_TYPE_TRIANGLES_HIT_GROUP_KHR
                                : VK_RAY_TRACING_SHADER_GROUP_TYPE_GENERAL_KHR;
                g.generalShader = i == 2 ? VK_SHADER_UNUSED_KHR : i;
                g.closestHitShader = i == 2 ? i : VK_SHADER_UNUSED_KHR;
                g.intersectionShader = g.anyHitShader = VK_SHADER_UNUSED_KHR;
            }
            VkRayTracingPipelineCreateInfoKHR pc{VK_STRUCTURE_TYPE_RAY_TRACING_PIPELINE_CREATE_INFO_KHR};
            pc.layout = root;
            pc.maxPipelineRayRecursionDepth = 1;
            pc.stageCount = pc.groupCount = 3;
            pc.pStages = stages;
            pc.pGroups = groups;
            if (m)
                pc.flags = VK_PIPELINE_CREATE_RAY_TRACING_ALLOW_MOTION_BIT_NV;
            OK(vkCreateRayTracingPipelinesKHR(d, VK_NULL_HANDLE, VK_NULL_HANDLE, 1, &pc, nullptr, &pipes[m]));
            for (auto &stage : stages)
                vkDestroyShaderModule(d, stage.module, nullptr);
            std::vector<char> handles(handle * 3);
            OK(vkGetRayTracingShaderGroupHandlesKHR(d, pipes[m], 0, 3, handles.size(), handles.data()));
            for (U j = 0; j < 3; ++j) {
                D a = sbt + (m * 3 + j) * stride;
                regions[m][j] = {a, stride, stride};
                std::memcpy((char *)words + (a - base), handles.data() + j * handle, handle);
            }
        }
        VkQueue q;
        vkGetDeviceQueue(d, family, 0, &q);
        auto c = cmd[0];
        constexpr U repeats = 12;
        VkQueryPoolCreateInfo qc{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qc.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qc.queryCount = 2 * repeats * times * 4 + 2;
        VkQueryPool query;
        OK(vkCreateQueryPool(d, &qc, nullptr, &query));
        VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
        OK(vkBeginCommandBuffer(c, &begin));
        vkCmdResetQueryPool(c, query, 0, qc.queryCount);
        auto sync = [&]() {
            VkMemoryBarrier b{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            b.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
            b.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
            vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0,
                                 1, &b, 0, nullptr, 0, nullptr);
        };
        auto build = [&](U i) {
            const auto *range = &ranges[i];
            vkCmdBuildAccelerationStructuresKHR(c, 1, &builds[i], &range);
            sync();
        };
        build(0);
        vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR, root, 0, 1, &set, 0, nullptr);
        auto stamp = [&](U i) { vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, i); };
        for (U r = 0; r < repeats; ++r)
            for (U j = 0; j < 2; ++j) {
                U m = j ^ (r % 2);
                vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR, pipes[m]);
                for (U t = 0; t < times; ++t) {
                    U index = ((r * 2 + m) * times + t) * 4;
                    stamp(index);
                    if (!m || !t) {
                        geom[1].geometry.instances.data.deviceAddress =
                            base + (m ? dual : normal + count * t * sizeof(Instance));
                        auto &b = builds[1 + m];
                        bool update = refit && !m && t;
                        b.mode = update ? VK_BUILD_ACCELERATION_STRUCTURE_MODE_UPDATE_KHR
                                        : VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
                        b.srcAccelerationStructure = update ? b.dstAccelerationStructure : VK_NULL_HANDLE;
                        build(1 + m);
                    }
                    stamp(index + 1);
                    U args[] = {U(addresses[m + 1]), U(addresses[m + 1] >> 32), m * times + t};
                    vkCmdPushConstants(c, root, VK_SHADER_STAGE_RAYGEN_BIT_KHR, 0, 12, args);
                    stamp(index + 2);
                    vkCmdTraceRaysKHR(c, &regions[m][0], &regions[m][1], &regions[m][2], &empty, 512, 512, 1);
                    sync();
                    stamp(index + 3);
                }
            }
        // Trace all shutter times within the same dispatch too. Check against
        // static slices independently from the timed reconstruction.
        vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_RAY_TRACING_KHR, pipes[1]);
        U mixed[] = {U(addresses[2]), U(addresses[2] >> 32), 2 * times};
        vkCmdPushConstants(c, root, VK_SHADER_STAGE_RAYGEN_BIT_KHR, 0, 12, mixed);
        stamp(qc.queryCount - 2);
        vkCmdTraceRaysKHR(c, &regions[1][0], &regions[1][1], &regions[1][2], &empty, 512, 512, 1);
        sync();
        stamp(qc.queryCount - 1);
        VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        host.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
        host.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
        vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_RAY_TRACING_SHADER_BIT_KHR, VK_PIPELINE_STAGE_HOST_BIT, 0,
                             1, &host, 0, nullptr, 0, nullptr);
        OK(vkEndCommandBuffer(c));
        VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
        submit.commandBufferCount = 1;
        submit.pCommandBuffers = &c;
        OK(vkQueueSubmit(q, 1, &submit, VK_NULL_HANDLE));
        OK(vkQueueWaitIdle(q));
        std::vector<uint64_t> ticks(qc.queryCount);
        OK(vkGetQueryPoolResults(d, query, 0, qc.queryCount, qc.queryCount * 8, ticks.data(), 8,
                                 VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
        std::vector<U> results(output / 4);
        std::memcpy(results.data(), words, output);
        U errors = 0, invalid = 0, partial = 0, mixedErrors = 0;
        for (U i = 0; i < pixels; ++i) {
            U samples = 0;
            for (U t = 0; t < times; ++t) {
                U a = (t * pixels + i) * 2, b = a + times * pixels * 2;
                int x = int(i % 512) - int(t);
                U id = x < 0 || x % 8 >= 6 ? 0 : 1 + (i / 4096) * 64 + U(x / 8);
                U depth = id ? std::bit_cast<U>(2.f - float(t) / 16) : 0;
                invalid += results[a] != id || results[a + 1] != depth;
                errors += results[a] != results[b] || results[a + 1] != results[b + 1];
                samples += results[b] != 0;
            }
            U a = ((i % times) * pixels + i) * 2, b = (2 * times * pixels + i) * 2;
            mixedErrors += results[a] != results[b] || results[a + 1] != results[b + 1];
            partial += samples > 0 && samples < times;
        }
        std::cout << "{\"refit\":" << refit << ",\"mismatch\":" << errors << ",\"invalid\":" << invalid
                  << ",\"partial\":" << partial << ",\"mixed_mismatch\":" << mixedErrors << ",\"mixed_us\":"
                  << (ticks.back() - ticks[ticks.size() - 2]) * props.properties.limits.timestampPeriod /
                         1000.
                  << ",\"normal_bytes\":" << sizes[1].accelerationStructureSize
                  << ",\"motion_bytes\":" << sizes[2].accelerationStructureSize << ",\"samples_us\":[";
        for (U r = 2; r < repeats; ++r) {
            std::cout << (r == 2 ? "[" : ",[");
            for (U m = 0; m < 2; ++m) {
                U start = (r * 2 + m) * times * 4;
                uint64_t as = 0, trace = 0;
                for (U t = 0; t < times; ++t) {
                    U k = start + 4 * t;
                    if (!m || !t)
                        as += ticks[k + 1] - ticks[k];
                    trace += ticks[k + 3] - ticks[k + 2];
                }
                double us = props.properties.limits.timestampPeriod / 1000.;
                std::cout << (m ? "," : "") << as * us << "," << trace * us << ","
                          << (ticks[start + times * 4 - 1] - ticks[start]) * us;
            }
            std::cout << "]";
        }
        std::cout << "]}\n";
        vkDestroyQueryPool(d, query, nullptr);
        for (auto &b : builds)
            vkDestroyAccelerationStructureKHR(d, b.dstAccelerationStructure, nullptr);
        destroy();
        vkDestroyInstance(instance, nullptr);
        return errors || invalid || mixedErrors || !partial ? 3 : 0;
    }
};
int main(int argc, char **argv) { return MotionProbe{}.run(argc > 1 && std::string(argv[1]) == "refit"); }
