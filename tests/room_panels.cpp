#include "../tools/room_panels.hpp"
#include <limits>
struct Vertex { float position[3]; };
struct Lamp {
    float positionArea[4]{}, normal[4]{}, emission[4]{}, axis[4]{};
    uint32_t meta[4]{};
};

int main() {
    std::vector<Vertex> v={{{1,0,0}},{{1,0,1}},{{1,1,1}},{{1,0,0}},{{1,1,1}},{{1,1,0}}};
    room_panels::Panel panel{};
    if(!room_panels::candidate(v.data(),panel)) return 1;
    std::vector<Lamp> lamps(3);
    for(auto& l:lamps) { l.positionArea[0]=.75f; l.positionArea[1]=l.positionArea[2]=.5f; }
    lamps[1].meta[3]=1;
    lamps[2].positionArea[0]=2;
    if(room_panels::select(v,lamps,2.f)!=1 || lamps[0].normal[3]!=1 ||
       lamps[0].emission[3]<=0 || lamps[1].emission[3] || lamps[2].emission[3]) return 2;
    auto reject=[&](int i, Vertex replacement) {
        auto other=v; other[i]=replacement;
        return !room_panels::candidate(other.data(),panel);
    };
    if(!reject(5,v[1]) || !reject(4,{{1.000001f,1,1}}) ||
       !reject(4,{{1,1,.9f}}) || !reject(3,v[1]) ||
       !reject(0,{{std::numeric_limits<float>::quiet_NaN(),0,0}})) return 3;
    return 0;
}
