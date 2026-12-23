#include "rt.hpp"
#include <iostream>
#include <stdexcept>

using namespace rt;
static void ensure(bool ok,int line) {
    if(!ok) throw std::runtime_error("Embree geometry regression at line "+std::to_string(line));
}
#define check(ok) ensure((ok),__LINE__)
int main() try {
    Scene s;
    s.materials.push_back({Kind::Diffuse,{.5,.5,.5}});
    s.primitives={
        {Shape::Triangle,0,{1,0,0},{1,0,0},{0,1,0}},
        {Shape::Sphere,0,{-1,0,0},{},{},.4},
        {Shape::Quad,0,{0,0,0},{.8,0,0},{.1,1,0}},
        {Shape::Sphere,0,{-1,0,-4},{},{},.9}
    };
    s.build();
    for(bool refine:{false,true}) for(bool robust:{false,true}) {
        s.buildEmbree(refine,robust);
        auto probe=[&](Ray r,int expected) {
            Hit a,b,shadow; Stats st;
            bool hit=s.intersect(r,a,st);
            check(hit==(expected>=0));
            check(s.intersect(r,b,st,true)==hit);
            check(s.intersect(r,shadow,st,false,true)==hit);
            if(!hit) return;
            check(a.primitive==expected && b.primitive==expected);
            check(std::abs(a.t-b.t)<(refine?1e-12:1e-5));
            check(dot(a.n,b.n)>.99999);
        };
        probe({{1.1,.15,2},{0,0,-1}},0);
        probe({{1.8,.8,2},{0,0,-1}},-1);
        probe({{.65,.81,2},{0,0,-1}},2);
        probe({{.2,.1,-2},{0,0,1}},2);
        probe({{-1,0,2},{0,0,-1}},1);
        probe({{-1,0,0},{0,0,1}},1);
        probe({{-1,0,2},{0,0,-1},3,7},3);
        probe({{-1,0,2},{0,0,-1},1e-6,1.5},-1);
        probe({{4,0,2},{0,0,-1}},-1);
    }
    s.build();
    check(!s.embree);
    std::cout<<"Embree closest/occluded, geometry IDs and normals passed\n";
}
catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
