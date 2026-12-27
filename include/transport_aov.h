#pragma once
#include <cstdlib>
#include <limits>
#include <string>
#include <stdexcept>
#include <string_view>

namespace transport {
// Endpoint depth is one for a camera-visible source, two for direct light.
inline constexpr unsigned all = 5;
inline constexpr unsigned lobes = 6;
inline constexpr unsigned mix = 7;
inline unsigned selection();
inline unsigned layerCount(std::size_t lights) {
    const unsigned mode=selection();
    if(mode==mix) {
        if(lights>std::numeric_limits<unsigned>::max()/7-2)
            throw std::length_error("Too many light/lobe layers");
        return 7*(unsigned(lights)+2);
    }
    return mode==lobes ? 7 : mode==all ? 4 : 0;
}
inline std::string layerPath(const std::string& base, unsigned index) {
    constexpr const char* names[]{"visible", "direct", "indirect1", "indirect2plus"};
    constexpr const char* components[]{"diffuse","specular","reflection","refraction","sss","coat","visible"};
    if(selection()==mix) {
        unsigned group=index/7;
        std::string source=group==0 ? "environment" : group==1 ? "remainder" : "light"+std::to_string(group-2);
        return base+"."+source+"."+components[index%7]+".pfm";
    }
    return base + "." + (selection()==lobes ? components[index] : names[index]) + ".pfm";
}
inline unsigned selection() {
    const char* value = std::getenv("RT_TRANSPORT_AOV");
    if (!value || !*value) return 0;
    constexpr std::string_view names[]{"beauty", "visible", "direct", "indirect1", "indirect2plus", "all", "lobes", "mix"};
    for (unsigned i = 0; i <= mix; ++i)
        if (names[i] == value) return i;
    throw std::invalid_argument("Unknown RT_TRANSPORT_AOV");
}
inline bool accepts(unsigned pass, unsigned endpoint) {
    return !pass || pass >= all || pass == (endpoint < 4 ? endpoint : 4);
}
}
