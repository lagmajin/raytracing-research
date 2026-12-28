#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

// Optional static-room pilot. Find two triangles sharing a diagonal with
// opposite corners in the YZ projection. A missing panel only costs time.
namespace room_panels {
struct Panel {
    float x, loY, loZ, hiY, hiZ, error;
};
template<class Vertex>
bool candidate(const Vertex* v, Panel& p) {
    auto a=v[0].position;
    float xmin=a[0], xmax=a[0], ymin=a[1], ymax=a[1], zmin=a[2], zmax=a[2];
    for(int i=1;i<6;++i) {
        auto b=v[i].position;
        xmin=std::min(xmin,b[0]); xmax=std::max(xmax,b[0]);
        if(xmax-xmin>0.000004f) return false;
        ymin=std::min(ymin,b[1]); ymax=std::max(ymax,b[1]);
        zmin=std::min(zmin,b[2]); zmax=std::max(zmax,b[2]);
    }
    if(ymax-ymin<.01f || zmax-zmin<.01f) return false;
    unsigned masks[2]={};
    const float* corners[4]={};
    for(int i=0;i<6;++i) {
        auto b=v[i].position;
        for(int c=0;c<3;++c) if(!(std::abs(b[c])<=16.f)) return false;
        unsigned j=unsigned(b[1]-ymin>ymax-b[1])+2u*unsigned(b[2]-zmin>zmax-b[2]);
        if(std::abs(b[1]-(j&1?ymax:ymin))>.00001f ||
           std::abs(b[2]-(j&2?zmax:zmin))>.00001f) return false;
        if(corners[j] && !std::equal(b,b+3,corners[j])) return false;
        corners[j]=b;
        masks[i/3]|=1u<<j;
    }
    auto common=masks[0]&masks[1];
    if((masks[0]|masks[1])!=15 || (common!=9 && common!=6)) return false;
    p={xmin,ymin,zmin,ymax,zmax,xmax-xmin+.00001f};
    return true;
}

template<class Vertex,class Light>
size_t select(const std::vector<Vertex>& vertices,std::vector<Light>& lights,float eyeX) {
    std::vector<float> scores(lights.size());
    for(size_t t=0;t+6<=vertices.size();t+=3) {
        Panel p;
        if(!candidate(&vertices[t],p)) continue;
        for(size_t i=0;i<lights.size();++i) {
            auto& l=lights[i];
            if(l.meta[3]) continue; // photometry owns axis
            const auto c=l.positionArea;
            float dx=p.x-c[0];
            if(dx*(eyeX-p.x)<=0 || std::abs(dx)<.02f || std::abs(dx)>.65f) continue;
            if(c[2]<=p.loZ || c[2]>=p.hiZ || c[1]<=p.loY || c[1]>=p.hiY) continue;
            float score=(p.hiZ-p.loZ)*(p.hiY-p.loY)/(dx*dx);
            if(score<=scores[i]) continue;
            scores[i]=score;
            l.normal[3]=p.x;
            l.axis[0]=p.loY; l.axis[1]=p.loZ; l.axis[2]=p.hiY; l.axis[3]=p.hiZ;
            l.emission[3]=p.error;
        }
    }
    return std::count_if(scores.begin(),scores.end(),[](float s){return s>0;});
}
// Only exact axis-aligned rectangle pairs. Require the four side walls
// to share the same slab limits, including all vertical corner seams.
struct Wall {
    float plane, lo, hi, bottom, top;
    int axis;
};

template<class Vertex>
bool wall(const Vertex* v, Wall& w) {
    const auto a=v[0].position;
    int axis=a[0]==v[1].position[0] && a[0]==v[2].position[0] ? 0 : 2;
    int u=2-axis;
    if(a[axis]!=v[1].position[axis] || a[axis]!=v[2].position[axis]) return false;
    w={a[axis],a[u],a[u],a[1],a[1],axis};
    for(int i=0;i<6;++i) {
        auto b=v[i].position;
        if(b[axis]!=w.plane || !(std::abs(b[1])<=16 && std::abs(b[u])<=16 && std::abs(w.plane)<=16)) return false;
        w.lo=std::min(w.lo,b[u]); w.hi=std::max(w.hi,b[u]);
        w.bottom=std::min(w.bottom,b[1]); w.top=std::max(w.top,b[1]);
    }
    if(w.hi-w.lo<.01f || w.top-w.bottom<.01f) return false;
    unsigned mask[2]={};
    for(int i=0;i<6;++i) {
        auto b=v[i].position;
        if((b[u]!=w.lo && b[u]!=w.hi) || (b[1]!=w.bottom && b[1]!=w.top)) return false;
        mask[i/3]|=1u<<((b[u]==w.hi)+2*(b[1]==w.top));
    }
    unsigned shared=mask[0]&mask[1];
    return (mask[0]|mask[1])==15 && (shared==6 || shared==9);
}

template<class Vertex,class Light>
size_t openings(const std::vector<Vertex>& vertices,std::vector<Light>& lights) {
    size_t count=0;
    for(size_t t=0;t+6<=vertices.size();t+=3) {
        Wall w;
        if(!wall(&vertices[t],w)) continue;
        if(w.axis==2 && w.hi-w.lo>1 && w.top-w.bottom>1 && t+12<=vertices.size()) {
            Wall other;
            if(wall(&vertices[t+6],other) && other.axis==2 && std::abs(w.plane-other.plane)<.000004f) {
                auto left=w.lo<other.lo?w:other, right=w.lo<other.lo?other:w;
                float width=std::min(left.hi-left.lo,right.hi-right.lo);
                float low=std::max(left.bottom,right.bottom), high=std::min(left.top,right.top);
                for(auto& l:lights) {
                    auto c=l.positionArea;
                    if(l.meta[3] || l.emission[3]!=0 || width<1 || !(c[0]>left.hi && c[0]<right.lo &&
                       c[1]>low && c[1]<high && c[2]<w.plane-.02f && c[2]>w.plane-1.f)) continue;
                    l.normal[3]=w.plane; l.emission[3]=width;
                    l.axis[0]=left.hi; l.axis[1]=right.lo; l.axis[2]=low; l.axis[3]=high;
                    ++count;
                }
            }
        }
        if(t+24>vertices.size() || w.axis!=2) continue;
        Wall x,z,y;
        if(!wall(&vertices[t+6],x) || x.axis!=0 || !wall(&vertices[t+12],z) || z.axis!=2 ||
           !wall(&vertices[t+18],y) || y.axis!=0) continue;
        if(w.bottom!=x.bottom || w.bottom!=z.bottom || w.bottom!=y.bottom ||
           w.top!=x.top || w.top!=z.top || w.top!=y.top ||
           w.lo!=z.lo || w.hi!=z.hi || x.lo!=y.lo || x.hi!=y.hi ||
           w.lo!=std::min(x.plane,y.plane) || w.hi!=std::max(x.plane,y.plane) ||
           x.lo!=std::min(w.plane,z.plane) || x.hi!=std::max(w.plane,z.plane)) continue;
        for(auto& l:lights) {
            auto c=l.positionArea;
            if(l.meta[3] || l.emission[3]!=0 || !(c[0]>w.lo && c[0]<w.hi && c[2]>x.lo &&
               c[2]<x.hi && c[1]>w.bottom && c[1]<w.top)) continue;
            l.normal[3]=w.bottom; l.emission[3]=w.bottom-w.top;
            l.axis[0]=w.lo; l.axis[1]=x.lo; l.axis[2]=w.hi; l.axis[3]=x.hi;
            ++count;
        }
    }
    return count;
}
} // namespace room_panels
