#pragma once
#include "rt.hpp"
#include <algorithm>
#include <tuple>

namespace rt {
// Adjacency is keyed by both endpoints. A repeated point alone cannot
// establish a continuous sheet. Seams with duplicated OBJ indices weld.
inline void buildClothEdges(Scene& scene) {
    scene.clothEdges.clear();
    if(std::none_of(scene.materials.begin(),scene.materials.end(),
                    [](const Material& m){ return m.detail==18; })) return;
    using Point=std::array<double,3>;
    auto key=[](Vec p)->Point {
        return {std::round(p.x*1e7),std::round(p.y*1e7),std::round(p.z*1e7)};
    };
    struct Edge { Point a,b; int material,face,side; bool reverse; };
    std::vector<Edge> edges;
    for(int i=0;i<int(scene.primitives.size());++i) {
        const auto& p=scene.primitives[i];
        if(p.shape!=Shape::Triangle || scene.materials[p.material].detail!=18) continue;
        Point v[]={key(p.p),key(p.p+p.u),key(p.p+p.v)};
        if(v[0]==v[1] || v[1]==v[2] || v[2]==v[0]) continue;
        for(int j=0;j<3;++j) {
            Point a=v[(j+1)%3],b=v[(j+2)%3];
            edges.push_back({std::min(a,b),std::max(a,b),p.material,i,j,b<a});
        }
    }
    auto order=[](const Edge& e){ return std::tie(e.material,e.a,e.b); };
    std::sort(edges.begin(),edges.end(),[&](const Edge& a,const Edge& b){return order(a)<order(b);});
    for(size_t i=0,j;i<edges.size();i=j) {
        j=i+1;
        while(j<edges.size() && order(edges[j])==order(edges[i])) ++j;
        if(j-i!=2) continue; // boundary or nonmanifold
        const auto& a=edges[i]; const auto& b=edges[i+1];
        if(a.reverse==b.reverse) continue;
        const auto& p=scene.primitives[a.face]; const auto& q=scene.primitives[b.face];
        if(!(dot(unit(cross(p.u,p.v)),unit(cross(q.u,q.v)))>.8)) continue;
        scene.clothEdges[a.face][a.side]=b.face+1;
        scene.clothEdges[b.face][b.side]=a.face+1;
    }
}

// Intersect the displacement with the first crossed edge. Rotate the
// remainder around the hinge using the shortest rotation between normals.
inline void walkCloth(const Scene& s,Vec& point,int& face,Vec target) {
    int id=face;
    Vec start=point;
    for(int step=0;step<=6;++step) {
        const auto& f=s.primitives[id];
        Vec n=cross(f.u,f.v);
        double area=length(n);
        if(!(area>1e-15)) return;
        n=n/area;
        auto weights=[&](Vec p) {
            double u=dot(cross(p-f.p,f.v),n), v=dot(cross(f.u,p-f.p),n);
            return Vec{area-u-v,u,v};
        };
        Vec end=weights(target);
        if(end.x>=0 && end.y>=0 && end.z>=0) {
            point=target-n*dot(target-f.p,n);
            face=id;
            return;
        }
        auto it=s.clothEdges.find(id);
        if(step==6 || it==s.clothEdges.end()) return;
        Vec begin=weights(start);
        int edge=-1; double fraction=2;
        for(int k=0;k<3;++k) if(end[k]<0) {
            double a=std::max(0.,begin[k]), t=a/(a-end[k]);
            if(t<fraction) { edge=k; fraction=t; }
        }
        if(edge<0 || !it->second[edge]) return;
        id=it->second[edge]-1;
        const auto& next=s.primitives[id];
        Vec nn=unit(cross(next.u,next.v));
        Vec axis=cross(n,nn);
        start=start+(target-start)*fraction;
        Vec rest=target-start, turn=cross(axis,rest);
        target=start+rest+turn+cross(axis,turn)/(1+dot(n,nn));
    }
}
}
