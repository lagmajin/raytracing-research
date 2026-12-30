#pragma once
#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <string>
#include <chrono>
#include <cstring>
#include <cstdio>
#include <cstdlib>
namespace rt {
// The benchmark names every history kernel with a filter suffix. Keep
// allocation coupled to its shader even for a manual replay of a run.
inline bool shadowHistoryEnabled(const char* shader) {
    if(!shader) return false;
    std::string name(shader);
    return std::getenv("RT_SHADOW_FILTER") ||
           (name.size()>=6 && name.compare(name.size()-6,6,"filter")==0);
}
// Fixed topology: root, eight groups, 64 triangle leaves. Only a positive
// opaque segment test may terminate traversal. Every miss uses the native AS.
inline std::vector<uint32_t> shadowEight(const Scene& s) {
    const auto start=std::chrono::steady_clock::now();
    struct Face { Vec p,u,v; double area; Vec center() const {return p+(u+v)*(1./3.);} };
    std::vector<Face> faces;
    auto less=[](const Face& a,const Face& b){return a.area>b.area;};
    auto add=[&](Face a) {
        if(!(a.area>1e-12) || !std::isfinite(a.area)) return;
        if(faces.size()==64) {
            if(a.area<=faces.front().area) return;
            std::pop_heap(faces.begin(),faces.end(),less);
            faces.pop_back();
        }
        faces.push_back(a);
        std::push_heap(faces.begin(),faces.end(),less);
    };
    const bool packed=std::getenv("RT_SHADOW8")[0]=='q';
    const unsigned stride=packed?18:48;
    std::vector<uint32_t> words(1+9*stride+64*9);
    if(!s.opacityPixels.empty()) return words;
    for(auto& p:s.primitives) {
        if(p.shape==Shape::Sphere || s.materials[p.material].kind!=Kind::Diffuse) continue;
        double a=length(cross(p.u,p.v));
        add({p.p,p.u,p.v,a});
        if(p.shape==Shape::Quad) add({p.p+p.u+p.v,p.u*(-1.),p.v*(-1.),a});
    }
    if(faces.size()!=64) return words;
    for(int span=64;span>1;span/=2) for(int i=0;i<64;i+=span) {
        int axis=0;
        double widest=-1;
        for(int j=0;j<3;j++) {
            double lo=INFINITY,hi=-INFINITY;
            for(int k=i;k<i+span;k++) {
                double t=faces[k].center()[j];
                lo=std::min(lo,t); hi=std::max(hi,t);
            }
            if(hi-lo>widest) {axis=j;widest=hi-lo;}
        }
        std::stable_sort(faces.begin()+i,faces.begin()+i+span,[axis](auto& a,auto& b){return a.center()[axis]<b.center()[axis];});
    }
    auto put=[&](unsigned i,float v){std::memcpy(&words[i],&v,4);};
    for(unsigned i=0;i<64;i++) for(unsigned j=0;j<3;j++) {
        unsigned b=1+stride*9+i*9+j;
        put(b,float(faces[i].p[j])); put(b+3,float(faces[i].u[j])); put(b+6,float(faces[i].v[j]));
    }
    for(unsigned node=0;node<9;node++) for(unsigned j=0;j<3;j++) {
        float low[8],high[8],lo=INFINITY,hi=-INFINITY;
        for(unsigned c=0;c<8;c++) {
            low[c]=INFINITY; high[c]=-INFINITY;
            for(unsigned t=0;t<(node?1u:8u);t++) {
                auto& a=faces[node?(node-1)*8+c:c*8+t];
                for(double v:{a.p[j],a.p[j]+a.u[j],a.p[j]+a.v[j]}) {
                    low[c]=std::min(low[c],float(v)-1e-5f);
                    high[c]=std::max(high[c],float(v)+1e-5f);
                }
            }
            lo=std::min(lo,low[c]); hi=std::max(hi,high[c]);
        }
        unsigned b=1+stride*node;
        float step=std::exp2(std::ceil(std::log2(std::max(hi-lo,1e-6f)/255.f)));
        if(packed) {put(b+j,lo); put(b+j+3,step);}
        for(unsigned c=0;c<8;c++) {
            if(!packed) {put(b+j*8+c,low[c]); put(b+24+j*8+c,high[c]); continue;}
            unsigned a=unsigned(std::clamp(std::floor((low[c]-lo)/step),0.f,255.f));
            unsigned z=unsigned(std::clamp(std::ceil((high[c]-lo)/step),0.f,255.f));
            words[b+6+j*2+c/4]|=a<<(8*(c%4));
            words[b+12+j*2+c/4]|=z<<(8*(c%4));
        }
    }
    words[0]=stride;
    std::fprintf(stderr,"shadow8_bytes=%zu build_ms=%.4f\n",words.size()*4,
        std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count());
    return words;
}
}
