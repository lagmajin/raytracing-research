#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../include/room_connections.hpp"
#include <cassert>

int main() {
    using namespace room_connections;
    Vec vertices[]={{-1,-1,0},{1,-1,0},{-1,1,0},{1,-1,0},{1,1,0},{-1,1,0}};
    Rect panel{};
    assert(rect(vertices,panel));
    vertices[4].z=.000001;
    Rect invalid{};
    assert(!rect(vertices,invalid));
    Range lamp{{-.1,-.1,-1.1},{.1,.1,-.9}};
    Range r{{-.1,-.1,.9},{.1,.1,1.1}};
    assert(blocked(r,lamp,panel) && blocked(lamp,r,panel));
    r.hi[0]=2.1;
    assert(!blocked(r,lamp,panel));
    r.lo[2]=0;
    assert(!blocked(r,lamp,panel));
    std::vector<Rect> walls={{2,-2,{-1,-1},{1,1}},{2,0,{-1,-1},{1,1}},
                             {0,-1,{-1,-2},{1,0}},{0,1,{-1,-2},{1,0}}};
    Range tube{};
    assert(enclosure(walls,lamp,tube));
    Range below{{3,-2,-1.1},{4,-1.9,-.9}};
    assert(outside(below,lamp,tube));
    below.lo[0]=1.8;
    assert(!outside(below,lamp,tube));
    below.lo[0]=-4;
    below.hi[0]=-3;
    assert(outside(below,lamp,tube));
    below.hi[1]=0;
    assert(!outside(below,lamp,tube));
    // Changing a single joined edge disables the tube proof.
    walls.back().hi[1]-=.00001;
    assert(!enclosure(walls,lamp,tube));
    walls.pop_back();
    assert(!enclosure(walls,lamp,tube));

    Scene s;
    Primitive light{},wall{},surface{};
    light.shape=wall.shape=surface.shape=Shape::Quad;
    light.p={-.1,-.1,-1}; light.u={.2,0,0}; light.v={0,.2,0};
    surface=light; surface.p.z=1;
    wall.p={-1,-1,0}; wall.u={2,0,0}; wall.v={0,2,0};
    s.primitives={light,wall,surface};
    std::vector<float> records;
    const auto mask=build(s,{0},&records);
    assert(records.size()==12 && records[0]<-.1 && records[3]>.1);
    assert(mask[0]==0 && mask[1]==0 && mask[2]==1);
    s.primitives[2].p.x=3;
    assert(build(s,{0})[2]==0);
    s.envColor={1,0,0};
    try {build(s,{0}); return 1;} catch(const std::runtime_error&) {}
}
