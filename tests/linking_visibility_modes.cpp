// Compare linked shadow visibility across the renderer's CPU acceleration
// layouts, including coincident geometry, skipped spheres, and alpha.
#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

using namespace rt;

static Primitive face(int material,double z) {
    Primitive p{}; p.shape=Shape::Quad; p.material=material;
    p.p={-1,-1,z}; p.u={2,0,0}; p.v={0,2,0}; return p;
}
static Primitive ball(int material,Vec center,double radius) {
    Primitive p{}; p.shape=Shape::Sphere; p.material=material; p.p=center; p.radius=radius; return p;
}
static Scene fixture(bool spheres,bool alpha) {
    Scene s;
    Material opaque{}; opaque.kind=Kind::Diffuse; opaque.color={.8,.8,.8};
    Material lamp{}; lamp.kind=Kind::Light; lamp.color={1,1,1};
    Material transparent=opaque,solid=opaque;
    // At UV (0.5,0.5), the opacity lookup is exactly texel 0 or 1.
    transparent.uvScale={.001,.001}; transparent.uvOffset={.2495,.4995};
    solid.uvScale={.001,.001}; solid.uvOffset={.7495,.4995};
    s.materials={opaque,lamp,transparent,solid};
    s.primitives.push_back(face(1,20)); s.lights={0};
    if(spheres) {
        s.primitives.push_back(ball(0,{0,0,3},.6));
        s.primitives.push_back(ball(0,{0,0,6},.6));
    } else {
        s.primitives.push_back(face(alpha?2:0,4));
        s.primitives.push_back(face(alpha?3:0,4));
    }
    // More off-axis spheres create internal BVH nodes and sphere packets.
    for(int i=0;i<48;++i) s.primitives.push_back(ball(0,{10.+(i%8),double(i/8),5},.25));
    s.lightLinkBits.assign(s.primitives.size(),0); s.lightLinkBits[0]=1;
    s.lightLinkMasks.assign(s.primitives.size(),~uint64_t(0));
    s.shadowLinkMasks.assign(s.primitives.size(),~uint64_t(0));
    s.shadowLinkMasks[1]&=~uint64_t(1); // excluded coincident/front object
    if(alpha) { s.opacityWidth=2; s.opacityHeight=1; s.opacityPixels={0.f,1.f}; }
    return s;
}

static void configure(Scene& s,int mode) {
    if(mode==1) {
        // Mirrors --single8: singleton leaves, compact wide nodes.
        s.bvhBuild.leafSize=1; s.bvhBuild.cacheGeometry=true; s.bvhBuild.packCost=0;
        s.eight=s.avx=s.compact=s.sah=s.adaptive=s.reciprocal=s.maskChildren=s.cacheFaces=s.single8=true;
    } else if(mode==2) {
        // --avx2 --compact8 --sphere4 full 2
        s.eight=s.avx=s.compact=true; s.sphereMode=2; s.minLanes=2;
    } else if(mode==3) {
        s.sah=true; s.binaryNear=true;
    }
    s.build();
    if(mode==3) s.quantize();
}

static bool query(const Scene& s,const Ray& r,bool brute=false) {
    Stats stats; return s.linkedOccluded(r,0,stats,brute);
}

static void check(bool ok,const std::string& reason) {
    if(!ok) throw std::runtime_error(reason);
}

int main() try {
    std::mt19937_64 rng(87191);
    std::uniform_real_distribution<double> uv(-1.6,1.6);
    std::vector<Ray> rays;
    rays.push_back({{0,0,0},{.0001,.0002,1},1e-6,10});
    for(int i=0;i<10000;++i) {
        // Nonzero direction components also exercise the vector BVH path.
        const double x=uv(rng),y=uv(rng);
        rays.push_back({{0,0,0},{x/6,y/6,1},1e-6,10});
    }
    for(bool spheres:{false,true}) for(bool alpha:{false,true}) {
        if(spheres && alpha) continue; // sphere opacity is not mapped
        Scene original=fixture(spheres,alpha);
        // Coincident excluded face must not hide the allowed face; likewise
        // the excluded front sphere must not hide the allowed rear sphere.
        std::vector<bool> expected;
        for(const Ray& r:rays) expected.push_back(query(original,r,true));
        check(expected[0],"allowed blocker behind/at excluded blocker was skipped");
        for(int mode=0;mode<4;++mode) {
            Scene s=original; configure(s,mode);
            for(size_t i=0;i<rays.size();++i)
                if(query(s,rays[i])!=expected[i])
                    throw std::runtime_error("linked visibility differs from brute force mode="+std::to_string(mode)+" ray="+std::to_string(i));
            if(alpha) {
                s.shadowLinkMasks[1]|=uint64_t(1); // allowed, but alpha-transparent
                check(query(s,rays[0]),"alpha-transparent hit hid a coincident opaque hit");
            }
            // Reject the opaque blocker; an excluded or transparent first
            // object must not occlude the center ray.
            s.shadowLinkMasks[2]&=~uint64_t(1);
            check(!query(s,rays[0]),"excluded blocker was still opaque");
        }
    }
    std::cout<<"linked shadow BVH/brute match for coincident, rear-sphere and alpha cases\n";
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
