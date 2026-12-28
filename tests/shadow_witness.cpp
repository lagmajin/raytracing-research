// clang++ -std=c++17 -O2 tests/shadow_witness.cpp -o shadow_witness
#include <algorithm>
#include <cmath>
using uint = unsigned;
struct float3 {
    float x,y,z;
    float3(float x,float y,float z):x(x),y(y),z(z) {}
    float3 operator-(float3 v) const { return {x-v.x,y-v.y,z-v.z}; }
    float3 operator/(float f) const { return {x/f,y/f,z/f}; }
};
float dot(float3 a,float3 b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
float3 cross(float3 a,float3 b) {
    return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};
}
float3 operator+(float3 a,float3 b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
float3 operator*(float s,float3 a) { return {s*a.x,s*a.y,s*a.z}; }
float length(float3 v) { return std::sqrt(dot(v,v)); }
using std::max;
using std::min;
#define RT_SCREEN_DEPTH
float ranges[9]{};
float screenDepth(uint i,uint) { return ranges[i]; }
#include "../include/shadow_witness.inc"

int main() {
    // Odd dimensions, singleton axes, partial tiles and first-pass seeding.
    for(uint w : {1u,2u,107u}) for(uint h : {1u,2u,83u})
        for(uint pass=0; pass<16; ++pass)
            for(uint y=0; y<h; ++y) for(uint x=0; x<w; ++x) {
                uint src=witnessSource(x,y,w,h,pass);
                if(!pass && (!witnessWriter(x,y,pass) || src!=~0u)) return 6;
                if(src==~0u) continue;
                if(src>=w*h || witnessWriter(src%w,src/w,pass)) return 7;
                if(std::abs(int(src%w)-int(x))+std::abs(int(src/w)-int(y))>1) return 8;
            }
    float3 a(0,0,1), u(1,0,0), v(0,1,0), d(0,0,1);
    // Projection uses horizontal FOV. The image origin is top left.
    auto project=[&](float3 delta) { return priorPixel(delta,d,u,v,1.f,8,4); };
    if(project({0,0,1})!=20 || project({-.5f,.25f,1})!=10) return 9;
    if(project({0,0,-1})!=~0u || project({0,0,0})!=~0u) return 10;
    if(project({1,0,1})!=~0u || project({0,-.5f,1})!=~0u) return 11;
    if(project({-1,.5f,1})!=0 || project({NAN,0,1})!=~0u) return 12;
    // A nearby depth in the tile alone must not shorten traversal.
    ranges[0]=1.09f;
    if(reflectionLimit(a,d,d,u,v,1,3,3,true)<1e29f) return 13;
    ranges[4]=1.09f;
    float bound=reflectionLimit(a,d,d,u,v,1,3,3,true);
    if(!(bound>0.1f && bound<0.102f)) return 14;
    if(reflectionLimit({2,0,1},d,d,u,v,1,3,3,true)<1e29f) return 15;
    if(reflectionLimit(a,d,d,u,v,1,1,1,false)!=bound) return 16;
    if(shadowCell(d,1,1)!=0 || shadowCell(u,4,9)>=9 || mapDepth(1)>=mapDepth(2)) return 17;
    auto hit=[&](float x,float y,float length) {
        return blocksSegment({x,y,0},d,length,a,u,v);
    };
    if(!hit(.25f,.25f,2) || !blocksSegment({.25f,.25f,0},d,2,a,v,u)) return 1;
    if(hit(.25f,.25f,1) || hit(.25f,.25f,.5f) || hit(.25f,.25f,1.00001f)) return 2;
    if(hit(.7f,.7f,2) || hit(.5f,.5f,2) || hit(.001f,.1f,2)) return 3;
    if(blocksSegment({0,0,0},u,2,a,u,v) || blocksSegment({0,0,0},d,2,a,u,u)) return 4;
    if(blocksSegment({.25f,.25f,2},d,2,a,u,v)) return 5;
}
