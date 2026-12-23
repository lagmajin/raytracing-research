#include "rt.hpp"
#include <iostream>
#include <stdexcept>
using namespace rt;
void require(bool ok) { if(!ok) throw std::runtime_error("grid regression"); }

// Independent plane enumeration and Simpson integration for the unit box.
double oracle(const Medium& m,const Ray& r,double a,double b) {
    std::vector<double> cuts={a,b};
    for(int j=0;j<3;++j) if(r.d[j]!=0)
        for(int k=1;k<32;++k) {
            double t=(k/32.-r.o[j])/r.d[j];
            if(a<t && t<b) cuts.push_back(t);
        }
    std::sort(cuts.begin(),cuts.end());
    auto sample=[&](double t) {
        Vec p=(r.o+r.d*t)*32;
        double value=0;
        for(int corner=0;corner<8;++corner) {
            double w=1;
            int idx=0;
            for(int j=2;j>=0;--j) {
                int low=std::clamp(int(std::floor(p[j])),0,31);
                int high=(corner>>j)&1;
                w*=high ? p[j]-low : 1-(p[j]-low);
                idx=33*idx+low+high;
            }
            value+=w*m.density[idx];
        }
        return value;
    };
    double sum=0;
    for(size_t i=1;i<cuts.size();++i) {
        double x=cuts[i-1],y=cuts[i];
        sum+=(y-x)*(sample(x)+4*sample((x+y)/2)+sample(y))/6;
    }
    return sum;
}
int main() {
    Medium m;
    m.enabled=true; m.absorption=1; m.lo={}; m.hi={1,1,1};
    m.density.resize(33*33*33);
    Rng rng(423);
    for(auto& v:m.density) if(rng.uniform()<.02) v=float(rng.uniform());
    m.buildGrid(true);
    auto flat=m;
    flat.buildGrid(false);
    int tested=0, events=0;
    auto test=[&](Ray r) {
        double a,b,t,u;
        require(m.segment(r,r.hi,a,b));
        double exact=oracle(m,r,a,b);
        double value=m.integrate(r,a,b,INFINITY,t);
        require(std::abs(value-exact)<1e-11);
        require(std::abs(value-flat.integrate(r,a,b,INFINITY,u))<1e-11);
        require(std::abs(m.transmittance(r,b)-std::exp(-exact))<1e-11);
        ++tested;
        if(exact>1e-9) {
            double target=exact*.37;
            m.integrate(r,a,b,target,t);
            require(t>=a && t<b && std::abs(oracle(m,r,a,t)-target)<1e-10);
            ++events;
        }
    };
    for(Vec d: {Vec{1,0,0}, Vec{1,1,1}, Vec{-1,-1,-1}, Vec{0,-1,0}, Vec{1,1+1e-13,-1}})
        test({Vec{.5,.5,.5}-unit(d)*2,unit(d)});
    for(int i=0;i<2000;++i) {
        Vec d=unit({rng.uniform()-.5,rng.uniform()-.5,rng.uniform()-.5});
        Vec p={rng.uniform(),rng.uniform(),rng.uniform()};
        test({p-d*(i%2 ? 2. : 0.),d});
    }
    require(events>1000);
    // A plane of zero-valued nodes still shares boundary support with the next block.
    std::fill(m.density.begin(),m.density.end(),0.f);
    m.buildGrid(true,true);
    require(m.emptyBricks==512 && !m.occupied[0].empty());
    for(int j=0;j<33*33;++j)
        for(int x=0;x<16;++x) m.density[33*j+x]=1;
    m.buildGrid(true,true);
    require(m.emptyBricks==256 && m.occupied[0].empty());
    std::fill(m.density.begin(),m.density.end(),1.f);
    m.buildGrid(true,true);
    require(m.emptyBricks==0 && m.occupied[0].empty());
    std::cout<<tested<<" segments, "<<events<<" free flights\n";
}
