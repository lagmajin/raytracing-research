#include "rt.hpp"
#include <chrono>
#include <fstream>
#include <iostream>
using namespace rt;

// Rows contain total RGB, indirect RGB, and 32 (count, indirect RGB) tuples.
int main(int argc,char** argv) {
    if(argc!=5) return 2;
    Scene scene;
    scene.load("scenes/cornell.rt");
    scene.build();
    int spp=std::stoi(argv[1]),seed=std::stoi(argv[2]);
    if(spp<=0 || scene.width!=64 || scene.height!=64) return 2;
    DirectionProbe probe;
    Options opt;
    if(std::stoi(argv[3])) opt.probe=&probe;
    Stats stats;
    constexpr int stride=6+32*4;
    std::vector<double> data(4096*stride);
    auto start=std::chrono::steady_clock::now();
    for(int i=0;i<4096;++i) {
        Rng rng(uint64_t(seed)^((uint64_t(i)+1)*0xd2b74407b1ce6e93ULL));
        double* row=data.data()+i*stride;
        for(int j=0;j<spp;++j) {
            double u=rng.uniform(),v=rng.uniform();
            Vec rgb=trace(scene,cameraRay(scene,i%64+u,i/64+v),rng,opt,stats);
            for(int c=0;c<3;++c) row[c]+=rgb[c];
            if(probe.bin<0) continue;
            double* bucket=row+6+4*probe.bin;
            ++bucket[0];
            Vec indirect=rgb-probe.direct;
            for(int c=0;c<3;++c) {
                row[3+c]+=indirect[c];
                bucket[1+c]+=indirect[c];
            }
        }
    }
    std::cout<<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<"\n";
    std::ofstream f(argv[4],std::ios::binary);
    f.write(reinterpret_cast<const char*>(data.data()),data.size()*sizeof(double));
    return f ? 0 : 1;
}
