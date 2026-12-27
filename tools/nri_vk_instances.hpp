#pragma once

#include <array>
#include <cstdint>
#include <map>
#include <stdexcept>
#include <vector>

namespace vkpreview {

struct Range { uint32_t first, count; };
struct Instance { uint32_t base, mesh; std::array<float, 3> offset; };
struct Plan {
    std::vector<Range> meshes;
    std::vector<Instance> instances;
};

// Rasterization and material lookup still use the original world-space records.
// Share only exact translations of consecutive groups of N triangles. Nonmatching
// and trailing ranges retain their original positions and global triangle IDs.
template<class Vertex>
Plan planInstances(const std::vector<Vertex>& vertices, uint32_t group) {
    const uint32_t total = uint32_t(vertices.size() / 3);
    const Plan flat{{{0, total}}, {{0, 0, {}}}};
    if (!group || group > total / 2) return flat;
    if (total > (1u << 24)) throw std::runtime_error("instance triangle offsets exceed 24 bits");
    const uint32_t groups = total / group;
    std::map<std::vector<double>, uint32_t> canonical;
    std::vector<uint32_t> owner(groups), uses(groups), ids(groups);
    std::vector<std::array<float,3>> shifts(groups);
    for (uint32_t i = 0; i < groups; ++i) {
        const auto* v = vertices.data() + size_t(i)*group*3;
        std::vector<double> shape;
        shape.reserve(size_t(group)*9);
        for (size_t j = 0; j < size_t(group)*3; ++j)
            for (int axis = 0; axis < 3; ++axis)
                shape.push_back(double(v[j].position[axis]) - v[0].position[axis]);
        uint32_t first = canonical.emplace(std::move(shape), i).first->second;
        const auto* ref = vertices.data() + size_t(first)*group*3;
        if (first != i) {
            for (int axis = 0; axis < 3; ++axis) {
                const double d = double(v[0].position[axis]) - ref[0].position[axis];
                if (double(float(d)) != d) { first = i; shifts[i] = {}; break; }
                shifts[i][axis] = float(d);
            }
        }
        owner[i] = first;
        ++uses[first];
    }
    Plan plan;
    uint32_t pending = 0;
    auto flush = [&](uint32_t end) {
        if (pending == end) return;
        plan.instances.push_back({pending, uint32_t(plan.meshes.size()), {}});
        plan.meshes.push_back({pending, end-pending});
    };
    for (uint32_t i = 0; i < groups; ++i) {
        if (uses[owner[i]] < 2) continue;
        flush(i*group);
        if (owner[i] == i) {
            ids[i] = uint32_t(plan.meshes.size());
            plan.meshes.push_back({i*group, group});
        }
        plan.instances.push_back({i*group, ids[owner[i]], shifts[i]});
        pending = (i+1)*group;
    }
    flush(total);
    return plan;
}

} // namespace vkpreview
