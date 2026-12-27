#pragma once
#include <cstdlib>
#include <string>
#include <stdexcept>
#include <string_view>

namespace transport {
// Endpoint depth is one for a camera-visible source, two for direct light.
inline constexpr unsigned all = 5;
inline std::string layerPath(const std::string& base, unsigned index) {
    constexpr const char* names[]{"visible", "direct", "indirect1", "indirect2plus"};
    return base + "." + names[index] + ".pfm";
}
inline unsigned selection() {
    const char* value = std::getenv("RT_TRANSPORT_AOV");
    if (!value || !*value) return 0;
    constexpr std::string_view names[]{"beauty", "visible", "direct", "indirect1", "indirect2plus", "all"};
    for (unsigned i = 0; i <= all; ++i)
        if (names[i] == value) return i;
    throw std::invalid_argument("Unknown RT_TRANSPORT_AOV");
}
inline bool accepts(unsigned pass, unsigned endpoint) {
    return !pass || pass == all || pass == (endpoint < 4 ? endpoint : 4);
}
}
