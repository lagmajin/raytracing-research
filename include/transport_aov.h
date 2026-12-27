#pragma once
#include <cstdlib>
#include <string>
#include <stdexcept>
#include <string_view>

namespace transport {
// Endpoint depth is one for a camera-visible source, two for direct light.
inline constexpr unsigned all = 5;
inline constexpr unsigned lobes = 6;
inline unsigned selection();
inline unsigned layerCount() {
    const unsigned mode=selection();
    return mode==lobes ? 7 : mode==all ? 4 : 0;
}
inline std::string layerPath(const std::string& base, unsigned index) {
    constexpr const char* names[]{"visible", "direct", "indirect1", "indirect2plus"};
    constexpr const char* components[]{"diffuse","specular","reflection","refraction","sss","coat","visible"};
    return base + "." + (selection()==lobes ? components[index] : names[index]) + ".pfm";
}
inline unsigned selection() {
    const char* value = std::getenv("RT_TRANSPORT_AOV");
    if (!value || !*value) return 0;
    constexpr std::string_view names[]{"beauty", "visible", "direct", "indirect1", "indirect2plus", "all", "lobes"};
    for (unsigned i = 0; i <= lobes; ++i)
        if (names[i] == value) return i;
    throw std::invalid_argument("Unknown RT_TRANSPORT_AOV");
}
inline bool accepts(unsigned pass, unsigned endpoint) {
    return !pass || pass >= all || pass == (endpoint < 4 ? endpoint : 4);
}
}
