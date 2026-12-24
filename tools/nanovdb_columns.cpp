// Optional standalone CPU comparison. No dependency in the production renderer.
#include <nanovdb/tools/CreateNanoGrid.h>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iostream>
#include <vector>
#include <algorithm>
using Clock=std::chrono::steady_clock;
double ms(Clock::time_point t) {
    return std::chrono::duration<double,std::milli>(Clock::now()-t).count();
}
template<class F> double columns(F read, std::vector<double>& out) {
    auto t=Clock::now();
    for(int y=0;y<32;++y) for(int x=0;x<32;++x) {
        double sum=0;
        for(int z=0;z<=32;++z) {
            double rho=0;
            for(int j=0;j<4;++j) rho+=read(x+(j&1),y+(j>>1),z);
            sum+=rho*((z==0||z==32)?.125:.25);
        }
        out[32*y+x]=std::exp(-.73*2.2*sum/32);
    }
    return ms(t);
}
int main(int argc,char** argv) {
    if(argc!=3) return 2;
    std::vector<float> src(33*33*33),dst(src.size());
    if(!std::ifstream(argv[1],std::ios::binary).read((char*)src.data(),src.size()*4)) return 3;
    std::vector<double> a(1024),b(1024);
    auto dense=[&](int x,int y,int z){return src[x+33*(y+33*z)];};
    for(int trial=-2;trial<13;trial++) {
        auto t=Clock::now();
        nanovdb::tools::build::Grid<float> grid(0.f);
        auto w=grid.getAccessor();
        for(int z=0;z<33;++z) for(int y=0;y<33;++y) for(int x=0;x<33;++x)
            if(dense(x,y,z)!=0) w.setValue(nanovdb::Coord(x,y,z),dense(x,y,z));
        double build=ms(t);
        t=Clock::now();
        auto h=nanovdb::tools::createNanoGrid(grid);
        double pack=ms(t);
        auto acc=h.grid<float>()->getAccessor();
        auto sparse=[&](int x,int y,int z){return acc.getValue(nanovdb::Coord(x,y,z));};
        double flat=0,nano=0;
        if(trial%2) {flat=columns(dense,a);nano=columns(sparse,b);}
        else {nano=columns(sparse,b);flat=columns(dense,a);}
        if(a!=b) return 4;
        t=Clock::now();
        for(int z=0;z<33;++z) for(int y=0;y<33;++y) for(int x=0;x<33;++x)
            dst[x+33*(y+33*z)]=sparse(x,y,z);
        double unpack=ms(t);
        if(src!=dst) return 5;
        if(trial>=0) std::cout<<h.bufferSize()<<" "<<build<<" "<<pack<<" "<<flat<<" "<<nano<<" "<<unpack<<"\n";
    }
    return std::ofstream(argv[2],std::ios::binary).write((char*)dst.data(),dst.size()*4)?0:6;
}
