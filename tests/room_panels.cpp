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
    std::vector<Vertex> walls;
    auto face=[&](int axis,float plane,float lo,float hi) {
        for(int c:{0,1,3,0,3,2}) {
            Vertex b{};
            b.position[axis]=plane;
            b.position[1]=(c&2)?1.f:0.f;
            b.position[2-axis]=(c&1)?hi:lo;
            walls.push_back(b);
        }
    };
    face(2,1,0,1); face(0,1,0,1); face(2,0,0,1); face(0,0,0,1);
    auto detect=[&]() {
        std::vector<Lamp> test(2);
        for(auto& lamp:test) for(int c=0;c<3;++c) lamp.positionArea[c]=.5f;
        test[1].meta[3]=1;
        auto count=room_panels::openings(walls,test);
        return count==1 && test[0].emission[3]<0 && !test[1].emission[3];
    };
    if(!detect()) return 4;
    for(size_t i=18;i<24;++i) walls[i].position[0]=.000001f;
    if(detect()) return 5; // A seam can leak, even if both triangles moved together.
    walls.resize(18);
    if(detect()) return 6;
    walls.clear();
    face(2,1,-3,-1); face(2,1,1,4);
    for(auto& b:walls) b.position[1]*=2; // window search requires height > 1
    std::vector<Lamp> window(1);
    window[0].positionArea[1]=window[0].positionArea[2]=.5f;
    if(room_panels::openings(walls,window)!=1 || window[0].emission[3]!=2 ||
       window[0].axis[0]!=-1 || window[0].axis[1]!=1) return 7;
    return 0;
}
