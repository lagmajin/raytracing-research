#include "bvh_interval.hpp"
#include "../src/bvh_bounds.hpp"

#include <iostream>
#include <random>
#include <stdexcept>

using namespace rt;

static void require(bool ok,const char* reason) {
    if(!ok) throw std::runtime_error(reason);
}

int main() try {
    IntervalRay8 interval;
    Ray ray{{16777216.25,0,0},{-.25,1,1},1.e-6,1};
    require(interval.prepare(ray),"valid ray rejected");
    require(!interval.prepare({{}, {-0.,1.,1.}}),"parallel guard");
    require(!interval.prepare({{}, {1.,1.,1.},0,1}),"nonpositive t guard");
    require(!interval.prepare({{}, {1.e-11,1.,1.}}),"small direction guard");
    require(!interval.prepare({{1.e11,0,0}, {1.,1.,1.}}),"origin guard");
    require(!IntervalRay8::supported({{}, {1.e11,0,0}}),"box guard");

    if(!Scene::hasAvx2()) {
        std::cout<<"AVX2 unavailable; checked fallback predicates\n";
        return 0;
    }
    Small8 node{};
    node.count=1;
    for(int a=0;a<3;++a) node.lo[a][0]=node.hi[a][0]=a==0 ? 16777216.f : 1.f;
    double entry[8],reference[8];
    require(mask8Avx(node,ray,ray.hi,reference)==1,"translated reference");
    require(interval.prepare(ray),"translated ray");
    auto naive=interval;
    for(int a=0;a<3;++a) naive.originLo[a]=naive.originHi[a]=float(ray.o[a]);
    require(!intervalMask8(node,naive,ray.hi,entry),"expected loss of the sub-ULP difference");
    require(intervalMask8(node,interval,ray.hi,entry)==1 && entry[0]<=1,"translated hit lost");

    // Independent scalar slab test, including signed directions, thin or
    // degenerate boxes, adjacent endpoints, many exponents and partial nodes.
    std::mt19937_64 rng(210703);
    std::uniform_real_distribution<double> u(-1,1);
    uint64_t tests=0,hits=0,extra=0;
    for(int k=0;k<100000;++k) {
        double scale=std::pow(10.,-2.+10.*u(rng));
        auto direction=[&] { return std::copysign(std::pow(10.,9*u(rng)),u(rng)); };
        double target=std::pow(10.,-9.+9*u(rng));
        ray={{scale*u(rng),scale*u(rng),scale*u(rng)},
             {direction(),direction(),direction()},target*.25,target*2};
        if(k%4==0) ray.hi=target;
        if(k%4==1) ray.hi=std::nextafter(target,0.);
        if(k%4==2) ray.lo=target;
        double limit=k%5==0 ? target : ray.hi;
        require(interval.prepare(ray),"random ray guard");
        node.count=1+int(rng()%8);
        Vec inv{};
        require(detail::rayInverse(ray,inv),"double ray guard");
        for(int j=0;j<node.count;j++) for(int a=0;a<3;a++) {
            double v=ray.o[a]+target*ray.d[a];
            // Separate some lanes by a macroscopic gap, retaining near-grazing
            // cases on the rest. An all-ones mask must not pass this test.
            if(j%4==3 && a==0) v=ray.o[a]-(ray.d[a]>0 ? 1. : -1.)*(1.+scale);
            float f=float(v);
            float low=std::nextafter(f,-INFINITY),high=std::nextafter(f,INFINITY);
            node.lo[a][j]=j%3==0 ? low : (rng()%2 ? f : low);
            node.hi[a][j]=j%3==0 ? high : (rng()%2 ? f : high);
        }
        unsigned mask=intervalMask8(node,interval,limit,entry);
        unsigned exact=mask8Avx(node,ray,limit,reference);
        require(!(mask>>node.count),"inactive AVX lane");
        require((mask&exact)==exact,"FP32 rejected a real box");
        for(int j=0;j<node.count;j++) {
            Box b{{node.lo[0][j],node.lo[1][j],node.lo[2][j]},
                  {node.hi[0][j],node.hi[1][j],node.hi[2][j]}};
            ++tests;
            double t,invT;
            bool hit=detail::boxEntry(b,ray,limit,t);
            require(hit==bool(exact&(1u<<j)),"reference mismatch");
            if(hit) {
                ++hits;
                require(entry[j]<=t && entry[j]<=limit,"unsafe FP32 stack distance");
                require(detail::reciprocalEntry(b,ray,inv,limit,invT) && invT<=t,
                        "unsafe FP64 stack distance");
            } else if(mask&(1u<<j)) ++extra;
        }
    }
    require(hits>100000 && extra>0 && hits+extra+30000<tests,"missing hits, extra candidates or misses");
    std::cout<<"boxes="<<tests<<" hits="<<hits<<" extra="<<extra<<"\n";
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<"\n"; return 1;
}
