#include <nanovdb/tools/GridBuilder.h>
#include <nanovdb/tools/CreateNanoGrid.h>
#include <nanovdb/math/SampleFromVoxels.h>
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <vector>

using Clock = std::chrono::steady_clock;
static double elapsed(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
static float cloud(double x,double y,double z,int frame) {
    double a=12.0+double(frame), b=22.0+double(frame);
    return float(6*std::max(0.0,1-((x-a)*(x-a)+(y-18)*(y-18)+(z-23)*(z-23))/64)
                +4*std::max(0.0,1-((x-b)*(x-b)+(y-13)*(y-13)+(z-13)*(z-13))/36));
}
static double denseSample(const std::vector<float>& v,int n,double x,double y,double z) {
    x=std::clamp(x,0.0,double(n-1)); y=std::clamp(y,0.0,double(n-1)); z=std::clamp(z,0.0,double(n-1));
    int ix=std::min(n-2,int(x)), iy=std::min(n-2,int(y)), iz=std::min(n-2,int(z));
    double fx=x-ix,fy=y-iy,fz=z-iz;
    auto at=[&](int a,int b,int c){return v[(size_t(c)*n+b)*n+a];};
    double a=at(ix,iy,iz)*(1-fx)+at(ix+1,iy,iz)*fx;
    double b=at(ix,iy+1,iz)*(1-fx)+at(ix+1,iy+1,iz)*fx;
    double c=at(ix,iy,iz+1)*(1-fx)+at(ix+1,iy,iz+1)*fx;
    double d=at(ix,iy+1,iz+1)*(1-fx)+at(ix+1,iy+1,iz+1)*fx;
    return (a*(1-fy)+b*fy)*(1-fz)+(c*(1-fy)+d*fy)*fz;
}
int main(int argc,char** argv) try {
    if(argc!=4) throw std::runtime_error("usage: nanovdb_update_probe nodes-per-axis seed frames");
    int n=std::stoi(argv[1]), frames=std::stoi(argv[3]);
    if(n<2 || n>257 || frames<2 || frames>64) throw std::runtime_error("invalid size or frame count");
    const size_t count=size_t(n)*n*n;
    std::vector<float> field(count), dense(count);
    std::vector<double> generateMs,denseUpdateMs,nanoBuildMs;
    std::vector<size_t> activeCounts,nanoBytes;
    std::mt19937 rng(uint32_t(std::stoul(argv[2])));
    std::uniform_real_distribution<double> pos(0.0,double(n-1));
    std::vector<std::array<double,3>> samples(2048);
    for(auto& p:samples) p={pos(rng),pos(rng),pos(rng)};
    nanovdb::GridHandle<nanovdb::HostBuffer> handle;
    double maxDiff=0, checksum=0;
    for(int frame=0;frame<frames;++frame) {
        auto start=Clock::now();
        size_t active=0;
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            double scale=32.0/double(n-1);
            float value=cloud(x*scale,y*scale,z*scale,frame);
            field[(size_t(z)*n+y)*n+x]=value;
            active+=value!=0.0f;
        }
        generateMs.push_back(elapsed(start));
        start=Clock::now();
        std::copy(field.begin(),field.end(),dense.begin());
        denseUpdateMs.push_back(elapsed(start));
        start=Clock::now();
        nanovdb::tools::build::Grid<float> builder(0.0f,"density",nanovdb::GridClass::FogVolume);
        auto access=builder.getAccessor();
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            float value=field[(size_t(z)*n+y)*n+x];
            if(value!=0.0f) access.setValue(nanovdb::Coord(x,y,z),value);
        }
        auto built=nanovdb::tools::createNanoGrid(builder);
        nanoBuildMs.push_back(elapsed(start));
        handle=std::move(built);
        auto* grid=handle.grid<float>();
        if(!grid) throw std::runtime_error("NanoVDB grid build failed");
        auto accessor=grid->getAccessor();
        auto sampler=nanovdb::math::createSampler<1>(accessor);
        for(const auto& p:samples) {
            double x=p[0],y=p[1],z=p[2];
            double a=denseSample(dense,n,x,y,z);
            double b=double(sampler(nanovdb::Vec3d(x,y,z)));
            maxDiff=std::max(maxDiff,std::abs(a-b)); checksum+=a+b;
        }
        activeCounts.push_back(active);
        nanoBytes.push_back(handle.bufferSize());
    }
    auto emit=[&](const char* name,const std::vector<double>& a) {
        std::cout<<"\""<<name<<"\":[";
        for(size_t i=0;i<a.size();++i) std::cout<<(i?",":"")<<std::setprecision(9)<<a[i];
        std::cout<<"]";
    };
    auto emitSize=[&](const char* name,const std::vector<size_t>& a) {
        std::cout<<"\""<<name<<"\":[";
        for(size_t i=0;i<a.size();++i) std::cout<<(i?",":"")<<a[i];
        std::cout<<"]";
    };
    std::cout<<"{\"n\":"<<n<<",\"frames\":"<<frames<<",\"dense_bytes\":"<<count*sizeof(float)
             <<",\"max_sample_diff\":"<<std::setprecision(17)<<maxDiff<<",\"checksum\":"<<checksum<<",";
    emitSize("active_voxels",activeCounts); std::cout<<","; emitSize("nano_bytes",nanoBytes); std::cout<<",";
    emit("generate_ms",generateMs); std::cout<<","; emit("dense_update_ms",denseUpdateMs); std::cout<<","; emit("nano_rebuild_ms",nanoBuildMs); std::cout<<"}\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 2; }
