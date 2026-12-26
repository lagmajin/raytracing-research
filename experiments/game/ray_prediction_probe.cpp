// Issue 51: fixed toy leaf ordering, not the repository's BVH implementation.
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
#include <limits>

struct Leaf { double lower, hit; };
struct Counts { int bounds=0, primitives=0, lookups=0, updates=0; };
struct Result { int leaf=-1; double hit=std::numeric_limits<double>::infinity(); Counts cost; };
struct Entry { uint32_t key,leaf; };

Result traverse(const std::array<Leaf,8>& leaves,int predicted) {
    Result r;
    auto test=[&](int i) {
        ++r.cost.bounds;
        if(leaves[i].lower>r.hit) return;
        ++r.cost.primitives;
        if(leaves[i].hit<r.hit) { r.hit=leaves[i].hit; r.leaf=i; }
    };
    if(predicted>=0) { ++r.cost.lookups; test(predicted); }
    for(int i=0;i<8;++i) if(i!=predicted) test(i);
    if(predicted>=0) ++r.cost.updates;
    return r;
}

int main() {
    // Bounds are exact here, deliberately far-to-near in storage order.
    std::array<Leaf,8> leaves{};
    for(int i=0;i<8;++i) leaves[i]={double(8-i),double(8-i)};
    Result base=traverse(leaves,-1), near=traverse(leaves,7), far=traverse(leaves,0);
    assert(base.leaf==7 && near.leaf==7 && far.leaf==7);
    assert(base.cost.bounds==8 && near.cost.bounds==8 && far.cost.bounds==8);
    assert(base.cost.primitives==8 && near.cost.primitives==1 && far.cost.primitives==8);
    // A cached leaf may intersect while another leaf is closer.
    assert(leaves[0].hit==8 && leaves[7].hit==1);
    std::cout<<"baseline: bound=8 primitive=8\n"
             <<"near_hint: bound=8 primitive=1 lookup=1 update=1\n"
             <<"far_hint: bound=8 primitive=8 lookup=1 update=1\n"
             <<"unsafe_return: hit=8 expected=1; exact_fallback=1\n"
             <<"one_entry_bytes="<<sizeof(Entry)<<"\n";
}
