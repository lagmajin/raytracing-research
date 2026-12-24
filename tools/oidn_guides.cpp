// Standalone first-hit guides for OIDN experiments.
// Usage: oidn_guides scene.rt albedo.raw normal.raw
// Files contain top-to-bottom RGB float32 triples in little-endian order.
// Each pixel averages an 8x8 stratified grid with deterministic jitter. Misses
// and emitters have zero albedo. Normals face the camera and are averaged in
// world space without renormalizing, retaining partial coverage at edges.
// These are first-surface guides. They do not describe reflected or refracted
// surfaces, and material color is only a proxy for diffuse albedo on non-diffuse
// materials. They are independent of the beauty render's samples.
#include "rt.hpp"
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>

static uint32_t hash32(uint32_t x) {
    x ^= x >> 16; x *= 0x7feb352du;
    x ^= x >> 15; x *= 0x846ca68bu;
    return x ^ (x >> 16);
}

static double jitter(uint32_t x) {
    return (double(hash32(x)) + 0.5) / 4294967296.0;
}

static void writeFloatLE(std::ostream& out, float value) {
    uint32_t bits;
    static_assert(sizeof(bits)==sizeof(value), "requires 32-bit float");
    std::memcpy(&bits,&value,sizeof(bits));
    const unsigned char bytes[4]={static_cast<unsigned char>(bits),
        static_cast<unsigned char>(bits>>8),static_cast<unsigned char>(bits>>16),
        static_cast<unsigned char>(bits>>24)};
    out.write(reinterpret_cast<const char*>(bytes),4);
}

static void writeVec(std::ostream& out,rt::Vec value) {
    writeFloatLE(out,float(value.x));
    writeFloatLE(out,float(value.y));
    writeFloatLE(out,float(value.z));
}

int main(int argc,char** argv) {
    if(argc!=4) {
        std::cerr<<"usage: oidn_guides scene.rt albedo.raw normal.raw\n";
        return 2;
    }
    try {
        rt::Scene scene;
        scene.load(argv[1]);
        scene.build();
        const auto camera=rt::makeCameraFrame(scene);
        std::ofstream albedo(argv[2],std::ios::binary),normal(argv[3],std::ios::binary);
        if(!albedo || !normal) throw std::runtime_error("cannot open guide output");
        rt::Stats stats;
        for(int y=0;y<scene.height;++y) for(int x=0;x<scene.width;++x) {
            rt::Vec a{},n{};
            const uint32_t pixel=uint32_t(y)*uint32_t(scene.width)+uint32_t(x);
            for(uint32_t sy=0;sy<8;++sy) for(uint32_t sx=0;sx<8;++sx) {
                const uint32_t key=hash32(pixel ^ (0x9e3779b9u*(1u+sy*8u+sx)));
                const double dx=(double(sx)+jitter(key ^ 0x68bc21ebu))/8.;
                const double dy=(double(sy)+jitter(key ^ 0x02e5be93u))/8.;
                const rt::Ray ray=rt::cameraRay(camera,x+dx,y+dy);
                rt::Hit hit;
                if(!scene.intersect(ray,hit,stats)) continue;
                const auto& material=scene.materials[scene.primitives[hit.primitive].material];
                if(material.kind!=rt::Kind::Light) {
                    a=a+rt::Vec{std::clamp(material.color.x,0.,1.),
                                std::clamp(material.color.y,0.,1.),
                                std::clamp(material.color.z,0.,1.)};
                }
                n=n+(rt::dot(ray.d,hit.n)>0 ? -hit.n : hit.n);
            }
            writeVec(albedo,a/64.);
            writeVec(normal,n/64.);
        }
        if(!albedo || !normal) throw std::runtime_error("cannot write guide output");
        std::cout<<scene.width<<" "<<scene.height<<"\n";
    } catch(const std::exception& e) {
        std::cerr<<e.what()<<"\n";
        return 1;
    }
}
