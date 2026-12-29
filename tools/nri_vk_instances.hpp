#pragma once

#include <array>
#include <algorithm>
#include <cmath>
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

// Split median centroids on the widest axis. Keep original vertex and
// shading records in place; only the AS index stream uses this order.
template<class Vertex>
std::vector<uint32_t> spatialOrder(const std::vector<Vertex>& v,uint32_t leaf,Plan& plan,bool overlap=false) {
    if(!leaf || v.empty() || v.size()%3) throw std::runtime_error("invalid spatial input");
    plan={};
    std::vector<uint32_t> ids(v.size()/3);
    std::vector<std::array<double,3>> centers(ids.size());
    for(uint32_t i=0;i<ids.size();++i) {
        ids[i]=i;
        for(int k=0;k<3;++k) {
            for(int j=0;j<3;++j) centers[i][k]+=v[i*3+j].position[k];
            if(!std::isfinite(centers[i][k])) throw std::runtime_error("invalid centroid");
        }
    }
    auto split=[&](auto&& self,uint32_t a,uint32_t b)->void {
        auto lo=centers[ids[a]],hi=lo;
        for(auto i=a+1;i<b;++i) for(int k=0;k<3;++k) {
            lo[k]=std::min(lo[k],centers[ids[i]][k]);
            hi[k]=std::max(hi[k],centers[ids[i]][k]);
        }
        int axis=0;
        for(int k=1;k<3;++k) if(hi[k]-lo[k]>hi[axis]-lo[axis]) axis=k;
        auto less=[&](uint32_t i,uint32_t j){
            auto x=centers[i][axis],y=centers[j][axis];
            return x==y ? i<j : x<y;
        };
        if(b-a<=leaf) {
            std::sort(ids.begin()+a,ids.begin()+b,less);
            plan.instances.push_back({a,uint32_t(plan.meshes.size()),{}});
            plan.meshes.push_back({a,b-a});
            return;
        }
        auto m=a+(b-a)/2;
        if(overlap) {
            // Same leaf counts as median splitting. Compare all three axes
            // using full triangle extents, not just the centroid boxes.
            double best=1.e300;
            int chosen=axis;
            for(axis=0;axis<3;++axis) {
                std::nth_element(ids.begin()+a,ids.begin()+m,ids.begin()+b,less);
                double lower[2][3], upper[2][3];
                for(int j=0;j<2;++j) for(int k=0;k<3;++k) {
                    lower[j][k]=1.e100;
                    upper[j][k]=-1.e100;
                }
                for(auto i=a;i<b;++i) for(int t=0;t<3;++t) for(int k=0;k<3;++k) {
                    double x=v[ids[i]*3+t].position[k];
                    int j=i>=m;
                    lower[j][k]=std::min(lower[j][k],x);
                    upper[j][k]=std::max(upper[j][k],x);
                }
                double cost=0,common[3];
                bool intersects=true;
                for(int k=0;k<3;++k) {
                    int l=(k+1)%3;
                    for(int j=0;j<2;++j)
                        cost+=(upper[j][k]-lower[j][k])*(upper[j][l]-lower[j][l]);
                    common[k]=std::min(upper[0][k],upper[1][k])-std::max(lower[0][k],lower[1][k]);
                    intersects &= common[k]>=0;
                }
                if(intersects) for(int k=0;k<3;++k) cost+=2*common[k]*common[(k+1)%3];
                if(cost<best) { best=cost; chosen=axis; }
            }
            axis=chosen;
        }
        std::nth_element(ids.begin()+a,ids.begin()+m,ids.begin()+b,less);
        self(self,a,m);
        self(self,m,b);
    };
    split(split,0,uint32_t(ids.size()));
    return ids;
}
// Pairwise intersection volume, counting each pair once. Diagnostic only.
template<class Vertex>
double overlapVolume(const std::vector<Vertex>& vertices,const std::vector<uint32_t>& order,const Plan& plan) {
    struct Box { double lo[3],hi[3]; };
    if(plan.meshes.size()>256) return -1; // cap the quadratic diagnostic
    std::vector<Box> boxes;
    double volume=0;
    for(auto range:plan.meshes) {
        Box box{{1.e100,1.e100,1.e100},{-1.e100,-1.e100,-1.e100}};
        for(auto i=range.first;i<range.first+range.count;++i)
            for(int t=0;t<3;++t) for(int k=0;k<3;++k) {
                double x=vertices[3*order[i]+t].position[k];
                box.lo[k]=std::min(box.lo[k],x);
                box.hi[k]=std::max(box.hi[k],x);
            }
        for(const auto& other:boxes) {
            double v=1;
            for(int k=0;k<3;++k)
                v*=std::max(0.,std::min(box.hi[k],other.hi[k])-std::max(box.lo[k],other.lo[k]));
            volume+=v;
        }
        boxes.push_back(box);
    }
    return volume;
}

} // namespace vkpreview
