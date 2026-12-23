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
        for(unsigned width:{4u,8u}) for(bool coherent:{false,true}) for(bool shadow:{false,true}) {
            std::vector<Ray> rays;
            for(int i=0;i<13;i++) {
                rays.push_back({{-.87+.21*i,.12,2},{0,0,-1},1e-6,i==3?0.5:7.});
            }
            std::vector<Hit> scalar(rays.size()),packed(rays.size()+1);
            packed.back().primitive=4321;
            Stats stats;
            s.queryBatch(rays.data(),scalar.data(),rays.size(),1,false,shadow,stats);
            s.queryBatch(rays.data(),packed.data(),rays.size(),width,coherent,shadow,stats);
            check(packed.back().primitive==4321);
            for(size_t i=0;i<rays.size();++i) {
                check(scalar[i].primitive==packed[i].primitive);
                if(!shadow && scalar[i].primitive>=0) {
                    check(std::abs(scalar[i].t-packed[i].t)<1e-5);
                    check(dot(scalar[i].n,packed[i].n)>.99999);
                }
            }
        }
    }
    s.build();
    check(!s.embree);
    Scene plane;
    plane.materials={{Kind::Light,{1,1,1}}, {Kind::Diffuse,{.5,.5,.5}}};
    plane.primitives={{Shape::Quad,0,{0,1,0},{1,0,0},{0,0,1}},
                      {Shape::Quad,0,{1,1,0},{1,0,0},{0,0,1}},
                      {Shape::Sphere,1,{1.5,.5,.5},{},{},.2}};
    plane.lights={0,1};
    plane.build();
    plane.buildEmbree(false,false,EmitterPolicy::Plane);
    Ray front{{.5,0,.5},{0,1,0},1e-6,1.1};
    Hit h; Stats stats;
    // Generic occlusion and camera rays must still see the light.
    check(plane.intersect(front,h,stats,false,true));
    check(plane.intersect(front,h,stats) && h.primitive==0);
    front.hi=1-2e-5;
    check(!plane.occludedToEmitter(front,h,stats));
    front.o.x=1.5;
    check(plane.occludedToEmitter(front,h,stats));
    for(bool tilt:{false,true}) {
        Scene invalid=plane;
        if(tilt) invalid.primitives[1].u.y=1e-12;
        else invalid.primitives[1].p.y=1.000000001;
        invalid.build();
        bool rejected=false;
        try { invalid.buildEmbree(false,false,EmitterPolicy::Plane); }
        catch(const std::runtime_error&) { rejected=true; }
        check(rejected);
    }
    // A grazing indirect ray from the 100,352-triangle floor: the sphere
    // is closer than the wall, but a rounded query may only find the wall.
    Scene tangent;
    tangent.materials.push_back({Kind::Diffuse,{.5,.5,.5}});
    tangent.primitives={{Shape::Quad,0,{-3.8,0,3.8},{0,0,-7.6},{0,3.4,0}},
                        {Shape::Sphere,0,{-2.36,.29,2.36},{},{},.29}};
    Ray graze{{.674584620670031,.033851890138775528,3.787463403348741},
               {-.93580149084191566,.05193573990115713,-.34868072596426608},1e-6,INFINITY};
    tangent.build();
    check(tangent.intersect(graze,h,stats,true) && h.primitive==1);
    for(bool hybrid:{true,false}) {
        tangent.buildEmbree(true,false,EmitterPolicy::All,hybrid,hybrid?0:1e-6);
        for(unsigned width:{1u,4u,8u}) {
            tangent.queryBatch(&graze,&h,1,width,true,false,stats);
            check(h.primitive==1);
            Ray outside{{-2.36,.29+.2900005,3},{0,0,-1},1e-6,1.2};
            tangent.queryBatch(&outside,&h,1,width,false,true,stats);
            check(h.primitive==-1);
            tangent.queryBatch(&outside,&h,1,width,false,false,stats);
            check(h.primitive==-1);
            Ray center{{-2.36,.29,3},{0,0,-1},1e-6,1.2};
            tangent.queryBatch(&center,&h,1,width,false,true,stats);
            check(h.primitive>=0);
        }
    }
    std::cout<<"Embree closest/occluded, geometry IDs and normals passed\n";
}
catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
