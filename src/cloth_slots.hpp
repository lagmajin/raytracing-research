#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <vector>

namespace rt {
// Temporary inverse map for mesh packing and cache serialization. Source
// indices may span a large scene even when only a few objects are cloth.
class ClothSlots {
    static constexpr size_t width=256;
    using Page=std::array<uint32_t,width>;
    std::vector<std::unique_ptr<Page>> pages;
    size_t allocated=0;
public:
    explicit ClothSlots(size_t count):pages(count/width+(count%width!=0)) {}
    void set(size_t source,uint32_t slot) {
        auto& page=pages.at(source/width);
        if(!page) {
            page=std::make_unique<Page>();
            ++allocated;
        }
        (*page)[source%width]=slot+1; // zero denotes an unmapped primitive
    }
    uint32_t at(size_t source) const {
        const auto& page=pages.at(source/width);
        if(!page || !(*page)[source%width]) throw std::out_of_range("missing cloth face");
        return (*page)[source%width]-1;
    }
    size_t bytes() const {
        return pages.size()*sizeof(pages[0])+allocated*sizeof(Page);
    }
};
}
