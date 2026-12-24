// Directly visible emission guide for surface-only OIDN experiments.
// Usage: oidn_emission scene.rt spp seed emission.raw
// Output is top-to-bottom, interleaved little-endian RGB float32 without a
// header. Samples use the same camera-sobol jitter as rt_render. Only a
// front-facing first-hit light contributes. Reflections, refractions and
// indirect illumination are deliberately excluded.
#include "rt.hpp"
#include "camera2d.h"
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>

static void writeFloatLE(std::ostream& out,float value) {
    uint32_t bits;
    static_assert(sizeof(bits)==sizeof(value), "requires 32-bit float");
    std::memcpy(&bits,&value,sizeof(bits));
    const unsigned char bytes[4]={static_cast<unsigned char>(bits),
        static_cast<unsigned char>(bits>>8),static_cast<unsigned char>(bits>>16),
        static_cast<unsigned char>(bits>>24)};
    out.write(reinterpret_cast<const char*>(bytes),4);
}

int main(int argc,char** argv) {
    if(argc!=5) {
        std::cerr<<"usage: oidn_emission scene.rt spp seed emission.raw\n";
        return 2;
    }
    try {
        const int spp=std::stoi(argv[2]);
        const uint64_t seed=std::stoull(argv[3]);
        if(spp<1 || spp>8388608) throw std::runtime_error("spp must be in 1..8388608");
        rt::Scene scene;
        scene.load(argv[1]);
        if(scene.medium.enabled) throw std::runtime_error("emission guide requires a surface-only scene");
        scene.build();
        std::ofstream out(argv[4],std::ios::binary);
        if(!out) throw std::runtime_error("cannot open emission output");
        rt::Stats stats;
        for(int y=0;y<scene.height;++y) for(int x=0;x<scene.width;++x) {
            const uint32_t pixel=uint32_t(y)*uint32_t(scene.width)+uint32_t(x);
            const uint32_t key=camera2d::cameraHash(pixel^camera2d::cameraHash(uint32_t(seed)));
            rt::Vec sum{};
            for(int k=0;k<spp;++k) {
                const double dx=(camera2d::cameraSobol(uint32_t(k),0,key)+.5)/8388608.;
                const double dy=(camera2d::cameraSobol(uint32_t(k),1,key)+.5)/8388608.;
                const rt::Ray ray=rt::cameraRay(scene,x+dx,y+dy);
                rt::Hit hit;
                if(!scene.intersect(ray,hit,stats)) continue;
                const auto& material=scene.materials[scene.primitives[hit.primitive].material];
                if(material.kind==rt::Kind::Light && rt::dot(hit.n,-ray.d)>0)
                    sum=sum+material.color;
            }
            const rt::Vec value=sum/double(spp);
            writeFloatLE(out,float(value.x));
            writeFloatLE(out,float(value.y));
            writeFloatLE(out,float(value.z));
        }
        if(!out) throw std::runtime_error("cannot write emission output");
        std::cout<<scene.width<<" "<<scene.height<<"\n";
    } catch(const std::exception& e) {
        std::cerr<<e.what()<<"\n";
        return 1;
    }
}
