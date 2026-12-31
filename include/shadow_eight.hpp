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
// Four discrete frames shared by all eight lanes of a node. Only the
// broad phase is transformed. Triangle tests stay in world coordinates.
inline Vec shadowFrame(Vec v,unsigned code) {
    constexpr double k=0.7071067811865475244;
    switch(code) {
        case 1:return {(v.x+v.y)*k,(v.y-v.x)*k,v.z};
        case 2:return {(v.x+v.z)*k,v.y,(v.z-v.x)*k};
        case 3:return {v.x,(v.y+v.z)*k,(v.z-v.y)*k};
        default:return v;
    }
}
inline std::vector<uint32_t> shadowEight(const Scene& s,bool cpu=false) {
    const auto start=std::chrono::steady_clock::now();
    struct Face { Vec p,u,v; double area; unsigned id; Vec center() const {return p+(u+v)*(1./3.);} };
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
    const char* mode=std::getenv(cpu?"RT_CPU_SHADOW8":"RT_SHADOW8");
    if(!mode) return {};
    const bool packed=mode[0]=='q';
    const bool reinsert=mode[0]=='r'||mode[0]=='b';
    const bool dobb=mode[0]=='d'||mode[0]=='b';
    const unsigned stride=packed?18:48;
    std::vector<uint32_t> words(1+9*stride+64*9);
    if(!s.opacityPixels.empty()) return words;
    for(unsigned id=0;id<s.primitives.size();++id) {
        const auto& p=s.primitives[id];
        if(p.shape==Shape::Sphere || s.materials[p.material].kind!=Kind::Diffuse) continue;
        double a=length(cross(p.u,p.v));
        add({p.p,p.u,p.v,a,id});
        if(p.shape==Shape::Quad) add({p.p+p.u+p.v,p.u*(-1.),p.v*(-1.),a,id});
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
    auto area=[&](int begin,int count,unsigned code) {
        double lo[3]={INFINITY,INFINITY,INFINITY}, hi[3]={-INFINITY,-INFINITY,-INFINITY};
        for(int i=begin;i<begin+count;++i) {
            const Face& f=faces[i];
            for(Vec p:{f.p,f.p+f.u,f.p+f.v}) {
                Vec q=shadowFrame(p,code);
                for(int j=0;j<3;++j) {
                    lo[j]=std::min(lo[j],q[j]); hi[j]=std::max(hi[j],q[j]);
                }
            }
        }
        double x=hi[0]-lo[0],y=hi[1]-lo[1],z=hi[2]-lo[2];
        return x*y+y*z+z*x;
    };
    // A fixed fanout requires a compensating reinsertion. Swap a pair of
    // leaves only if their parents' combined surface area decreases.
    unsigned moves=0,rotated=0,frames[9]{};
    if(reinsert) for(int i=0;i<64;++i) {
        int best=i;
        double gain=0;
        for(int j=0;j<64;++j) {
            int a=i&~7,b=j&~7;
            if(a==b) continue;
            double before=area(a,8,0)+area(b,8,0);
            std::swap(faces[i],faces[j]);
            double delta=before-(area(a,8,0)+area(b,8,0));
            std::swap(faces[i],faces[j]);
            if(delta>gain) { gain=delta; best=j; }
        }
        if(i!=best) { std::swap(faces[i],faces[best]); ++moves; }
    }
    if(dobb) {
        for(unsigned n=0;n<9;++n) {
            double best=INFINITY;
            for(unsigned code=0;code<4;++code) {
                double cost=0;
                for(int c=0;c<8;++c)
                    cost+=area(n?(n-1)*8+c:c*8,n?1:8,code);
                if(cost<best) { best=cost; frames[n]=code; }
            }
            rotated+=frames[n]!=0;
        }
        words.insert(words.end(),frames,frames+9);
    }
    if(cpu) for(auto& f:faces) words.push_back(f.id);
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
                for(Vec point:{a.p,a.p+a.u,a.p+a.v}) {
                    double v=shadowFrame(point,frames[node])[j];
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
    words[0]=dobb?49:stride;
    std::fprintf(stderr,"shadow8_moves=%u rotated=%u ",moves,rotated);
    std::fprintf(stderr,"shadow8_bytes=%zu build_ms=%.4f\n",words.size()*4,
        std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count());
    return words;
}
}
