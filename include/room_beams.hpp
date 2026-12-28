#pragma once
#include "rt.hpp"
#include "room_parallax.hpp"
#include <chrono>
#include <iostream>
#include <algorithm>
#include <cstdint>

// Swept pinhole tiles. Coordinates are right, up and forward (not world XYZ).
namespace room_beams {
using namespace rt;
constexpr int tile=16;
constexpr uint32_t miss=~0u;
struct Depth {
    double nearest=INFINITY, second=INFINITY, farthest=INFINITY;
    uint32_t id=miss;
    void add(uint32_t i,double lo,double hi) {
        if(lo<nearest) {
            second=nearest; nearest=lo; farthest=hi; id=i;
        } else second=std::min(second,lo);
    }
};

template<class Position>
std::vector<uint32_t> build(const Scene& scene,const room_parallax::Path& path,
                            size_t count,Position vertex) {
    auto start=std::chrono::steady_clock::now();
    auto cam=makeCameraFrame(scene);
    if(path.empty() || count>=miss || cam.aperture!=0 || !(cam.scale>.01 && cam.scale<4)
       || cam.width%tile || cam.height%tile || length(cam.eye)>64 ||
       !std::isfinite(length(cam.right)) || !std::isfinite(length(cam.up)))
        throw std::runtime_error("beam profile requires bounded pinhole and whole tiles");
    const int nx=cam.width/tile,ny=cam.height/tile;
    const double dx=2*cam.scale/nx, top=cam.scale*ny/nx;
    const double half=.5*dx+0.00005;
    const double left=*std::min_element(path.begin(),path.end())-.0001;
    const double right=*std::max_element(path.begin(),path.end())+.0001;
    std::vector<Depth> depth(size_t(nx)*ny);
    for(uint32_t i=0;i<count;++i) {
        Vec p[3];
        double x0=INFINITY,x1=-INFINITY,y0=INFINITY,y1=-INFINITY;
        double nearZ=INFINITY,farZ=-INFINITY;
        for(int k=0;k<3;++k) {
            Vec v=vertex(3*size_t(i)+k)-cam.eye;
            if(!(dot(v,v)<1e10)) throw std::runtime_error("invalid beam vertex");
            Vec a={dot(v,cam.right),dot(v,cam.up),dot(v,cam.forward)};
            p[k]=a;
            nearZ=std::min(nearZ,a.z); farZ=std::max(farZ,a.z);
            if(a.z>.0002) {
                x0=std::min(x0,(a.x-right)/a.z);
                x1=std::max(x1,(a.x-left)/a.z);
                y0=std::min(y0,(a.y-.0001)/a.z);
                y1=std::max(y1,(a.y+.0001)/a.z);
            }
        }
        if(farZ<-.0001) continue;
        if(nearZ<=.0002) {
            auto all=[&](auto f){return f(p[0]) && f(p[1]) && f(p[2]);};
            if(all([&](Vec a){return a.x-right>cam.scale*a.z+.002;}) ||
               all([&](Vec a){return a.x-left< -cam.scale*a.z-.002;}) ||
               all([&](Vec a){return a.y>top*a.z+.002;}) ||
               all([&](Vec a){return a.y< -top*a.z-.002;})) continue;
        }
        int l=0,r=nx-1,t=0,b=ny-1;
        if(nearZ>.0002) {
            double pad=.0001*(1+4*std::max(1.,top))/nearZ+.0001;
            auto cell=[&](double x,int limit) { return int(std::floor(std::clamp(x/dx,-1.,double(limit)))); };
            l=std::max(0,cell(cam.scale+x0-pad,nx)); r=std::min(r,cell(cam.scale+x1+pad,nx));
            t=std::max(0,cell(top-y1-pad,ny)); b=std::min(b,cell(top-y0+pad,ny));
            if(l>r || t>b) continue;
        }
        Vec n=cross(p[1]-p[0],p[2]-p[0]);
        double m=length(n);
        // Degeneracies and eye-plane crossings are blockers, never owners.
        if(!(m>1.e-10)) {
            for(int y=t;y<=b;++y) for(int x=l;x<=r;++x)
                depth[y*nx+x].add(miss,std::max(0.,nearZ-.0001),INFINITY);
            continue;
        }
        double h0=dot(n,p[0])-left*n.x,h1=dot(n,p[0])-right*n.x;
        const double sign=h0<0 ? -1. : 1.;
        const double low=std::min(sign*h0,sign*h1)-.0002*m;
        const double high=std::max(sign*h0,sign*h1)+.0002*m;
        n=n*sign;
        Vec edge[6];
        for(int j=0;j<6;++j) {
            Vec eye{j<3 ? left : right,0,0};
            edge[j]=cross(p[j%3]-eye,p[(j+1)%3]-eye)*sign;
        }
        for(int y=t;y<=b;++y) for(int x=l;x<=r;++x) {
            auto& d=depth[y*nx+x];
            if(nearZ-.0001>d.second) continue;
            if(low<=0) { d.add(miss,nearZ-.0001,INFINITY); continue; }
            Vec ray{(x+.5)*dx-cam.scale,top-(y+.5)*dx,1};
            auto radius=[&](Vec a){return half*(std::abs(a.x)+std::abs(a.y));};
            double den=dot(n,ray), delta=radius(n)+1e-8*m;
            if(den+delta<=0) continue;
            double lo=std::max(nearZ-.0001,low/(den+delta));
            if(lo>d.second) continue;
            bool inside=nearZ>.0002 && den-delta>.01*m, outside=false;
            for(int j=0;j<3;++j) {
                // Edge tests are affine in eye displacement for a fixed ray.
                double eps=.0003*length(p[(j+1)%3]-p[j])*(1+cam.scale+top);
                double a=dot(edge[j],ray),c=dot(edge[j+3],ray);
                double da=radius(edge[j])+eps,dc=radius(edge[j+3])+eps;
                if(a+da<0 && c+dc<0) {outside=true; break;}
                if(a-da<=0 || c-dc<=0) inside=false;
            }
            if(!outside) d.add(i,lo,inside ? high/(den-delta) : INFINITY);
        }
    }
    std::vector<uint32_t> ids(depth.size(),miss);
    size_t accepted=0;
    for(size_t j=0;j<depth.size();++j) {
        const auto& d=depth[j];
        if(d.id!=miss && d.farthest+.0002<d.second) {ids[j]=d.id; ++accepted;}
    }
    std::cout<<"beam_tiles="<<accepted<<" beam_total="<<ids.size()<<" beam_ms="
             <<std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count()<<'\n';
    return ids;
}
}
