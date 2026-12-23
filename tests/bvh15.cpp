#include "rt.hpp"
#include <random>
#include <iostream>
#include <stdexcept>
using namespace rt;
int main() {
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
    std::vector<Node8> before;
    for(bool sah:{false,true}) for(int mode=0;mode<14;mode++) {
        s.sah=sah; s.wide=mode==1 || mode==2; s.simd=mode==2;
        s.eight=mode>=4; s.avx=mode>=6; s.nearFirst=mode==5 || mode==7 || mode==10;
        s.inlineLeaves=mode==8; s.compact=mode>=9; s.adaptive=mode>=11;
        if(mode==12) s.avx=false;
        if(mode==13) s.compact=false;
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
                throw std::runtime_error("nearest mismatch");
            if(found!=s.intersect(r,h,st,false,true))
                throw std::runtime_error("shadow mismatch");
        }
    }
    std::cout<<rays.size()<<" rays, 28 variants, SIMD "<<s.hasSimd()<<"\n";
}
