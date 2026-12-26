#pragma once

#include "rt.hpp"
#include <cmath>
#include <stdexcept>
#include <vector>

namespace rt::scene_solids {

inline void triangle(std::vector<Primitive>& out, int material,
                     Vec a, Vec b, Vec c,
                     std::array<double,2> ta={0,0},
                     std::array<double,2> tb={1,0},
                     std::array<double,2> tc={0,1}) {
    auto finite=[](Vec q){return std::isfinite(q.x)&&std::isfinite(q.y)&&std::isfinite(q.z);};
    Vec cr=cross(b-a,c-a);
    if(!finite(a)||!finite(b)||!finite(c)||!finite(cr) || (cr.x==0&&cr.y==0&&cr.z==0))
        throw std::runtime_error("solid dimensions collapse or overflow at this center");
    Primitive p{};
    p.shape=Shape::Triangle; p.material=material; p.p=a; p.u=b-a; p.v=c-a;
    p.uv0=ta; p.uvU={tb[0]-ta[0],tb[1]-ta[1]}; p.uvV={tc[0]-ta[0],tc[1]-ta[1]};
    out.push_back(p);
}

inline std::vector<Primitive> box(int material, Vec center, Vec size) {
    for(int i=0;i<3;++i) if(!(size[i]>0) || !std::isfinite(size[i]))
        throw std::runtime_error("box size must be finite and positive");
    Vec h=size*.5;
    Vec v[8]={{center.x-h.x,center.y-h.y,center.z-h.z},
              {center.x+h.x,center.y-h.y,center.z-h.z},
              {center.x+h.x,center.y+h.y,center.z-h.z},
              {center.x-h.x,center.y+h.y,center.z-h.z},
              {center.x-h.x,center.y-h.y,center.z+h.z},
              {center.x+h.x,center.y-h.y,center.z+h.z},
              {center.x+h.x,center.y+h.y,center.z+h.z},
              {center.x-h.x,center.y+h.y,center.z+h.z}};
    // Each face is listed counterclockwise when viewed from outside.
    const int faces[6][4]={{0,3,2,1},{4,5,6,7},{0,1,5,4},
                            {3,7,6,2},{0,4,7,3},{1,2,6,5}};
    std::vector<Primitive> out; out.reserve(12);
    const std::array<double,2> uv[4]={{0,0},{1,0},{1,1},{0,1}};
    for(auto& f:faces) {
        triangle(out,material,v[f[0]],v[f[1]],v[f[2]],uv[0],uv[1],uv[2]);
        triangle(out,material,v[f[0]],v[f[2]],v[f[3]],uv[0],uv[2],uv[3]);
    }
    return out;
}

inline std::vector<Primitive> cylinder(int material, Vec center, double radius,
                                       double height, int segments) {
    if(!(radius>0) || !std::isfinite(radius) || !(height>0) || !std::isfinite(height))
        throw std::runtime_error("cylinder radius and height must be finite and positive");
    if(segments<3 || segments>512) throw std::runtime_error("cylinder segments must be in [3,512]");
    const double pi=std::acos(-1.0), y0=center.y-height*.5, y1=center.y+height*.5;
    std::vector<Primitive> out; out.reserve(size_t(segments)*4);
    auto point=[&](int i,double y) {
        // Reuse the exact zero-angle coordinate at the seam instead of evaluating 2*pi.
        if(i==segments) return Vec{center.x+radius,y,center.z};
        double a=2*pi*i/segments; return Vec{center.x+radius*std::cos(a),y,center.z+radius*std::sin(a)};
    };
    for(int i=0;i<segments;++i) {
        double u0=double(i)/segments,u1=double(i+1)/segments;
        Vec b0=point(i,y0),t0=point(i,y1),b1=point(i+1,y0),t1=point(i+1,y1);
        triangle(out,material,b0,t0,b1,{u0,0},{u0,1},{u1,0});
        triangle(out,material,b1,t0,t1,{u1,0},{u0,1},{u1,1});
        Vec c0{center.x,y0,center.z},c1{center.x,y1,center.z};
        // Bottom faces -Y; top faces +Y. Disk UVs map the circle to [0,1]^2.
        auto diskUv=[&](Vec q){ return std::array<double,2>{.5+(q.x-center.x)/(2*radius),.5+(q.z-center.z)/(2*radius)}; };
        triangle(out,material,c0,b0,b1,diskUv(c0),diskUv(b0),diskUv(b1));
        triangle(out,material,c1,t1,t0,diskUv(c1),diskUv(t1),diskUv(t0));
    }
    return out;
}

} // namespace rt::scene_solids
