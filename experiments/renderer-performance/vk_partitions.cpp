// Compare ordinary rebuilds and incremental PTLAS writes on the same moving grid.
#include "vk_panel.hpp"
#include <array>
#include <string>

using D = VkDeviceSize;
using AS = VkAccelerationStructureKHR;
using Instance = VkAccelerationStructureInstanceKHR;
using Write = VkPartitionedAccelerationStructureWriteInstanceDataNV;
using Indirect = VkBuildPartitionedAccelerationStructureIndirectCommandNV;
constexpr U count = 65536, parts = count / 64, trials = 24;
constexpr D output = 2 * 1024 * 1024 * 20 + 2 * 256 * 4;

struct Partitions : PanelProbe {
    int run(bool scatter, bool refit) {
        if (auto rc = init())
            return rc;
        const char *names[] = {
            VK_KHR_ACCELERATION_STRUCTURE_EXTENSION_NAME, VK_KHR_DEFERRED_HOST_OPERATIONS_EXTENSION_NAME,
            VK_KHR_RAY_QUERY_EXTENSION_NAME, VK_NV_PARTITIONED_ACCELERATION_STRUCTURE_EXTENSION_NAME};
        for (auto name : names)
            if (!has(name))
                return 77;
        VkPhysicalDevicePartitionedAccelerationStructureFeaturesNV pt{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PARTITIONED_ACCELERATION_STRUCTURE_FEATURES_NV};
        VkPhysicalDeviceRayQueryFeaturesKHR ray{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_RAY_QUERY_FEATURES_KHR,
                                                &pt};
        VkPhysicalDeviceAccelerationStructureFeaturesKHR af{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR, &ray};
        VkPhysicalDeviceBufferDeviceAddressFeatures ba{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES, &af};
        VkPhysicalDeviceFeatures2 support{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &ba};
        vkGetPhysicalDeviceFeatures2(gpu, &support);
        if (!pt.partitionedAccelerationStructure || !ray.rayQuery || !af.accelerationStructure ||
            !ba.bufferDeviceAddress)
            return 77;
        af = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_FEATURES_KHR, &ray, VK_TRUE};
        ba = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_BUFFER_DEVICE_ADDRESS_FEATURES, &af, VK_TRUE};
        VkPhysicalDevicePartitionedAccelerationStructurePropertiesNV pp{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PARTITIONED_ACCELERATION_STRUCTURE_PROPERTIES_NV};
        VkPhysicalDeviceAccelerationStructurePropertiesKHR ap{
            VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ACCELERATION_STRUCTURE_PROPERTIES_KHR, &pp};
        VkPhysicalDeviceProperties2 properties{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &ap};
        vkGetPhysicalDeviceProperties2(gpu, &properties);
        if (pp.maxPartitionCount < parts || ap.maxInstanceCount < count)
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
        LOAD(vkGetPartitionedAccelerationStructuresBuildSizesNV);
        LOAD(vkCmdBuildPartitionedAccelerationStructuresNV);
#undef LOAD
        configurePanels(count,refit,false,vkGetAccelerationStructureBuildSizesKHR);
        VkBuildPartitionedAccelerationStructureInfoNV partition{
            VK_STRUCTURE_TYPE_BUILD_PARTITIONED_ACCELERATION_STRUCTURE_INFO_NV};
        auto &in = partition.input;
        in.sType = VK_STRUCTURE_TYPE_PARTITIONED_ACCELERATION_STRUCTURE_INSTANCES_INPUT_NV;
        in.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR;
        in.instanceCount = count;
        in.partitionCount = parts;
        in.maxInstancePerPartitionCount = 64;
        vkGetPartitionedAccelerationStructuresBuildSizesNV(d, &in, &sizes[2]);
        D cursor = output;
        auto reserve = [&](D size, D alignment = 256) {
            D offset = (cursor + alignment - 1) & ~(alignment - 1);
            cursor = offset + size;
            return offset;
        };
        D vertices = reserve(sizeof(panel)), normal[2], writes[2], commands[2], storage[3];
        for (U i = 0; i < 2; ++i) {
            normal[i] = reserve(count * sizeof(Instance));
            writes[i] = reserve(count * sizeof(Write));
            commands[i] = reserve(sizeof(Indirect));
        }
        D one = reserve(16 + sizeof(Indirect)), scratchSize = 0;
        for (U i = 0; i < 3; ++i) {
            storage[i] = reserve(sizes[i].accelerationStructureSize);
            scratchSize = std::max({scratchSize, sizes[i].buildScratchSize, sizes[i].updateScratchSize});
        }
        U align = std::max(256u, ap.minAccelerationStructureScratchOffsetAlignment);

        if (auto rc = allocate(cursor, VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_BUILD_INPUT_READ_ONLY_BIT_KHR |
                                           VK_BUFFER_USAGE_ACCELERATION_STRUCTURE_STORAGE_BIT_KHR |
                                           VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT))
            return rc;
        VkBufferDeviceAddressInfo bufferInfo{VK_STRUCTURE_TYPE_BUFFER_DEVICE_ADDRESS_INFO, nullptr, buf};
        D base = vkGetBufferDeviceAddress(d, &bufferInfo);
        if (base % 256)
            return 77;
        // Keep scratch in a separate allocation so the validation layer can
        // also distinguish its address range from the opaque PTLAS.
        VulkanProbe work;
        work.gpu = gpu;
        work.d = d;
        work.props.properties = props.properties;
        if (auto rc = work.allocate(scratchSize + align, VK_BUFFER_USAGE_SHADER_DEVICE_ADDRESS_BIT))
            return rc;
        bufferInfo.buffer = work.buf;
        D scratch = (vkGetBufferDeviceAddress(d, &bufferInfo) + align - 1) & ~D(align - 1);
        for (U i = 0; i < 2; ++i) {
            VkAccelerationStructureCreateInfoKHR ci{VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_CREATE_INFO_KHR};
            ci.buffer = buf;
            ci.offset = storage[i];
            ci.size = sizes[i].accelerationStructureSize;
            ci.type = builds[i].type;
            OK(vkCreateAccelerationStructureKHR(d, &ci, nullptr, &builds[i].dstAccelerationStructure));
            builds[i].scratchData.deviceAddress = scratch;
        }
        partition.dstAccelerationStructureData = base + storage[2];
        partition.scratchData = scratch;
        partition.srcInfosCount = base + one;
        words[one / 4] = 1;
        std::memcpy(words + vertices / 4, panel, sizeof(panel));
        geom[0].geometry.triangles.vertexData.deviceAddress = base + vertices;
        VkAccelerationStructureDeviceAddressInfoKHR ai{
            VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_DEVICE_ADDRESS_INFO_KHR, nullptr,
            builds[0].dstAccelerationStructure};
        D address = vkGetAccelerationStructureDeviceAddressKHR(d, &ai);
        if (auto rc = makePipelines("p0.spv", "p1.spv", output))
            return rc;
        ai.accelerationStructure = builds[1].dstAccelerationStructure;
        D handles[] = {vkGetAccelerationStructureDeviceAddressKHR(d, &ai),
                       partition.dstAccelerationStructureData};
        VkQueue queue;
        vkGetDeviceQueue(d, family, 0, &queue);
        VkCommandBuffer c = cmd[0];
        VkQueryPoolCreateInfo qc{VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO};
        qc.queryType = VK_QUERY_TYPE_TIMESTAMP;
        qc.queryCount = 8 * trials;
        VkQueryPool query;
        OK(vkCreateQueryPool(d, &qc, nullptr, &query));
        VkMemoryBarrier barrier{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
        barrier.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT;
        barrier.dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_MEMORY_WRITE_BIT;
        auto sync = [&] {
            vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0,
                                 1, &barrier, 0, nullptr, 0, nullptr);
        };
        auto build = [&](U i) {
            const auto *range = &ranges[i];
            vkCmdBuildAccelerationStructuresKHR(c, 1, &builds[i], &range);
            sync();
        };
        for (U moving : {1u, 64u, 1024u, 8192u, count}) {
            // Inputs for both poses stay resident. Odd iterations restore pose zero.
            std::vector<Instance> full(count);
            std::vector<Write> delta(count);
            for (U pose = 0; pose < 2; ++pose) {
                for (U i = 0; i < count; ++i) {
                    auto &obj = full[i];
                    obj.transform.matrix[0][0] = obj.transform.matrix[1][1] = obj.transform.matrix[2][2] = 1;
                    float shift = pose && i < moving ? .25f : 0.f;
                    obj.transform.matrix[0][3] = float(i % 256) + shift;
                    obj.transform.matrix[1][3] = float(i / 256);
                    obj.transform.matrix[2][3] = shift;
                    obj.accelerationStructureReference = address;
                    obj.mask = 255;
                    obj.instanceCustomIndex = i + 1;
                    auto &w = delta[i];
                    w.transform = obj.transform;
                    w.instanceID = i + 1;
                    w.instanceMask = 255;
                    w.instanceIndex = i;
                    w.partitionIndex = scatter ? i % parts : i / 64;
                    w.accelerationStructure = address;
                }
                std::memcpy(words + normal[pose] / 4, full.data(), count * sizeof(Instance));
                std::memcpy(words + writes[pose] / 4, delta.data(), count * sizeof(Write));
                Indirect op{VK_PARTITIONED_ACCELERATION_STRUCTURE_OP_TYPE_WRITE_INSTANCE_NV,
                            moving,
                            {base + writes[pose], sizeof(Write)}};
                std::memcpy(words + commands[pose] / 4, &op, sizeof(op));
            }
            auto *mismatch = words + 2 * 1024 * 1024 * 5;
            std::fill_n(mismatch, 512, 0u);
            OK(vkResetCommandPool(d, cmdPool, 0));
            VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
            OK(vkBeginCommandBuffer(c, &begin));
            vkCmdResetQueryPool(c, query, 0, qc.queryCount);
            if (moving == 1)
                build(0);
            if (refit) {
                geom[1].geometry.instances.data.deviceAddress = base + normal[0];
                builds[1].srcAccelerationStructure = VK_NULL_HANDLE;
                builds[1].mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_BUILD_KHR;
                build(1);
                builds[1].mode = VK_BUILD_ACCELERATION_STRUCTURE_MODE_UPDATE_KHR;
                builds[1].srcAccelerationStructure = builds[1].dstAccelerationStructure;
            }
            // Rebuild the initial PTLAS with all instances before measuring updates.
            Indirect initial{VK_PARTITIONED_ACCELERATION_STRUCTURE_OP_TYPE_WRITE_INSTANCE_NV,
                             count,
                             {base + writes[0], sizeof(Write)}};
            std::memcpy(words + one / 4 + 4, &initial, sizeof(initial));
            partition.srcAccelerationStructureData = 0;
            partition.srcInfos = base + one + 16;
            vkCmdBuildPartitionedAccelerationStructuresNV(c, &partition);
            sync();
            partition.srcAccelerationStructureData = partition.dstAccelerationStructureData;
            vkCmdBindDescriptorSets(c, VK_PIPELINE_BIND_POINT_COMPUTE, root, 0, 1, &set, 0, nullptr);
            auto stamp = [&](U index) {
                vkCmdWriteTimestamp(c, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, query, index);
            };
            for (U i = 0; i < trials; ++i) {
                U pose = (i + 1) % 2;
                geom[1].geometry.instances.data.deviceAddress = base + normal[pose];
                partition.srcInfos = base + commands[pose];
                for (U j = 0; j < 2; ++j) {
                    U mode = j ^ ((i / 2) % 2);
                    U id = i * 8 + 4 * mode;
                    stamp(id);
                    if (mode) {
                        vkCmdBuildPartitionedAccelerationStructuresNV(c, &partition);
                        sync();
                    } else
                        build(1);
                    stamp(id + 1);
                    vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_COMPUTE, pipes[mode]);
                    U args[] = {U(handles[mode]), U(handles[mode] >> 32), mode};
                    vkCmdPushConstants(c, root, VK_SHADER_STAGE_COMPUTE_BIT, 0, 12, args);
                    stamp(id + 2);
                    vkCmdDispatch(c, 16384, 1, 1);
                    sync();
                    stamp(id + 3);
                }
                U verify[] = {pose * moving, 0, i + 2};
                vkCmdPushConstants(c, root, VK_SHADER_STAGE_COMPUTE_BIT, 0, 12, verify);
                vkCmdDispatch(c, 16384, 1, 1);
                sync();
            }
            VkMemoryBarrier host{VK_STRUCTURE_TYPE_MEMORY_BARRIER};
            host.srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT;
            host.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
            vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1,
                                 &host, 0, nullptr, 0, nullptr);
            OK(vkEndCommandBuffer(c));
            VkSubmitInfo submit{VK_STRUCTURE_TYPE_SUBMIT_INFO};
            submit.commandBufferCount = 1;
            submit.pCommandBuffers = &c;
            OK(vkQueueSubmit(queue, 1, &submit, VK_NULL_HANDLE));
            OK(vkQueueWaitIdle(queue));
            std::array<uint64_t, 8 * trials> ticks{};
            OK(vkGetQueryPoolResults(d, query, 0, qc.queryCount, sizeof(ticks), ticks.data(), 8,
                                     VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
            U errors = 0, invalid = 0;
            for (U i = 0; i < trials; ++i) {
                errors += mismatch[i];
                invalid += mismatch[i + 256];
            }
            std::cout << "{\"scatter\":" << scatter << ",\"refit\":" << refit << ",\"moving\":" << moving
                      << ",\"mismatch\":" << errors << ",\"invalid\":" << invalid
                      << ",\"rays\":" << trials * 1024 * 1024
                      << ",\"normal_bytes\":" << sizes[1].accelerationStructureSize
                      << ",\"partition_bytes\":" << sizes[2].accelerationStructureSize << ",\"samples_us\":[";
            for (U i = 4; i < trials; ++i) {
                std::cout << (i == 4 ? "[" : ",[");
                for (U j = 0; j < 8; j += 2) {
                    U k = i * 8 + j;
                    std::cout << (j ? "," : "")
                              << (ticks[k + 1] - ticks[k]) * props.properties.limits.timestampPeriod / 1000.;
                }
                std::cout << "]";
            }
            std::cout << "]}\n";
            if (errors || invalid)
                return 3;
        }
        vkDestroyQueryPool(d, query, nullptr);
        for (auto &b : builds)
            vkDestroyAccelerationStructureKHR(d, b.dstAccelerationStructure, nullptr);
        vkUnmapMemory(d, work.memory);
        vkDestroyBuffer(d, work.buf, nullptr);
        vkFreeMemory(d, work.memory, nullptr);
        destroy();
        vkDestroyInstance(instance, nullptr);
        return 0;
    }
};
int main(int argc, char **argv) {
    return Partitions{}.run(argc > 1 && std::string(argv[1]) == "scatter",
                            argc > 2 && std::string(argv[2]) == "refit");
}
