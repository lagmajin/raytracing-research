#pragma once
#include "vk_probe.hpp"

struct PanelProbe : VulkanProbe {
    static constexpr float panel[] = {0, 0, 0, .75f, 0, 0, 0, 1, 0, 0, 1, 0, .75f, 0, 0, .75f, 1, 0};
    VkAccelerationStructureGeometryKHR geom[2]{};
    VkAccelerationStructureBuildGeometryInfoKHR builds[3]{};
    VkAccelerationStructureBuildSizesInfoKHR sizes[3]{};
    VkAccelerationStructureBuildRangeInfoKHR ranges[3]{};
    void
    configurePanels(U count, bool refit, bool motion,
                    PFN_vkGetAccelerationStructureBuildSizesKHR vkGetAccelerationStructureBuildSizesKHR) {

        for (auto &g : geom)
            g.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_KHR;
        geom[0].geometryType = VK_GEOMETRY_TYPE_TRIANGLES_KHR;
        geom[0].flags = VK_GEOMETRY_OPAQUE_BIT_KHR;
        auto &tri = geom[0].geometry.triangles;
        tri.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_TRIANGLES_DATA_KHR;
        tri.vertexFormat = VK_FORMAT_R32G32B32_SFLOAT;
        tri.vertexStride = 12;
        tri.maxVertex = 5;
        tri.indexType = VK_INDEX_TYPE_NONE_KHR;
        geom[1].geometryType = VK_GEOMETRY_TYPE_INSTANCES_KHR;
        geom[1].geometry.instances.sType =
            VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_GEOMETRY_INSTANCES_DATA_KHR;

        for (auto &size : sizes)
            size.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_SIZES_INFO_KHR;
        ranges[0].primitiveCount = 2;
        ranges[1].primitiveCount = ranges[2].primitiveCount = count;
        for (U i = 0; i < (motion ? 3 : 2); ++i) {
            auto &b = builds[i];
            b.sType = VK_STRUCTURE_TYPE_ACCELERATION_STRUCTURE_BUILD_GEOMETRY_INFO_KHR;
            b.type = i ? VK_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL_KHR
                       : VK_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL_KHR;
            b.flags = VK_BUILD_ACCELERATION_STRUCTURE_PREFER_FAST_TRACE_BIT_KHR;
            if (i == 2)
                b.flags |= VK_BUILD_ACCELERATION_STRUCTURE_MOTION_BIT_NV;
            if (i == 1 && refit)
                b.flags |= VK_BUILD_ACCELERATION_STRUCTURE_ALLOW_UPDATE_BIT_KHR;
            b.geometryCount = 1;
            b.pGeometries = &geom[i ? 1 : 0];
            vkGetAccelerationStructureBuildSizesKHR(d, VK_ACCELERATION_STRUCTURE_BUILD_TYPE_DEVICE_KHR, &b,
                                                    &ranges[i].primitiveCount, &sizes[i]);
        }
    }
};
