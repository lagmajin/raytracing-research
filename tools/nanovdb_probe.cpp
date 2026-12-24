#include <nanovdb/tools/GridBuilder.h>
#include <nanovdb/tools/CreateNanoGrid.h>
#include <nanovdb/math/SampleFromVoxels.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

using Clock = std::chrono::steady_clock;
struct P { double x,y,z; };
static double denseSample(const std::vector<float>& v, int n, P p) {
    int x=std::min(n-2,int(p.x)), y=std::min(n-2,int(p.y)), z=std::min(n-2,int(p.z));
    double fx=p.x-x, fy=p.y-y, fz=p.z-z;
    auto at=[&](int i,int j,int k){ return v[(k*n+j)*n+i]; };
    double a=at(x,y,z)*(1-fx)+at(x+1,y,z)*fx;
    double b=at(x,y+1,z)*(1-fx)+at(x+1,y+1,z)*fx;
    double c=at(x,y,z+1)*(1-fx)+at(x+1,y,z+1)*fx;
    double d=at(x,y+1,z+1)*(1-fx)+at(x+1,y+1,z+1)*fx;
    return (a*(1-fy)+b*fy)*(1-fz)+(c*(1-fy)+d*fy)*fz;
}
static double elapsed(Clock::time_point a) {
    return std::chrono::duration<double,std::milli>(Clock::now()-a).count();
}
int main(int argc,char** argv) try {
    if(argc!=3 && argc!=4) throw std::runtime_error("usage: nanovdb_probe density.bin seed [nodes-per-axis]");
    int n=argc==4 ? std::stoi(argv[3]) : 33;
    if(n<2 || n>257) throw std::runtime_error("invalid grid size");
    std::vector<float> density(size_t(n)*n*n);
    std::ifstream in(argv[1],std::ios::binary);
    in.read(reinterpret_cast<char*>(density.data()),std::streamsize(density.size()*sizeof(float)));
    if(in.gcount()!=std::streamsize(density.size()*sizeof(float))) throw std::runtime_error("bad density file");
    std::vector<double> buildMs;
    nanovdb::GridHandle<nanovdb::HostBuffer> handle;
    size_t active=0;
    for(int rep=0;rep<5;++rep) {
        auto begin=Clock::now();
        nanovdb::tools::build::Grid<float> builder(0.f,"density",nanovdb::GridClass::FogVolume);
        auto access=builder.getAccessor();
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            float value=density[(z*n+y)*n+x];
            if(value!=0.f) { access.setValue(nanovdb::Coord(x,y,z),value); ++active; }
        }
        auto built=nanovdb::tools::createNanoGrid(builder);
        buildMs.push_back(elapsed(begin));
        if(rep==4) handle=std::move(built);
    }
    active/=5;
    auto* grid=handle.grid<float>();
    if(!grid) throw std::runtime_error("NanoVDB grid build failed");
    auto accessor=grid->getAccessor();
    auto sampler=nanovdb::math::createSampler<1>(accessor);
    std::mt19937 rng(uint32_t(std::stoul(argv[2])));
    std::uniform_real_distribution<double> pos(0.,double(n-1));
    std::vector<P> points(400000);
    for(auto& p:points) p={pos(rng),pos(rng),pos(rng)};
    std::vector<double> denseMs,nanoMs;
    double maxDiff=0, squared=0;
    volatile double checksum=0;
    auto runDense=[&] { auto t=Clock::now(); double sum=0;
        for(const auto& p:points) sum+=denseSample(density,n,p);
        denseMs.push_back(elapsed(t)); checksum+=sum; };
    auto nanoSample=[&](P p) { return double(sampler(nanovdb::Vec3d(p.x,p.y,p.z))); };
    auto runNano=[&] { auto t=Clock::now(); double sum=0;
        for(const auto& p:points) sum+=nanoSample(p);
        nanoMs.push_back(elapsed(t)); checksum+=sum; };
    for(int rep=0;rep<17;++rep) {
        if(rep&1) { runNano(); runDense(); }
        else { runDense(); runNano(); }
        if(rep==0) for(const auto& p:points) {
            double diff=denseSample(density,n,p)-nanoSample(p);
            maxDiff=std::max(maxDiff,std::abs(diff)); squared+=diff*diff;
        }
    }
    // Precompute the two Gauss points in each crossed cell. Both samplers use
    // the identical intervals; sorting and traversal setup are outside timing.
    struct Gauss { P p; double weight; };
    std::vector<Gauss> gauss;
    std::vector<size_t> offsets{0};
    for(int ray=0;ray<3000;++ray) {
        double a[3]={pos(rng),pos(rng),pos(rng)};
        double d[3]={pos(rng)-a[0],pos(rng)-a[1],pos(rng)-a[2]};
        double length=std::sqrt(d[0]*d[0]+d[1]*d[1]+d[2]*d[2])/(n-1);
        std::vector<double> cuts{0.,1.};
        for(int axis=0;axis<3;++axis) if(d[axis]!=0.) for(int plane=1;plane<n-1;++plane) {
            double t=(plane-a[axis])/d[axis];
            if(t>0 && t<1) cuts.push_back(t);
        }
        std::sort(cuts.begin(),cuts.end());
        for(size_t j=1;j<cuts.size();++j) {
            double half=(cuts[j]-cuts[j-1])*.5, mid=cuts[j-1]+half;
            double delta=half/std::sqrt(3.);
            for(double t:{mid-delta,mid+delta})
                gauss.push_back({{a[0]+d[0]*t,a[1]+d[1]*t,a[2]+d[2]*t},length*half});
        }
        offsets.push_back(gauss.size());
    }
    std::vector<double> denseIntegral(3000),nanoIntegral(3000),denseIntMs,nanoIntMs;
    auto integrate=[&](bool nano) {
        auto t=Clock::now(); auto& sums=nano ? nanoIntegral : denseIntegral;
        double sum=0;
        for(size_t ray=0;ray<sums.size();++ray) {
            double value=0;
            for(size_t j=offsets[ray];j<offsets[ray+1];++j)
                value+=gauss[j].weight*(nano ? nanoSample(gauss[j].p) : denseSample(density,n,gauss[j].p));
            sums[ray]=value; sum+=std::exp(-.7*value);
        }
        (nano ? nanoIntMs : denseIntMs).push_back(elapsed(t)); checksum+=sum;
    };
    for(int rep=0;rep<7;++rep) { integrate(rep&1); integrate(!(rep&1)); }
    double maxIntegral=0,maxTr=0,trSquared=0;
    for(size_t j=0;j<denseIntegral.size();++j) {
        maxIntegral=std::max(maxIntegral,std::abs(denseIntegral[j]-nanoIntegral[j]));
        double diff=std::exp(-.7*denseIntegral[j])-std::exp(-.7*nanoIntegral[j]);
        maxTr=std::max(maxTr,std::abs(diff)); trSquared+=diff*diff;
    }
    auto med=[](std::vector<double> a) { std::sort(a.begin(),a.end()); return a[a.size()/2]; };
    std::cout<<std::setprecision(12)<<"{\"build_ms\":"<<med(buildMs)
      <<",\"build_samples_ms\":[";
    for(size_t i=0;i<buildMs.size();++i) std::cout<<(i?",":"")<<buildMs[i];
    std::cout<<"],\"dense_bytes\":"<<density.size()*sizeof(float)
      <<",\"nanovdb_bytes\":"<<handle.bufferSize()<<",\"active_voxels\":"<<active
      <<",\"point_count\":"<<points.size()<<",\"dense_sample_ms\":"<<med(denseMs)
      <<",\"nanovdb_sample_ms\":"<<med(nanoMs)<<",\"max_abs_sample_diff\":"<<maxDiff
      <<",\"sample_rmse\":"<<std::sqrt(squared/points.size())
      <<",\"segments\":"<<denseIntegral.size()<<",\"gauss_points\":"<<gauss.size()
      <<",\"dense_integral_ms\":"<<med(denseIntMs)<<",\"nanovdb_integral_ms\":"<<med(nanoIntMs)
      <<",\"max_integral_diff\":"<<maxIntegral<<",\"max_transmittance_diff\":"<<maxTr
      <<",\"transmittance_rmse\":"<<std::sqrt(trSquared/denseIntegral.size())
      <<",\"checksum\":"<<double(checksum)<<"}\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
