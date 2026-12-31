#pragma once
#include <algorithm>
#include <array>
#include <iterator>
#include <cmath>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <vector>

namespace wave_studio {
using FiberVec=std::array<double,3>;
inline double fiberDot(FiberVec a,FiberVec b) {
    return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
}
inline FiberVec fiberUnit(FiberVec a) {
    double len=std::sqrt(fiberDot(a,a));
    if(len<1e-15) return {0,0,1};
    for(auto& x:a) x/=len;
    return a;
}
inline FiberVec fiberCross(FiberVec a,FiberVec b) {
    return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};
}

struct FiberFrame {
    // Local to world. Only traversal uses this frame. The actual cylinder
    // test and shading keep the original world-space records and ray t.
    float m[3][4]{};
    unsigned end=0;
    std::array<float,6> bounds(const float* p,const float* u,const float* v) const {
        std::array<float,6> b{};
        const double radius=std::hypot(double(u[0]),double(u[1]),double(u[2]));
        double scale=1;
        for(int j=0;j<3;++j) scale=std::max(scale,std::abs(double(p[j]))+std::abs(double(v[j])));
        const double pad=radius+2e-6*(scale+radius);
        for(int k=0;k<3;++k) {
            double start=0,delta=0;
            for(int j=0;j<3;++j) {
                start+=(double(p[j])-m[j][3])*m[j][k];
                delta+=double(v[j])*m[j][k];
            }
            b[k]=float(std::min(start,start+delta)-pad);
            b[k+3]=float(std::max(start,start+delta)+pad);
        }
        return b;
    }
};

// Partition each spatial leaf by unoriented strand tangent. Farthest-first
// seeds and sign-aligned means keep opposite tangents in the same bundle.
template<class It,class Axis,class Center>
std::vector<FiberFrame> orientStrands(It first,std::vector<unsigned>& sizes,Axis axis,Center center) {
    const char* value=std::getenv("RT_FIBER_FOREST");
    if(!value) return {};
    std::string mode=value;
    bool rotate=mode!="directions";
    if(rotate && mode!="rotate" && mode!="oriented" && mode!="oriented2" && mode!="oriented8" && mode!="oriented16") return {};
    if(std::getenv("RT_STUDIO_LOCAL") && std::string(std::getenv("RT_STUDIO_LOCAL"))=="compare-hits")
        throw std::runtime_error("Paired hit diagnostics require a common instance frame");
    unsigned groups=mode=="rotate"?1:mode=="oriented2"?2:mode=="oriented16"?16:mode=="oriented8"?8:4;
    std::vector<unsigned> batches;
    std::vector<FiberFrame> frames;
    unsigned offset=0;
    for(unsigned n:sizes) {
        auto it=first+offset;
        std::vector<FiberVec> dirs(n);
        std::vector<unsigned> labels(n);
        std::array<FiberVec,16> centers{};
        for(unsigned i=0;i<n;++i) dirs[i]=fiberUnit(axis(it[i]));
        centers[0]=dirs[0];
        for(unsigned k=1;k<groups;++k) {
            double best=2;
            for(auto d:dirs) {
                double score=0;
                for(unsigned j=0;j<k;++j) score=std::max(score,std::abs(fiberDot(d,centers[j])));
                if(score<best) {best=score;centers[k]=d;}
            }
        }
        for(int step=0;step<4;++step) {
            std::array<FiberVec,16> sums{};
            for(unsigned i=0;i<n;++i) {
                unsigned label=0;
                double best=0;
                for(unsigned j=0;j<groups;++j) {
                    double score=fiberDot(dirs[i],centers[j]);
                    if(std::abs(score)>std::abs(best)) {best=score;label=j;}
                }
                labels[i]=label;
                for(int k=0;k<3;++k) sums[label][k]+=(best<0?-1:1)*dirs[i][k];
            }
            for(unsigned j=0;j<groups;++j) if(fiberDot(sums[j],sums[j])>0) centers[j]=fiberUnit(sums[j]);
        }
        using Record=typename std::iterator_traits<It>::value_type;
        std::vector<Record> sorted;
        sorted.reserve(n);
        for(unsigned j=0;j<groups;++j) {
            unsigned count=0;
            FiberVec origin{};
            for(unsigned i=0;i<n;++i) if(labels[i]==j) {
                sorted.push_back(it[i]);
                for(int k=0;k<3;++k) origin[k]+=center(it[i],k);
                ++count;
            }
            if(!count) continue;
            batches.push_back(count);
            offset+=count;
            if(!rotate) continue;
            auto z=centers[j];
            auto x=fiberUnit(fiberCross(z,std::abs(z[2])<.8?FiberVec{0,0,1}:FiberVec{0,1,0}));
            auto y=fiberCross(z,x);
            FiberFrame frame;
            frame.end=offset;
            for(int k=0;k<3;++k) {
                frame.m[k][0]=float(x[k]);frame.m[k][1]=float(y[k]);
                frame.m[k][2]=float(z[k]);frame.m[k][3]=float(origin[k]/count);
            }
            frames.push_back(frame);
        }
        std::copy(sorted.begin(),sorted.end(),it);
    }
    sizes.swap(batches);
    return frames;
}
}
