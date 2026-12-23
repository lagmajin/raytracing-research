#include "rt.hpp"
#include <iostream>
#include <stdexcept>
using namespace rt;
static void check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
int main() {
    try {
        Primitive sphere{Shape::Sphere,0,{0,0,0},{},{},1};
        double t=INFINITY; Vec n;
        check(sphere.intersect({{0,0,3},{0,0,-1}},t,n) && std::abs(t-2)<1e-12,"sphere hit");
        t=INFINITY;
        check(sphere.intersect({{0,0,0},{1,0,0}},t,n) && std::abs(t-1)<1e-12,"inside sphere");
        t=INFINITY;
        check(!sphere.intersect({{2,0,3},{0,0,-1}},t,n),"sphere miss");
        Box b; b.add(Vec{-1,-1,-1}); b.add(Vec{1,1,1});
        check(b.hit({{1,0,3},{0,0,-1}},INFINITY),"parallel grazing box");
        check(!b.hit({{2,0,3},{0,0,-1}},INFINITY),"parallel box miss");
        Primitive quad{Shape::Quad,0,{-1,-1,0},{2,0,0},{0,2,0},0};
        t=INFINITY;
        check(quad.intersect({{0,0,2},{0,0,-1}},t,n) && std::abs(t-2)<1e-12,"quad hit");
        Scene scene; Rng rng(42);
        for(int i=0;i<100;++i) {
            Primitive p=sphere; p.p={rng.uniform()*8-4,rng.uniform()*8-4,rng.uniform()*8-4};
            p.radius=0.1+rng.uniform()*0.5; scene.primitives.push_back(p);
        }
        scene.primitives.push_back(quad); scene.build();
        Scene compressed=scene; compressed.quantize();
        for(int i=0;i<10000;++i) {
            Vec origin{rng.uniform()*12-6,rng.uniform()*12-6,rng.uniform()*12-6};
            Vec dir=unit(Vec{rng.uniform()*2-1,rng.uniform()*2-1,rng.uniform()*2-1});
            Ray ray{origin,dir}; Hit a,c; Stats sa,sc;
            bool ha=scene.intersect(ray,a,sa), hc=scene.intersect(ray,c,sc,true);
            check(ha==hc && (!ha || std::abs(a.t-c.t)<1e-10),"BVH vs brute distance");
            Hit q; Stats sq;
            bool hq=compressed.intersect(ray,q,sq);
            check(hq==hc && (!hq || std::abs(q.t-c.t)<1e-10),"quantized BVH vs brute distance");
            bool aa=scene.intersect(ray,a,sa,false,true), ac=scene.intersect(ray,c,sc,true,true);
            check(aa==ac,"BVH vs brute occlusion");
        }
        check(std::abs(powerHeuristic(3,4)+powerHeuristic(4,3)-1)<1e-15,"MIS partition");
        Scene lightScene;
        lightScene.materials={{Kind::Light,{1,1,1}},{Kind::Light,{9,9,9}}};
        lightScene.primitives={
            {Shape::Quad,0,{-1,2,0},{1,0,0},{0,0,1},0},
            {Shape::Quad,1,{3,2,0},{1,0,0},{0,0,1},0}};
        lightScene.lights={0,1}; lightScene.build();
        for(Vec from:{Vec{0,0,0},Vec{4,1,0}}) {
            for(auto mode:{LightSampling::Uniform,LightSampling::Power,LightSampling::Spatial}) {
                std::vector<double> probs,scratch; Stats st;
                lightScene.lightProbabilities(from,mode,probs);
                check(probs.size()==2 && probs[0]>0 && probs[1]>0 &&
                      std::abs(probs[0]+probs[1]-1)<1e-14,"light probabilities");
                if(mode==LightSampling::Power) check(std::abs(probs[0]-0.1)<1e-14,"power ratio");
                int hits=0;
                for(int k=0;k<20000;++k) {
                    double p=0; int id=lightScene.sampleLight(from,mode,rng.uniform(),p,scratch,st);
                    check(std::abs(p-probs[id])<1e-14,"sample PDF");
                    hits+=id==0;
                }
                check(std::abs(double(hits)/20000-probs[0])<0.02,"light frequencies");
                for(int id=0;id<2;++id) {
                    const auto& light=lightScene.primitives[id];
                    Vec point=light.center(), normal=unit(cross(light.u,light.v)), delta=point-from;
                    double expected=probs[id]*dot(delta,delta)/(light.area()*dot(normal,-unit(delta)));
                    check(std::abs(lightScene.lightPdf(id,from,point,normal,mode)-expected)<1e-12,
                          "MIS light PDF");
                }
            }
        }
        Scene budgetScene;
        budgetScene.materials={{Kind::Diffuse,{1,1,1}},{Kind::Light,{2,2,2}}};
        budgetScene.primitives={
            {Shape::Quad,0,{-2,-2,0},{4,0,0},{0,4,0},0},
            {Shape::Quad,1,{-0.5,0.5,2},{1,0,0},{0,-1,0},0}};
        budgetScene.lights={1}; budgetScene.build();
        Stats budgetStats;
        for(int seed=0;seed<20;++seed) {
            Rng a(seed), b(seed); Stats baseStats;
            Options base, limited; base.maxDepth=limited.maxDepth=2;
            limited.directBudget=10;
            Ray ray{{0,0,1},{0,0,-1}};
            Vec full=trace(budgetScene,ray,a,base,baseStats);
            double before=budgetStats.omittedBound;
            Vec reduced=trace(budgetScene,ray,b,limited,budgetStats);
            double omitted=budgetStats.omittedBound-before;
            check(full.x>=reduced.x-1e-12 && full.x-reduced.x<=omitted+1e-12,
                  "path budget bounds paired difference");
        }
        check(budgetStats.budgetSkipped==20,"budget resets for each path");
        Medium medium; medium.enabled=true; medium.absorption=0.2; medium.scattering=0.3;
        medium.lo={-1,-1,-1}; medium.hi={1,1,1};
        check(std::abs(medium.transmittance({{0,0,3},{0,0,-1}},10)-std::exp(-1))<1e-14,"medium transmittance");
        check(std::abs(medium.transmittance({{0,0,3},{0,0,-1}},3)-std::exp(-0.5))<1e-14,"clipped medium");
        for(double g:{-0.8,0.0,0.8}) {
            double integral=0; int steps=200000;
            for(int i=0;i<steps;++i) integral+=hgPhase(-1+(i+0.5)*2/steps,g)*4*pi/steps;
            check(std::abs(integral-1)<1e-7,"HG normalization");
        }
        std::cout<<"All tests passed\n";
    } catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
}
