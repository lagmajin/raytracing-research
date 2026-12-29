#pragma once
#include <stdexcept>
#include <string_view>

namespace ray_lod {
inline unsigned parse(std::string_view value) {
    if (value=="off") return 0;
    if (value=="quality") return 1;
    if (value=="balanced") return 2;
    if (value=="fast") return 3;
    throw std::runtime_error("--ray-lod expects off, quality, balanced or fast");
}
}
