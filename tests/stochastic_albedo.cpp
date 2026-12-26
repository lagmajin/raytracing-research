#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>

using namespace rt;

static void check(double u,double v,double lod,const Scene& s,int map) {
    const auto& mips=map<0?s.albedoMips:s.materialAlbedoMaps[size_t(map)].mips;
    const auto& sizes=map<0?s.albedoMipSize:s.materialAlbedoMaps[size_t(map)].mipSize;
    const double l=std::clamp(lod,0.,double(mips.size()-1));
    const int lo=int(std::floor(l));
    const double fl=l-lo;
    Vec expectation{};
    for(int chooseHigh=0;chooseHigh<2;++chooseHigh) {
        const double wl=chooseHigh?fl:1-fl;
        if(!wl) continue;
        const int level=std::min(lo+chooseHigh,int(mips.size()-1));
        double x=(u-std::floor(u))*sizes[level][0]-.5;
        double y=(v-std::floor(v))*sizes[level][1]-.5;
        const double fx=x-std::floor(x),fy=y-std::floor(y);
        for(int chooseX=0;chooseX<2;++chooseX) for(int chooseY=0;chooseY<2;++chooseY) {
            const double w=wl*(chooseX?fx:1-fx)*(chooseY?fy:1-fy);
            if(!w) continue;
            Vec value=s.sampleAlbedoStochastic(map,u,v,lod,chooseHigh?fl/2:(fl+1)/2,
                                               chooseX?fx/2:(fx+1)/2,chooseY?fy/2:(fy+1)/2);
            expectation=expectation+value*w;
        }
    }
    const Vec ref=s.sampleAlbedo(map,u,v,lod);
    if(std::abs(ref.x-expectation.x)>1e-12 || std::abs(ref.y-expectation.y)>1e-12 || std::abs(ref.z-expectation.z)>1e-12)
        throw std::runtime_error("stochastic texel expectation differs from trilinear lookup");
}

static void checkNormal(double u,double v,const Scene& s) {
    const double x=(u-std::floor(u))*s.normalWidth-.5;
    const double y=(v-std::floor(v))*s.normalHeight-.5;
    const double fx=x-std::floor(x),fy=y-std::floor(y);
    Vec expectation{};
    for(int ix=0;ix<2;++ix) for(int iy=0;iy<2;++iy) {
        const double w=(ix?fx:1-fx)*(iy?fy:1-fy);
        if(w) expectation=expectation+s.sampleNormalStochastic(u,v,ix?fx/2:(1+fx)/2,iy?fy/2:(1+fy)/2)*w;
    }
    const Vec reference=s.sampleNormal(u,v);
    if(std::abs(reference.x-expectation.x)>1e-12 || std::abs(reference.y-expectation.y)>1e-12 || std::abs(reference.z-expectation.z)>1e-12)
        throw std::runtime_error("stochastic normal expectation differs from bilinear lookup");
}

int main() {
    try {
        Scene s;
        s.albedoMips={{{0,0,0},{1,.2,.4},{.3,1,.1},{.2,.4,1}},{{.375,.4,.375}}};
        s.albedoMipSize={{{2,2}},{{1,1}}};
        TextureImage alt; alt.mips=s.albedoMips; alt.mipSize=s.albedoMipSize; s.materialAlbedoMaps.push_back(alt);
        s.normalWidth=2; s.normalHeight=2; s.normalPixels=s.albedoMips[0];
        for(int m: {-1,0}) for(double u: {-.75,.0,.18,.5,.99,1.25})
            for(double v: {-.3,0.,.47,1.}) for(double lod: {0.,.3,1.,4.}) check(u,v,lod,s,m);
        for(double u: {-.75,0.,.18,.5,.99,1.25}) for(double v: {-.3,0.,.47,1.}) checkNormal(u,v,s);
        std::cout<<"stochastic albedo expectation matches trilinear interpolation\n";
    } catch(const std::exception& e) {std::cerr<<e.what()<<"\n";return 1;}
}
