#pragma once
#include <iostream>
#include <stdexcept>
#include <string_view>

namespace ray_lod {
// One process owns a scene. Commands select a two-pass batch or an eight-pass
// reference. Only the first observation and final beauty need RGB readback.
struct Request {
    unsigned detail=0, ray=0, passes=2;
    bool save=false;
    bool next() {
        unsigned mode, copy;
        if(!(std::cin>>mode>>copy)) return false;
        if(mode>6 || copy>1) throw std::runtime_error("invalid resident LOD command");
        detail=mode==5 ? 3 : mode<4 ? mode : 0;
        ray=mode==4 || mode==5;
        passes=mode==6 ? 8 : 2;
        save=copy!=0;
        return true;
    }
    void done(double ms) const {
        std::cout<<"lod_ms="<<std::fixed<<ms<<std::endl;
    }
};
inline unsigned parse(std::string_view value) {
    if (value=="off") return 0;
    if (value=="quality") return 1;
    if (value=="balanced") return 2;
    if (value=="fast") return 3;
    throw std::runtime_error("--ray-lod expects off, quality, balanced or fast");
}
}
