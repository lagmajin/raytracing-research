#include "../../src/bvh_primitives.hpp"
#include <iostream>
#include <random>

using namespace rt;
int main() {
    std::mt19937_64 rng(85);
    std::uniform_real_distribution<double> random(-1,1);
    auto vec=[&] {return Vec{random(rng),random(rng),random(rng)};};
    Stats stats;
    unsigned tested=0,hits=0;
    for(int i=0;i<20000;++i) {
        double scale=std::ldexp(1.,i%60-30);
        LeanLeaf p{0,Shape::Triangle,vec()*scale,vec()*scale,vec()*scale};
        if(i%7==0) p.v=p.u+p.v*1.e-9;
        if(i%11==0) {p.u={scale,0,0}; p.v={0,scale,0};}
        auto m=detail::makeLeafMask(p);
        for(int j=0;j<100;++j) {
            double x=random(rng)+.5,y=random(rng)+.5;
            if(j<9) {x=j/8.; y=1-x;}
            if(j==9) x=y=0;
            if(j==10) y=std::nextafter(1-x,0.);
            Vec d=vec();
            if(j%13==0) d=p.u;
            if(j%17==0) d={0,0,-1};
            Ray ray{p.p+p.u*x+p.v*y-d,d};
            double a=1.e10,b=a;
            bool ref=detail::faceDistanceImpl(p,p.shape,ray,a,nullptr,nullptr);
            bool got=detail::faceDistanceImpl(p,p.shape,ray,b,nullptr,nullptr,nullptr,nullptr,&m,&stats);
            if(ref!=got || (ref && a!=b && !(std::isnan(a)&&std::isnan(b)))) {
                std::cerr<<"mismatch at "<<i<<","<<j<<"\n";
                return 1;
            }
            ++tested;
            hits+=ref;
        }
    }
    std::cout<<tested<<" rays, "<<hits<<" hits, "<<stats.maskQueries<<" queries, "
             <<stats.maskRejected<<" skips\n";
    return stats.maskRejected==0;
}
