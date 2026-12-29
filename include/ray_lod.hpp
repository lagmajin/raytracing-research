#pragma once
#include <iostream>
#include <iomanip>
#include <stdexcept>
#include <string_view>

namespace ray_lod {
// One process owns a scene. Commands select a two-pass batch or an eight-pass
// reference. Action 8 returns candidate metrics and RGB in the same batch.
struct Request {
    unsigned detail=0, ray=0, passes=2;
    static constexpr unsigned resultOffset=(1920*1080*2+32400)*16;
    static constexpr unsigned resultBytes=128*16;
    static constexpr unsigned argsOffset=resultOffset+resultBytes;
    static constexpr unsigned scratchBytes=argsOffset+(1+32400)*16;
    bool save=false, preview=false, compact=false;
    unsigned metric=0, start=0;
    bool prefixReady=false, tilesReady=false;
    void report(const void* mapped) const {
        const auto* v=static_cast<const float*>(mapped);
        double mse=0,mae=0,tail=0,tiles=0;
        for(unsigned i=0;i<128;++i) {
            mse+=v[4*i]; mae+=v[4*i+1]; tail+=v[4*i+2]; tiles+=v[4*i+3];
        }
        constexpr double count=1920*1080*3;
        std::cout<<(metric==7 ? "lod_bound " : "lod_error ")<<std::scientific<<std::setprecision(12)
                 <<mse/count<<" "<<mae/count<<" "<<(metric==7 ? tiles : tail/count)<<"\n";
    }
    bool next() {
        unsigned mode, copy;
        if(!(std::cin>>mode>>copy)) return false;
        // 12 builds the compact queue, 13 consumes it on the very next command.
        if(copy==13 && !compact) throw std::runtime_error("missing LOD queue");
        compact=copy==12 || copy==13;
        if(compact) copy-=2;
        // 6 captures the first two ordinary passes, 7 immediately extends them. 9 also saves the prefix RGB.
        if(mode>6 || copy>11 || (copy==10 && (!prefixReady || mode==0 || mode==6)) ||
           (copy==11 && (!tilesReady || mode!=6)) || (copy==8 && (mode==0 || mode==6)) || ((copy==6 || copy==9) && mode!=0) ||
           (copy==7 && (mode!=6 || !prefixReady)) ||
           (copy>=3 && copy<=5 && ((mode==6)!=(copy==3))))
            throw std::runtime_error("invalid resident LOD command");
        tilesReady=copy==10;
        prefixReady=copy==6 || copy==9;
        start=(copy==7 || copy==11) ? 2u : 0u;
        detail=mode==5 ? 3 : mode<4 ? mode : 0;
        ray=mode==4 || mode==5;
        passes=(mode==6 ? 8 : 2)-start;
        save=copy==1 || copy==8 || copy==9 || copy==10;
        preview=copy==2;
        metric=copy>=10 ? copy-4 : copy==8 ? 3u : prefixReady ? 1u : copy>=3 ? copy-2 : 0;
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
