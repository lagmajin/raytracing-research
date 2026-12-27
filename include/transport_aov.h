#pragma once
#include <cstdlib>
#include <stdexcept>
#include <string_view>

namespace transport {
// Endpoint depth is one for a camera-visible source, two for direct light.
inline unsigned selection() {
    const char* value = std::getenv("RT_TRANSPORT_AOV");
    if (!value || !*value) return 0;
    constexpr std::string_view names[]{"beauty", "visible", "direct", "indirect1", "indirect2plus"};
    for (unsigned i = 0; i < 5; ++i)
        if (names[i] == value) return i;
    throw std::invalid_argument("Unknown RT_TRANSPORT_AOV");
}
inline bool accepts(unsigned pass, unsigned endpoint) {
    return !pass || pass == (endpoint < 4 ? endpoint : 4);
}
}
