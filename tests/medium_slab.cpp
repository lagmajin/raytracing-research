#include "rt.hpp"
#include <cmath>
#include <iostream>
using namespace rt;

// Red returns to air, green reaches a submerged card with eta^2 compensation.
static Vec slab(double angle, double depth, double half, int parts, double tau) {
    Scene s;
    constexpr double n=1.333;
    s.materials={{Kind::Glass,{1,1,1},n},{Kind::Unlit,{1,0,0}},{Kind::Unlit,{0,n*n,0}}};
    for(int j=0;j<parts;++j) {
        double dx=2*half/parts;
        s.primitives.push_back({Shape::Quad,0,{-half+j*dx,-half,0},{dx,0,0},{0,2*half,0}});
    }
    for(int i:{1,2})
        s.primitives.push_back({Shape::Quad,i,{-half,-half,i==1 ? .002 : -depth},{2*half,0,0},{0,2*half,0}});
    s.medium.enabled=true;
    s.medium.absorption=tau/depth;
    s.medium.lo={-half,-half,-2*depth};
    s.medium.hi={half,half,0};
    s.build();
    double a=angle*std::acos(-1.)/180;
    Vec d{std::sin(a),0,-std::cos(a)};
    Ray ray{Vec{.0001,0,0}-d*.001,d};
    Options opt; opt.maxDepth=2; opt.nee=false;
    Stats stats;
    Rng rng(98765);
    Vec sum{};
    constexpr int count=131072;
    for(int i=0;i<count;++i) sum=sum+trace(s,ray,rng,opt,stats);
    return sum/double(count);
}

// At most 0.05 mm off axis in x and y. Bound every sampled distance
// without depending on the area sampler's RNG sequence.
static double shadow(double absorption) {
    Scene s;
    s.materials={{Kind::Diffuse,{1,1,1}},{Kind::Light,{1,1,1}}};
    s.primitives={{Shape::Quad,0,{-1,-1,0},{2,0,0},{0,2,0}},
                  {Shape::Quad,1,{-.00005,.00005,.002},{.0001,0,0},{0,-.0001,0}}};
    s.lights={1};
    s.medium.enabled=true;
    s.medium.absorption=absorption;
    s.medium.lo={-1,-1,0};
    s.medium.hi={1,1,.003};
    s.build();
    Options opt; opt.maxDepth=2;
    Stats stats;
    Rng rng(1234);
    return trace(s,{{0,0,.001},{0,0,-1}},rng,opt,stats).x;
}

int main() {
    double ratio=shadow(1000)/shadow(0);
    std::cout<<"camera_and_shadow_T="<<ratio<<'\n';
    bool ok=ratio>=std::exp(-1-std::sqrt(4.005))-1e-12 && ratio<=std::exp(-3.)+1e-12;
    for(double angle:{0.,45.,70.,80.}) {
        double c=std::cos(angle*std::acos(-1.)/180), n=1.333;
        double u=std::sqrt(1-(1-c*c)/(n*n));
        double r=.5*(std::pow((c-n*u)/(c+n*u),2)+std::pow((n*c-u)/(n*c+u),2));
        Vec clear=slab(angle,.02,8,1,0);
        if(std::abs(clear.x+clear.y-1)>1e-10 || std::abs(clear.x-r)>.006) ok=false;
        double t=(1-r)*std::exp(-3.44/u);
        Vec thick=slab(angle,.02,8,1,3.44);
        Vec thin=slab(angle,.002,8,1,3.44);
        Vec split=slab(angle,.002,.05,4,3.44);
        std::cout<<"degrees="<<angle<<" R="<<r<<" clear_R="<<clear.x<<" clear_T="<<clear.y
                 <<" expected_T="<<t<<" thick="<<thick.y<<" thin="<<thin.y<<" split="<<split.y<<'\n';
        if(std::abs(thick.y-clear.y*std::exp(-3.44/u))>1e-10 || std::abs(thick.y-t)>.003 || std::abs(thick.x-r)>.006 ||
           length(thick-thin)>1e-10 || length(thin-split)>1e-10) ok=false;
    }
    return ok ? 0 : 1;
}
