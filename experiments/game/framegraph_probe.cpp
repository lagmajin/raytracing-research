// Standalone framegraph liveness / alias safety probe; no GPU API calls.
#include <algorithm>
#include <cassert>
#include <cstddef>
#include <functional>
#include <iostream>
#include <numeric>
#include <vector>

struct Resource { int producer, lastUser; std::size_t bytes; };

int main() {
    // Build -> trace -> denoise -> composite, plus unused debug output.
    // Dependencies describe observable data, not merely CPU submission order.
    const std::vector<std::vector<int>> dependencies{{},{0},{1},{2},{1}};
    std::vector<bool> live(dependencies.size(),false);
    std::function<void(int)> visit=[&](int pass) {
        if(live[pass]) return;
        live[pass]=true;
        for(int dep:dependencies[pass]) visit(dep);
    };
    visit(3);
    assert(std::count(live.begin(),live.end(),true)==4 && !live[4]);
    // Production and final consumption in the same pass overlap, so reuse
    // requires a strict end < start relation.
    const std::vector<Resource> resources{{0,1,10},{1,2,20},{2,3,10}};
    struct Slot { int lastUser; std::size_t capacity; };
    std::vector<Slot> slots;
    std::size_t baseline=0;
    for(const Resource& r:resources) {
        baseline+=r.bytes;
        auto found=std::find_if(slots.begin(),slots.end(),[&](const Slot& s) {
            return s.lastUser<r.producer && s.capacity>=r.bytes;
        });
        if(found==slots.end()) slots.push_back({r.lastUser,r.bytes});
        else found->lastUser=r.lastUser;
    }
    std::size_t reused=std::accumulate(slots.begin(),slots.end(),std::size_t(0),
        [](std::size_t sum,const Slot& s){return sum+s.capacity;});
    assert(baseline==40 && reused==30 && slots.size()==2);
    // A linear pass number is insufficient across asynchronous queues.
    // Passes 1 and 2 are independent: queue submission order is not a fence.
    const std::vector<std::vector<int>> asyncDeps{{},{0},{0}};
    std::function<bool(int,int)> depends=[&](int consumer,int producer) {
        if(consumer==producer) return true;
        for(int parent:asyncDeps[consumer]) if(depends(parent,producer)) return true;
        return false;
    };
    const bool numberedOrderSuggestsAlias=1<2;
    const bool fenceOrderAllowsAlias=depends(2,1);
    assert(numberedOrderSuggestsAlias && !fenceOrderAllowsAlias);
    std::cout<<"live_passes=4 removed_passes=1 serial_bytes_before="<<baseline
             <<" serial_bytes_after="<<reused<<" async_alias_without_dependency=rejected\n";
}
