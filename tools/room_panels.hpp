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
} // namespace room_panels
