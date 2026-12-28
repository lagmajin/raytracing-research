// Test all six projected axes against double precision descendant slabs.
// Each branch contains two boxes separated along a diagonal.
#include "../../src/bvh8_kernel.hpp"
#include <iostream>
#include <random>
using namespace rt;

bool intersects(const Small8& node,int j,const Ray& ray) {
    double lo=ray.lo,hi=ray.hi;
    for(int a=0;a<3;++a) {
        double x=(node.lo[a][j]-ray.o[a])/ray.d[a];
        double y=(node.hi[a][j]-ray.o[a])/ray.d[a];
        lo=std::max(lo,std::min(x,y));
        hi=std::min(hi,std::max(x,y));
    }
    return lo<=hi;
}

int main() {
    std::mt19937_64 gen(85);
    std::uniform_real_distribution<double> uniform(-1,1);
    auto random=[&]{return uniform(gen);};
    Stats stats;
    unsigned hits=0;
    for(int i=0;i<250000;++i) {
        int k=i%6;
        Small8 left{},right{},parent{};
        parent.count=8;
        parent.cut=8+k;
        parent.cutLanes=255;
        BranchSlab slab;
        double scale=std::ldexp(1.,i%35-18);
        double offset=(i%4==0)?1.e7:0;
        for(int j=0;j<8;++j) {
            for(int a=0;a<3;++a) {
                double center=offset+random()*scale;
                double s=(a==(k/2+1)%3 && !(k&1))?-1.:1.;
                double x=center-.7*s*scale,y=center+.7*s*scale;
                double rad=(i%9==0)?1.e-10*scale:.2*scale;
                left.lo[a][j]=float(x-rad); left.hi[a][j]=float(x+rad);
                right.lo[a][j]=float(y-rad); right.hi[a][j]=float(y+rad);
                parent.lo[a][j]=std::min(left.lo[a][j],right.lo[a][j]);
                parent.hi[a][j]=std::max(left.hi[a][j],right.hi[a][j]);
            }
            auto x=detail::projectBox(left,j,k),y=detail::projectBox(right,j,k);
            slab.lo[j]=std::nextafter(float(std::min(x.lo,y.lo)),-INFINITY);
            slab.hi[j]=std::nextafter(float(std::max(x.hi,y.hi)),INFINITY);
        }
        Vec d{random(),random(),random()};
        if(i%7==0) d={1,1,-1};
        if(i%11==0) d.x=1.e-10;
        Vec target{offset+random()*scale,offset+random()*scale,offset+random()*scale};
        if(i%3==0) target={left.lo[0][0],left.lo[1][0],left.lo[2][0]};
        Ray ray{target-d*scale,d,1.e-12,i%5 ? INFINITY : scale};
        IntervalRay8 iv;
        if(!iv.prepare(ray)) return 2;
        detail::DiagonalRay diag(ray);
        double entries[8],before[8];
        unsigned raw=intervalMask8Impl(parent,iv,ray.hi,before);
        unsigned kept=intervalMask8Impl<true>(parent,iv,ray.hi,entries,&slab,&diag,&stats);
        if(kept&~raw) return 3;
        for(int j=0;j<8;++j) {
            if(entries[j]!=before[j]) return 4;
            if(!intersects(left,j,ray) && !intersects(right,j,ray)) continue;
            ++hits;
            if(!(kept&(1u<<j))) {
                std::cerr<<"miss "<<i<<" lane "<<j<<" axis "<<k<<"\n";
                return 1;
            }
        }
    }
    std::cout<<"2000000 lanes, "<<hits<<" hits, "<<stats.branchRejected<<" removed\n";
    return !stats.branchRejected;
}
