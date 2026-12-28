#include "rt.hpp"
#include <cmath>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace rt;

static double number(const char* s) {
    size_t end=0;
    const double v=std::stod(s,&end);
    if(s[end] || !std::isfinite(v)) throw std::invalid_argument("invalid meter value");
    return v;
}

int main(int argc,char** argv) try {
    if(argc!=7) throw std::runtime_error("rt_lux scene.rt X Y Z cd_per_unit indirect_samples");
    const Vec p{number(argv[2]),number(argv[3]),number(argv[4])};
    const double scale=number(argv[5]), samples=number(argv[6]);
    if(scale<=0 || samples<1 || samples>10000000 || samples!=std::floor(samples))
        throw std::runtime_error("expected positive calibration and 1..10000000 samples");
    Scene scene;
    scene.load(argv[1]);
    if(scene.medium.enabled || scene.hasLinks() || scene.lights.empty())
        throw std::runtime_error("meter needs area lights, no volume or linking");
    scene.build();
    Stats stats{};
    const auto count=scene.lights.size();
    std::vector<Vec> direct(count), reflected(count);
    // Equal-area midpoint integration of incoming radiance times projected solid angle.
    constexpr int grid=64;
    for(size_t i=0;i<count;++i) {
        const int id=scene.lights[i];
        const auto& light=scene.primitives[id];
        if(light.shape!=Shape::Quad) throw std::runtime_error("meter requires quad lights");
        const Vec normal=unit(cross(light.u,light.v));
        for(int j=0;j<grid;++j) for(int k=0;k<grid;++k) {
            Vec delta=light.sampleArea((j+.5)/grid,(k+.5)/grid)-p;
            double r2=dot(delta,delta);
            if(delta.y<=0 || r2<=1e-10) continue;
            const double r=std::sqrt(r2);
            Vec wi=delta/r;
            double cosine=dot(normal,-wi);
            if(cosine<=0) continue;
            Hit block;
            if(scene.intersect({p,wi,1e-6,r-1e-5},block,stats,false,true)) continue;
            direct[i]=direct[i]+scene.emissionRadiance(id,-wi)*(wi.y*cosine*light.area()/(grid*grid*r2));
        }
    }
    // Cosine-weighted upward sensor. Direct emitter hits are already integrated.
    // Contributions contains numbered emitters only, excluding uncalibrated sky.
    Options opt;
    opt.maxDepth=10;
    opt.contributions=&reflected;
    Rng rng(42);
    constexpr double circle=3.141592653589793;
    for(int i=0;i<int(samples);++i) {
        const double u=rng.uniform(), phi=2*circle*rng.uniform();
        const Ray ray{p,{std::sqrt(u)*std::cos(phi),std::sqrt(1-u),std::sqrt(u)*std::sin(phi)}};
        Hit first;
        if(!scene.intersect(ray,first,stats) ||
           scene.materials[scene.primitives[first.primitive].material].kind==Kind::Light) continue;
        trace(scene,ray,rng,opt,stats);
    }
    std::cout<<std::setprecision(14);
    auto array=[](Vec v) {
        if(!std::isfinite(v.x)||!std::isfinite(v.y)||!std::isfinite(v.z))
            throw std::runtime_error("non-finite meter result");
        std::cout<<"["<<v.x<<","<<v.y<<","<<v.z<<"]";
    };
    std::cout<<"{\"format\":\"rt-lux-v1\",\"point_m\":";
    array(p);
    std::cout<<",\"cd_per_unit\":"<<scale<<",\"samples\":"<<samples<<",\"lights\":[";
    for(size_t i=0;i<count;++i) {
        if(i) std::cout<<",";
        std::cout<<"{\"direct\":";
        array(direct[i]*scale);
        std::cout<<",\"reflected\":";
        array(reflected[i]*(circle*scale/samples));
        std::cout<<"}";
    }
    std::cout<<"]}\n";
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n";
    return 1;
}
