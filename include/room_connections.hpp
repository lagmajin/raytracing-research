#pragma once
#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <future>
#include <stdexcept>

namespace room_connections {
using namespace rt;
struct Rect {
    int axis;
    double plane,lo[2],hi[2];
};
struct Range { double lo[3],hi[3]; };
inline Vec fp(Vec a) { return {float(a.x),float(a.y),float(a.z)}; }
inline Range bounds(const Primitive& p) {
    Range r{};
    for(int j=0;j<3;++j) {
        double a=p.p[j],b=a+p.u[j],c=a+p.v[j],d=p.shape==Shape::Quad?b+p.v[j]:a;
        r.lo[j]=std::min({a,b,c,d})-.0005;
        r.hi[j]=std::max({a,b,c,d})+.0005;
    }
    return r;
}

// Two actual triangles must cover opposite halves of the same rectangle.
// Only exact FP32 AS vertex coordinates count, never a fitted plane.
inline bool rect(const Vec* v,Rect& out) {
    for(int axis=0;axis<3;++axis) {
        Rect r{axis,v[0][axis],{1e9,1e9},{-1e9,-1e9}};
        bool flat=true;
        for(int j=0;j<6;++j) {
            if(v[j][axis]!=r.plane) {flat=false;break;}
            for(int k=0;k<2;++k) {
                double x=v[j][(axis+1+k)%3];
                r.lo[k]=std::min(r.lo[k],x);
                r.hi[k]=std::max(r.hi[k],x);
            }
        }
        if(!flat || r.hi[0]-r.lo[0]<.01 || r.hi[1]-r.lo[1]<.01) continue;
        unsigned mask[2]{};
        for(int j=0;j<6;++j) {
            unsigned corner=0;
            for(int k=0;k<2;++k) {
                double x=v[j][(axis+1+k)%3];
                if(x==r.hi[k]) corner|=1u<<k;
                else if(x!=r.lo[k]) return false;
            }
            mask[j/3]|=1u<<corner;
        }
        unsigned common=mask[0]&mask[1];
        if((mask[0]|mask[1])==15 && (common==6 || common==9)) {
            out=r;
            return true;
        }
    }
    return false;
}

inline bool blocked(const Range& receiver,const Range& lamp,const Rect& w) {
    int j=w.axis;
    bool forward=lamp.hi[j]<w.plane-.0002 && receiver.lo[j]>w.plane+.0002;
    bool backward=lamp.lo[j]>w.plane+.0002 && receiver.hi[j]<w.plane-.0002;
    if(!forward && !backward) return false;
    double a=forward?w.plane-lamp.hi[j]:lamp.lo[j]-w.plane;
    double b=forward?w.plane-lamp.lo[j]:lamp.hi[j]-w.plane;
    double c=forward?receiver.lo[j]-w.plane:w.plane-receiver.hi[j];
    double d=forward?receiver.hi[j]-w.plane:w.plane-receiver.lo[j];
    // Convex combination lamp + t*(receiver-lamp), t in [a/(a+d), b/(b+c)].
    for(int k=0;k<2;++k) {
        int u=(j+k+1)%3;
        double l=w.lo[k]+.0005,h=w.hi[k]-.0005;
        double x=lamp.lo[u]-l,y=receiver.lo[u]-l;
        if(d*x+a*y<=0 || c*x+b*y<=0) return false;
        x=h-lamp.hi[u]; y=h-receiver.hi[u];
        if(d*x+a*y<=0 || c*x+b*y<=0) return false;
    }
    return true;
}

// Four vertical panels form a tube. If every connection would leave its
// bottom outside the opening, every such segment first crosses a side.
inline bool enclosure(const std::vector<Rect>& walls,const Range& lamp,Range& tube) {
    for(auto& z:walls) {
        if(z.axis!=2 || !(z.lo[0]<lamp.lo[0] && z.hi[0]>lamp.hi[0] &&
            z.lo[1]<lamp.lo[1] && z.hi[1]>lamp.hi[1] && z.plane<lamp.lo[2])) continue;
        for(auto& x:walls) {
            if(x.axis!=0 || x.plane!=z.lo[0] || x.lo[0]!=z.lo[1] || x.hi[0]!=z.hi[1] ||
                x.lo[1]!=z.plane || x.hi[1]<=lamp.hi[2]) continue;
            auto opposite=[&](const Rect& a,double plane) {
                return std::any_of(walls.begin(),walls.end(),[&](const Rect& b) {
                    return b.axis==a.axis && b.plane==plane && b.lo[0]==a.lo[0] &&
                           b.lo[1]==a.lo[1] && b.hi[0]==a.hi[0] && b.hi[1]==a.hi[1];
                });
            };
            if(opposite(x,z.hi[0]) && opposite(z,x.hi[1])) {
                tube={{z.lo[0],z.lo[1],z.plane},{z.hi[0],z.hi[1],x.hi[1]}};
                return true;
            }
        }
    }
    return false;
}
inline bool outside(const Range& r,const Range& lamp,const Range& tube) {
    if(r.hi[1]>=tube.lo[1]-.001) return false;
    double a=lamp.lo[1]-tube.lo[1], b=tube.lo[1]-r.lo[1];
    for(int k:{0,2}) {
        double l=tube.lo[k]-.0005,h=tube.hi[k]+.0005;
        if(a*(r.lo[k]-h)>b*(h-lamp.lo[k]) || a*(l-r.hi[k])>b*(lamp.hi[k]-l)) return true;
    }
    return false;
}

inline void validate(const Scene& s,size_t lights) {
    if(!lights || lights>16 || s.hasLinks() || s.medium.enabled || s.hasEnv())
        throw std::runtime_error("connection profile requires 1..16 plain area lights and black environment");
    if(std::any_of(s.materials.begin(),s.materials.end(),[](const auto& m){return m.kind==Kind::Unlit;}))
        throw std::runtime_error("connection profile cannot bound unlit emission");
}

inline void appendRecord(std::vector<float>& records,const Range& lamp,const Range& tube) {
    // Six bounds for the terminal ray and six for the four-sided shade.
    for(const auto& box:{lamp,tube}) {
        for(double v:box.lo) records.push_back(float(v));
        for(double v:box.hi) records.push_back(float(v));
    }
}

inline std::vector<uint32_t> build(const Scene& s,const std::vector<int>& order,
                                    std::vector<float>* records=nullptr) {
    auto start=std::chrono::steady_clock::now();
    validate(s,order.size());
    std::vector<Rect> walls;
    Vec v[6]{};
    bool previous=false;
    auto append=[&](Vec a,Vec b,Vec c) {
        v[3]=fp(a);v[4]=fp(b);v[5]=fp(c);
        Rect r{};
        if(previous && rect(v,r)) walls.push_back(r);
        std::copy_n(v+3,3,v);
        previous=true;
    };
    for(const auto& p:s.primitives) {
        if(p.shape==Shape::Sphere) throw std::runtime_error("connection profile requires triangle geometry");
        append(p.p,p.p+p.u,p.p+p.v);
        if(p.shape==Shape::Quad) append(p.p+p.u,p.p+p.u+p.v,p.p+p.v);
    }
    std::vector<uint32_t> masks(s.primitives.size());
    struct Test { Range lamp,tube; bool enclosed; std::vector<Rect> panels; };
    std::vector<Test> tests;
    for(size_t i=0;i<order.size();++i) {
        const auto& src=s.primitives.at(order[i]);
        Range lamp=bounds(src);
        auto score=[&](const Rect& w) {
            double dist=0,area=1;
            for(int k=0;k<3;++k) {
                int j=(k+1+w.axis)%3;
                double l=k==2?w.plane:w.lo[k], h=k==2?w.plane:w.hi[k];
                double t=std::max({l-lamp.hi[j],lamp.lo[j]-h,0.});
                dist+=t*t;
                if(k<2) area*=h-l;
            }
            return area/(.001+dist);
        };
        auto limit=std::min<size_t>(12,walls.size());
        std::partial_sort(walls.begin(),walls.begin()+limit,walls.end(),
            [&](const Rect& x,const Rect& y){return score(x)>score(y);});
        Test test{};
        test.lamp=lamp;
        test.enclosed=enclosure(walls,lamp,test.tube);
        if(records) appendRecord(*records,lamp,test.tube);
        test.panels.assign(walls.begin(),walls.begin()+limit);
        tests.push_back(std::move(test));
    }
    auto bounded=[](const Range& r) {
        for(int k=0;k<3;++k) if(!(r.lo[k]>=-16 && r.hi[k]<=16)) return false;
        return true;
    };
    auto process=[&](size_t from,size_t end) {
        size_t rejected=0;
        for(size_t j=from;j<end;++j) {
            const Range r=bounds(s.primitives[j]);
            if(!bounded(r)) continue;
            for(size_t i=0;i<tests.size();++i) {
                const auto& test=tests[i];
                if(j==size_t(order[i]) || !bounded(test.lamp)) continue;
                if((test.enclosed && outside(r,test.lamp,test.tube)) ||
                   std::any_of(test.panels.begin(),test.panels.end(),[&](const Rect& w){
                       return blocked(r,test.lamp,w);
                   })) {
                    masks[j]|=1u<<i;
                    ++rejected;
                }
            }
        }
        return rejected;
    };
    std::vector<std::future<size_t>> jobs;
    size_t workers=std::min<size_t>(8,1+masks.size()/32768);
    for(size_t i=1;i<workers;++i)
        jobs.push_back(std::async(std::launch::async,process,masks.size()*i/workers,masks.size()*(i+1)/workers));
    size_t rejected=process(0,masks.size()/workers);
    for(auto& job:jobs) rejected+=job.get();
    auto all=std::count(masks.begin(),masks.end(),(1u<<order.size())-1);
    std::cout<<"connection_walls="<<walls.size()<<" tubes="<<std::count_if(tests.begin(),tests.end(),[](auto& t){return t.enclosed;})
             <<" rejected_pairs="<<rejected
             <<" total_pairs="<<order.size()*masks.size()<<" fully_blocked="<<all
             <<" connection_ms="<<std::chrono::duration<double,std::milli>(
                std::chrono::steady_clock::now()-start).count()<<'\n';
    return masks;
}
}
