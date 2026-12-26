#pragma once

#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <vector>

namespace rt {

// A state corresponds to a multiset of colored surface visits. Only one
// parent is needed for the product, but traversal can arrive in any order.
struct SpectralLayout {
    struct State { uint32_t parent,column; };
    std::vector<State> states;
    std::vector<uint32_t> children;
};

inline SpectralLayout makeSpectralLayout(unsigned columns,unsigned d,size_t wavelengths) {
    if(columns<1 || columns>8 || d>63 || wavelengths<1 || wavelengths>8192)
        throw std::invalid_argument("invalid spectral dimensions");
    // C(K+d,K) multisets (including the empty path), only C(K+d-1,K)
    // have successors. Bound the footprint before allocating any state rows.
    size_t count=1;
    for(unsigned i=1;i<=columns;++i) {
        count=count*(d+i)/i;
        if(count>(1u<<19) || count>(1u<<28)/wavelengths)
            throw std::runtime_error("spectral table too large; reduce depth, materials or wavelengths");
    }
    const size_t rows=count*d/(d+columns);
    if(rows*columns>(1u<<20))
        throw std::runtime_error("too many spectral transitions; reduce depth or material count");
    SpectralLayout out;
    auto& states=out.states;
    auto& children=out.children;
    states.resize(count);
    children.resize(rows*columns);
    uint32_t next=1;
    for(uint32_t i=0;i<rows;++i) {
        auto [parent,last]=states[i];
        for(uint32_t k=0;k<columns;++k) {
            // Enumerate sorted sequences in breadth-first order. If k < last,
            // appending k to the parent gives a lexicographically earlier sibling.
            // Its transition by 'last' already names the same multiset.
            auto& child=children[i*columns+k];
            if(k<last) {
                uint32_t earlier=children[parent*columns+k];
                child=children[earlier*columns+last];
            } else {
                child=next++;
                states[child]={i,k};
            }
        }
    }
    return out;
}

} // namespace rt
