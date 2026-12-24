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
// Synthetic depth buffer in whole cells. Zero denotes an empty segment.
int endCell(int x,int y,int cap) {
    if(cap==33) return 1+(x*17+y*13)%32;
    return cap==32 ? 32 : (x*17+y*13)%(cap+1);
}
// cap 33 selects an interior endpoint in each of the 32 cells.
double fraction(int x,int y) { return (1+(x+3*y)%7)/8.; }
template<class F> double columns(F read, std::vector<double>& out,int cap) {
    auto t=Clock::now();
    for(int y=0;y<32;++y) for(int x=0;x<32;++x) {
        double sum=0;
        int stop=endCell(x,y,cap);
        for(int z=0;stop && z<=stop;++z) {
            double rho=0;
            for(int j=0;j<4;++j) rho+=read(x+(j&1),y+(j>>1),z);
            double weight=(z==0||z==stop)?.5:1.;
            if(cap==33) {
                double u=1-fraction(x,y);
                if(z==stop-1) weight-=.5*u*u;
                if(z==stop) weight=.5*(1-u)*(1-u);
            }
            sum+=rho*weight*.25;
        }
        out[32*y+x]=std::exp(-.73*2.2*sum/32);
    }
    return ms(t);
}
// Integrate nodal columns first. Only for complete parallel z paths.
template<class F> double fullColumns(F read, std::vector<double>& out) {
    auto t=Clock::now();
    double integral[33*33]={};
    for(int z=0;z<=32;++z) for(int y=0;y<=32;++y) for(int x=0;x<=32;++x)
        integral[33*y+x]+=read(x,y,z)*((z==0||z==32)?.5:1.);
    for(int y=0;y<32;++y) for(int x=0;x<32;++x) {
        const auto* v=integral+33*y+x;
        out[32*y+x]=std::exp(-.73*2.2*(v[0]+v[1]+v[33]+v[34])/128);
    }
    return ms(t);
}
double face(const double* v) { return v[0]+v[1]+v[33]+v[34]; }
// Bucket rays by endpoint and emit before advancing the rolling prefix.
template<class F> double sharedColumns(F read, std::vector<double>& out,int cap) {
    if(cap==32) return fullColumns(read,out);
    auto t=Clock::now();
    double integral[33*33]={};
    int head[33],next[1024];
    std::fill_n(head,33,-1);
    for(int i=0;i<1024;++i) {
        int k=endCell(i%32,i/32,cap);
        next[i]=head[k];
        head[k]=i;
    }
    double prev[33*33]={};
    double buffer[33*33];
    double *old=prev,*cur=buffer;
    for(int z=0;z<=std::min(cap,32);++z) {
        for(int i=0;i<33*33;++i) {
            double r=read(i%33,i/33,z);
            if(z) integral[i]+=.5*(old[i]+r);
            cur[i]=r;
        }
        for(int i=head[z];i>=0;i=next[i]) {
            int j=33*(i/32)+i%32;
            double sum=face(integral+j);
            if(cap==33) {
                double u=1-fraction(i%32,i/32);
                sum-=u*(.5*u*face(old+j)+(1-.5*u)*face(cur+j));
            }
            out[i]=std::exp(-.73*2.2*sum/128);
        }
        std::swap(old,cur);
    }
    return ms(t);
}
int main(int argc,char** argv) {
    const bool shared=argc==4 && std::string(argv[3])=="--share";
    int cap=32;
    if(argc==4 && std::string(argv[3])=="--fraction") cap=33;
    if(argc==4 && std::string(argv[3])=="--depth") cap=31;
    if(argc==4 && std::string(argv[3])=="--short") cap=1;
    if(argc!=3 && !shared && cap==32) return 2;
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
        if(trial%2) {flat=columns(dense,a,cap);nano=columns(sparse,b,cap);}
        else {nano=columns(sparse,b,cap);flat=columns(dense,a,cap);}
        if(a!=b) return 4;
        if(shared || cap!=32) {
            std::vector<double> c(1024),d(1024);
            double f=0,g=0;
            if(trial%2) {g=sharedColumns(sparse,d,cap);f=sharedColumns(dense,c,cap);}
            else {f=sharedColumns(dense,c,cap);g=sharedColumns(sparse,d,cap);}
            double err=0;
            for(size_t i=0;i<a.size();++i) err=std::max(err,std::abs(a[i]-c[i]));
            if(c!=d || err>1e-12) return 7;
            if(trial==12 && !std::ofstream(std::string(argv[2])+".T",std::ios::binary)
                .write(reinterpret_cast<const char*>(d.data()),d.size()*sizeof(double))) return 8;
            if(trial>=0) std::cout<<flat<<" "<<nano<<" "<<f<<" "<<g<<" "<<err<<"\n";
        }
        t=Clock::now();
        for(int z=0;z<33;++z) for(int y=0;y<33;++y) for(int x=0;x<33;++x)
            dst[x+33*(y+33*z)]=sparse(x,y,z);
        double unpack=ms(t);
        if(src!=dst) return 5;
        if(!shared && cap==32 && trial>=0) std::cout<<h.bufferSize()<<" "<<build<<" "<<pack<<" "<<flat<<" "<<nano<<" "<<unpack<<"\n";
    }
    return std::ofstream(argv[2],std::ios::binary).write((char*)dst.data(),dst.size()*4)?0:6;
}
