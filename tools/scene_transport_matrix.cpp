#include "rt.hpp"
#include <chrono>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <vector>

using namespace rt;
struct Patch { Vec center,edgeU,edgeV,normal; double area,reflectance,emission; int source; };
static double luminance(Vec v) { return .2126*v.x+.7152*v.y+.0722*v.z; }

int main(int argc,char** argv) try {
    if(argc<4 || argc>6) { std::cerr<<"usage: rt_scene_transport_matrix scene.rt output.bin cells-per-axis [samples [seed]]\n"; return 2; }
    const uint16_t endian=1;
    if(*reinterpret_cast<const unsigned char*>(&endian)!=1)
        throw std::runtime_error("matrix output currently requires little-endian host");
    int subdivisions=std::stoi(argv[3]);
    int samples=argc>=5 ? std::stoi(argv[4]) : 1;
    uint32_t seed=argc>=6 ? uint32_t(std::stoul(argv[5])) : 1;
    if(subdivisions<1 || subdivisions>16) throw std::runtime_error("expected 1..16 cells per axis");
    if(samples<1 || samples>4096) throw std::runtime_error("expected 1..4096 samples");
    Scene scene; scene.load(argv[1]); scene.sah=true; scene.build();
    if(scene.medium.enabled || !scene.opacityPixels.empty()) throw std::runtime_error("requires opaque surface scene");
    for(const auto& p:scene.primitives)
        if(scene.materials[p.material].kind==Kind::Glass)
            throw std::runtime_error("glass visibility is unsupported by this opaque matrix probe");
    std::vector<Patch> patches;
    for(size_t i=0;i<scene.primitives.size();++i) {
        const auto& p=scene.primitives[i];
        const auto& m=scene.materials[p.material];
        if(p.shape!=Shape::Quad || (m.kind!=Kind::Diffuse && m.kind!=Kind::Light)) continue;
        Vec cr=cross(p.u,p.v);
        double area=length(cr)/(subdivisions*subdivisions);
        Vec normal=unit(cr);
        for(int a=0;a<subdivisions;++a) for(int b=0;b<subdivisions;++b)
            patches.push_back({p.p+p.u*((a+.5)/subdivisions)+p.v*((b+.5)/subdivisions),
                               p.u/double(subdivisions),p.v/double(subdivisions),
                               normal,area,m.kind==Kind::Diffuse?luminance(m.color):0,
                               m.kind==Kind::Light?luminance(m.color):0,int(i)});
    }
    if(patches.empty() || patches.size()>4096) throw std::runtime_error("invalid patch count");
    auto start=std::chrono::steady_clock::now();
    const size_t n=patches.size();
    std::vector<double> matrix(n*n),emission(n);
    Stats stats;
    uint64_t visibilityRays=0;
    for(size_t i=0;i<n;++i) {
        emission[i]=patches[i].emission;
        if(!patches[i].reflectance) continue;
        for(size_t j=0;j<n;++j) {
            if(i==j || patches[i].source==patches[j].source) continue;
            Rng rng(uint64_t(seed)^((i*n+j+1)*0x9e3779b97f4a7c15ULL));
            double total=0;
            for(int s=0;s<samples;++s) {
                Vec from=patches[i].center,to=patches[j].center;
                if(samples>1) {
                    from=from+patches[i].edgeU*(rng.uniform()-.5)+patches[i].edgeV*(rng.uniform()-.5);
                    to=to+patches[j].edgeU*(rng.uniform()-.5)+patches[j].edgeV*(rng.uniform()-.5);
                }
                Vec delta=to-from;
                double d2=dot(delta,delta);
                if(!(d2>0)) continue;
                Vec dir=delta/std::sqrt(d2);
                double ci=std::max(0.,dot(patches[i].normal,dir));
                double cj=std::max(0.,-dot(patches[j].normal,dir));
                if(ci==0 || cj==0) continue;
                Ray ray{from,delta,1e-6,1.-1e-6};
                Hit hit;
                ++visibilityRays;
                if(scene.intersect(ray,hit,stats,false,true)) continue;
                total+=patches[i].reflectance*patches[j].area*ci*cj/(pi*d2);
            }
            matrix[i*n+j]=total/samples;
        }
    }
    auto end=std::chrono::steady_clock::now();
    auto path=std::filesystem::path(argv[2]);
    if(path.has_parent_path()) std::filesystem::create_directories(path.parent_path());
    std::ofstream f(path,std::ios::binary);
    uint32_t count=uint32_t(n);
    uint32_t cells=uint32_t(subdivisions);
    uint32_t sampleCount=uint32_t(samples);
    f.write(reinterpret_cast<const char*>(&count),sizeof(count));
    f.write(reinterpret_cast<const char*>(&cells),sizeof(cells));
    f.write(reinterpret_cast<const char*>(&sampleCount),sizeof(sampleCount));
    f.write(reinterpret_cast<const char*>(&seed),sizeof(seed));
    f.write(reinterpret_cast<const char*>(emission.data()),emission.size()*sizeof(double));
    f.write(reinterpret_cast<const char*>(matrix.data()),matrix.size()*sizeof(double));
    if(!f) throw std::runtime_error("failed writing matrix");
    std::cout<<"patches="<<n<<" samples="<<samples<<" seed="<<seed<<" rays="<<visibilityRays<<" box_tests="<<stats.boxTests
             <<" shape_tests="<<stats.primitiveTests<<" build_ms="
             <<std::chrono::duration<double,std::milli>(end-start).count()<<"\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
