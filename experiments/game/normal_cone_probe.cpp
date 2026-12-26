// Independent synthetic CPU experiment; no production culling.
#include <algorithm>
#include <cassert>
#include <cmath>
#include <iostream>
#include <random>

constexpr double pi=3.14159265358979323846;
struct V { double x,y,z; };
double dot(V a,V b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
V direction(double theta,double phi) { return {std::sin(theta)*std::cos(phi),std::sin(theta)*std::sin(phi),std::cos(theta)}; }

// Axis is +Z and both directions are unit. The cone is assumed verified.
// true means all normals in the cone face away from a one-sided ray.
bool reject(V ray,double halfAngle,bool oneSided,bool opaque,bool staticGeometry) {
    if(!oneSided || !opaque || !staticGeometry || !std::isfinite(halfAngle) || halfAngle<0 || halfAngle>=pi/2 ||
       !std::isfinite(ray.x) || !std::isfinite(ray.y) || !std::isfinite(ray.z)) return false;
    const double length=std::hypot(ray.x,ray.y,ray.z);
    if(!std::isfinite(length) || std::abs(length-1)>1e-12) return false;
    // Strict error margin is a heuristic for this probe, not a rigorous FP bound.
    return ray.z>std::sin(halfAngle)+1e-12;
}
int main() {
    std::mt19937_64 rng(617319);
    std::uniform_real_distribution<double> u(0,1);
    unsigned long long cases=0,rejected=0,falseReject=0;
    for(int c=0;c<10000;++c) {
        const double alpha=u(rng)*1.5;
        for(int k=0;k<64;++k) {
            const V ray=direction(std::acos(2*u(rng)-1),2*pi*u(rng));
            const bool test=reject(ray,alpha,true,true,true);
            ++cases; rejected+=test;
            for(int j=0;j<16;++j) {
                const V normal=direction(alpha*std::sqrt(u(rng)),2*pi*u(rng));
                if(test && dot(ray,normal)<-1e-12) ++falseReject;
            }
            // The normal on the cone boundary most opposed to ray azimuth.
            const double phi=std::atan2(ray.y,ray.x)+pi;
            const V extreme=direction(alpha,phi);
            if(test && dot(ray,extreme)<-1e-12) ++falseReject;
        }
    }
    for(double alpha : {0.,.01,.5,1.0,1.5}) {
        const double boundary=pi/2-alpha;
        assert(!reject(direction(boundary,0),alpha,true,true,true));
        assert(!reject(direction(boundary+1e-8,0),alpha,true,true,true));
        assert(reject(direction(boundary-1e-8,0),alpha,true,true,true));
        assert(!reject({0,0,1},alpha,false,true,true));
        assert(!reject({0,0,1},alpha,true,false,true));
        assert(!reject({0,0,1},alpha,true,true,false));
    }
    assert(!reject({0,0,1},pi/2,true,true,true));
    assert(!reject({0,0,0},0,true,true,true));
    assert(falseReject==0);
    std::cout<<"rays="<<cases<<" rejected="<<rejected<<" false_reject="<<falseReject<<'\n';
}
