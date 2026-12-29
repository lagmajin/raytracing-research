#pragma once
#include "rt.hpp"

namespace rt {
// Approximate visibility only. Never use a hash collision as a match.
// A tile has a single writer and is discarded before the next task.
struct VisibilityTile {
    struct Key {
        std::array<int,6> cell;
        int level, light, receiver;
        bool operator==(const Key& b) const {
            return level==b.level && light==b.light && receiver==b.receiver && cell==b.cell;
        }
    };
    struct Entry { Key key; unsigned epoch=0; bool visible=false; };
    std::array<Entry,1024> slots{};
    unsigned epoch=0;
    int bits=0;
    bool audit=false;

    void reset() {
        if(++epoch==0) { slots={}; epoch=1; }
    }

    template<class Cast>
    bool query(Vec a,Vec b,double length,double cosine,int light,int receiver,Stats& stats,Cast cast) {
        // Restrict the angular displacement at either endpoint. Refine one
        // octave for grazing incidence, where silhouette errors are frequent.
        int level=std::ilogb(length)-bits-(cosine<.25);
        double scale=std::ldexp(1.,-level);
        Key key{{},level,light,receiver};
        uint32_t hash=uint32_t(light)*16777619u+uint32_t(receiver);
        for(int i=0;i<6;++i) {
            double coord=(i<3 ? a[i] : b[i-3])*scale;
            if(!(std::abs(coord)<2147483647.)) return cast();
            key.cell[i]=int(std::floor(coord));
            hash=(hash^uint32_t(key.cell[i]))*16777619u;
        }
        auto& e=slots[(hash^(hash>>16))&1023u];
        if(e.epoch==epoch && e.key==key) {
            ++stats.tileReuse;
            if(audit && cast()!=e.visible) {
                if(e.visible) ++stats.tileLeak;
                else ++stats.tileDark;
            }
            return e.visible;
        }
        bool value=cast();
        e={key,epoch,value};
        return value;
    }
};
}
