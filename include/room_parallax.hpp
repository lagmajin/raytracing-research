#pragma once
#include <cmath>
#include <stdexcept>
#include <string>
#include <vector>

// Camera basis, pinhole projection, scene and sample pattern are immutable
// during a room run. Never merge nearly equal translations or snap a new pose.
namespace room_parallax {
using Path = std::vector<float>;
inline Path parse(const std::string& text) {
    Path path;
    size_t start=0;
    for(;;) {
        auto end=text.find(',',start);
        const auto field=text.substr(start,end-start);
        size_t used=0;
        float x=std::stof(field,&used);
        if(used!=field.size() || !std::isfinite(x) || std::abs(x)>16.f)
            throw std::runtime_error("invalid room offset");
        path.push_back(x==0 ? 0.f : x);
        if(end==std::string::npos) return path;
        start=end+1;
    }
}

struct Lookup { unsigned slot; bool fill; };
class Cache {
    float key[2]{};
    bool valid[2]{};
    unsigned victim=0;
public:
    Lookup visit(float x) {
        for(unsigned i=0;i<2;++i) if(valid[i] && key[i]==x) {
            victim=1-i;
            return {i,false};
        }
        const unsigned i=victim;
        key[i]=x;
        valid[i]=true;
        victim=1-i;
        return {i,true};
    }
};
}
