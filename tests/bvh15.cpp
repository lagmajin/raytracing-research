#include "rt.hpp"
#include <random>
#include <iostream>
#include <stdexcept>
using namespace rt;
int main() try {
    Scene s;
    for(int j=0;j<9;++j) for(int i=0;i<11;++i)
        s.primitives.push_back({Shape::Sphere,0,{double(i),double(j),0},{},{},.25});
    s.primitives.push_back({Shape::Quad,0,{-1,-1,-1},{12,0,0},{0,10,0}});
    // Identical centroids, zero-area triangles and a very unbalanced tail.
    for(int i=0;i<40;++i) {
        s.primitives.push_back({Shape::Triangle,0,{2,2,1},{1,0,0},{2,0,0}});
        s.primitives.push_back({Shape::Sphere,0,{std::ldexp(1.,i+5),0,0},{},{},.5});
    }
    std::mt19937 rng(355);
    std::uniform_real_distribution<double> u(-1,1);
    std::vector<Ray> rays;
    for(int i=0;i<5000;++i) {
        Vec o{5+6*u(rng),4+5*u(rng),2};
        Vec d{u(rng),u(rng),-1};
        if(i%3==0) d.x=-0.;
        rays.push_back({o,d,1e-6,i%2 ? 2.1 : 10.});
    }
    for(double x:{-.25,0.,.25,std::nextafter(.25,0.),std::nextafter(.25,1.),10.25})
        for(double z:{0.,.25,2.}) {
            rays.push_back({{x,0,z},{0,0,-1},0.,2.});
            rays.push_back({{x,0,z},{1e-30,1e-30,-1},1e-8,2.});
        }
    rays.push_back({{.25,0,0},{0,1,0},0.,0.});
    rays.push_back({{0,0,0},{0,0,0},0.,1.});
    rays.push_back({{0,0,0},{1,0,0},0.,.25});
    if(Scene::hasAvx2()) {
        // Grazing a nondegenerate box at (1,49,1). Without outward padding
        // y exits one representable value before x enters.
        Small8 grazing{};
        grazing.count=1;
        grazing.lo[0][0]=1; grazing.hi[0][0]=2;
        grazing.lo[1][0]=0; grazing.hi[1][0]=49;
        grazing.lo[2][0]=0; grazing.hi[2][0]=2;
        Ray corner{{0,0,0},{1,49,1},1e-6,2};
        Vec scale{1.,1./49.,1.};
        double exact[8],padded[8];
        if(!(49.*scale.y<1.) || mask8Avx(grazing,corner,2,exact)!=1 ||
           mask8Inv(grazing,corner,scale,2,padded)!=1 || padded[0]>1.)
            throw std::runtime_error("grazing reciprocal regression");
        // Boxes at exact and adjacent end distances. Check containment
        // independently of tree shape and even when no primitive is hit.
        std::mt19937 gen(352);
        int hits=0;
        for(int round=0;round<30000;round++) {
            Small8 node{}; node.count=8;
            Ray r{{u(gen),u(gen),u(gen)},{u(gen),u(gen),u(gen)}};
            if(!r.d.x || !r.d.y || !r.d.z) continue;
            Vec inv{1/r.d.x,1/r.d.y,1/r.d.z};
            double t=std::ldexp(1.+std::abs(u(gen)),int(gen()%61)-30);
            r.lo=t*.5; r.hi=t;
            for(int a=0;a<3;a++) for(int j=0;j<8;j++) {
                float v=float(r.o[a]+r.d[a]*t);
                node.lo[a][j]=(j&(1<<a)) ? v : std::nextafter(v,-INFINITY);
                node.hi[a][j]=(j&(1<<a)) ? std::nextafter(v,INFINITY) : v;
            }
            double ref[8],near[8];
            auto base=mask8Avx(node,r,t,ref);
            auto fast=mask8Inv(node,r,inv,t,near);
            if(base & ~fast) throw std::runtime_error("reciprocal lost box");
            for(int j=0;j<8;j++) if(base&(1u<<j)) {
                ++hits;
                if(near[j]>ref[j]) throw std::runtime_error("reciprocal not conservative");
            }
        }
        if(hits<1000) throw std::runtime_error("missing boundary cases");
    }
    std::vector<Node8> before;
    for(bool sah:{false,true}) for(int mode=0;mode<22;mode++) {
        s.nearestOnly=mode>=18;
        s.reciprocal=(mode==11 || mode==14 || mode==15);
        s.cacheFaces=mode%2==1;
        s.sphereMode=mode>=14 ? 1+(mode%2) : 0;
        s.minLanes=mode>=16 ? 4 : 2;
        s.sah=sah; s.wide=mode==1 || mode==2; s.simd=mode==2;
        s.eight=mode>=4; s.avx=mode>=6; s.nearFirst=mode==5 || mode==7 || mode==10;
        s.inlineLeaves=mode==8; s.compact=mode>=9; s.adaptive=mode>=11;
        if(mode==12) s.avx=false;
        if(mode==13) s.compact=false;
        if(mode==18) { s.adaptive=false; s.compact=false; }
        if(mode==19) { s.adaptive=false; s.avx=false; }
        if(mode==20) s.adaptive=false;
        if(mode==21) { s.adaptive=false; s.inlineLeaves=true; }
        s.build();
        if((s.compact || s.inlineLeaves) && !s.nodes.empty()) throw std::runtime_error("retained binary tree");
        if(s.compact && !s.packed.empty()) throw std::runtime_error("retained wide tree");
        if(mode==8) before=s.packed;
        if(s.compact) {
            if(before.size()!=s.compactNodes.size()) throw std::runtime_error("packed size");
            for(size_t i=0;i<before.size();++i) {
                const auto& old=before[i];
                const auto& now=s.compactNodes[i];
                if(old.count!=now.count) throw std::runtime_error("child count");
                for(int j=0;j<old.count;j++) {
                    if(old.child[j]!=now.child[j]) throw std::runtime_error("child index");
                    for(int a=0;a<3;a++) {
                        if(!(now.lo[a][j]<=old.lo[a][j] && now.hi[a][j]>=old.hi[a][j]))
                            throw std::runtime_error("inward rounding");
                    }
                }
            }
        }
        if(mode==3) s.quantize();
        Stats st;
        for(const auto& r:rays) {
            Hit ref,h;
            bool found=s.intersect(r,ref,st,true);
            if(found!=s.intersect(r,h,st) || (found && (ref.primitive!=h.primitive || ref.t!=h.t)))
                { std::cerr<<(&r-rays.data())<<" "<<ref.primitive<<" "<<h.primitive<<"\n"; throw std::runtime_error("nearest mismatch"); }
            if(found!=s.intersect(r,h,st,false,true))
                throw std::runtime_error("shadow mismatch");
        }
        if(s.sphereMode && s.avx && s.minLanes==2 && !st.spherePackets) throw std::runtime_error("unused sphere packets");
    }
    if(Scene::hasAvx2()) {
        Scene four;
        four.primitives.assign(s.primitives.begin(),s.primitives.begin()+4);
        four.eight=four.compact=four.avx=true;
        four.sphereMode=2; four.minLanes=4; four.build();
        Stats st;
        for(const auto& r:rays) {
            Hit ref,h;
            bool found=four.intersect(r,ref,st,true);
            if(found!=four.intersect(r,h,st) || (found && (ref.primitive!=h.primitive || ref.t!=h.t)))
                throw std::runtime_error("four-lane mismatch");
        }
        if(!st.spherePackets) throw std::runtime_error("missing four-lane coverage");
    }
    // Check the tiled representation against the original compact bounds.
    s.tileBvh=false; s.compact=s.eight=s.sah=true; s.inlineLeaves=true;
    s.build();
    auto original=s.compactNodes;
    s.tileBvh=true; s.build();
    if(!s.compactNodes.empty() || original.size()!=s.tiledNodes.size())
        throw std::runtime_error("tile allocation mismatch");
    for(size_t i=0;i<original.size();i++) {
        const auto& a=original[i]; const auto& b=s.tiledNodes[i];
        if(a.count!=b.count) throw std::runtime_error("tile count mismatch");
        for(int j=0;j<a.count;j++) {
            if(a.child[j]!=b.child[j]) throw std::runtime_error("tile child mismatch");
            for(int axis=0;axis<3;axis++)
                if(a.lo[axis][j]!=*boundLo(b,axis,j) || a.hi[axis][j]!=*boundHi(b,axis,j))
                    throw std::runtime_error("tile bounds mismatch");
        }
    }
    for(int mode=0;mode<8;mode++) {
        s.avx=(mode&1)!=0; s.reciprocal=s.avx && (mode&2)!=0;
        s.adaptive=(mode&4)!=0; s.nearestOnly=false; s.sphereMode=s.avx ? 2 : 0;
        s.minLanes=2; s.build();
        Stats st;
        for(const auto& r:rays) {
            Hit ref,h,shadow;
            bool found=s.intersect(r,ref,st,true);
            if(found!=s.intersect(r,h,st) || (found && (ref.primitive!=h.primitive || ref.t!=h.t)) ||
               found!=s.intersect(r,shadow,st,false,true))
                throw std::runtime_error("tile intersection mismatch");
        }
    }
    s.tileBvh=false;
    // Separate closest-hit and any-hit work on the same fixed ray list.
    s.sah=s.eight=s.avx=s.compact=true;
    s.inlineLeaves=false; s.nearFirst=false; s.sphereMode=0;
    s.build();
    for(int mode=0;mode<3;mode++) {
        s.adaptive=mode==1; s.nearestOnly=mode==2;
        for(bool any:{false,true}) {
            Stats work;
            for(const auto& r:rays) {
                Hit ref,h;
                Stats referenceStats;
                bool found=s.intersect(r,ref,referenceStats,true);
                Stats actual;
                bool got=s.intersect(r,h,actual,false,any);
                if(found!=got || (found && !any && (ref.primitive!=h.primitive || ref.t!=h.t)))
                    throw std::runtime_error("ordering mismatch");
                // Brute-force counters are excluded from the traversal totals.
                work.boxTests+=actual.boxTests;
                work.primitiveTests+=actual.primitiveTests;
            }
            std::cout<<"ordering "<<mode<<" any "<<any<<" boxes "<<work.boxTests
                     <<" primitives "<<work.primitiveTests<<"\n";
        }
    }
    std::cout<<rays.size()<<" rays, 44 variants, SIMD "<<s.hasSimd()<<"\n";
}
catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
