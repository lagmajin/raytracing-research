#pragma once
#include "rt.hpp"
#include <algorithm>
#include <tuple>
#include <string_view>

namespace rt {
inline bool sameClothObject(const Scene& s,int a,int b) {
    return s.primitiveObjects.empty() || s.primitiveObjects[a]==s.primitiveObjects[b];
}

// For normals with projection > 1/2 on the same signed axis, the mutual
// dot product exceeds -1/2. The rear-face cutoff is -0.8. Decline to
// certify poorly conditioned or extreme triangles in the FP32 path.
inline void classifyCloth(Scene& scene) {
    scene.clothNormalMask.assign(scene.materials.size(),0);
    scene.clothMultipleObjects.assign(scene.materials.size(),false);
    if(std::none_of(scene.materials.begin(),scene.materials.end(),
                    [](const Material& m){return m.detail==15 || m.detail==18;})) return;
    std::vector<int> first(scene.materials.size(),-1);
    for(size_t i=0;i<scene.primitives.size();++i) {
        const auto& p=scene.primitives[i];
        const int m=p.material;
        if(p.shape==Shape::Sphere || (scene.materials[m].detail!=15 && scene.materials[m].detail!=18)) continue;
        if(first[m]<0) {
            first[m]=int(i);
            scene.clothNormalMask[m]=63;
        } else if(!sameClothObject(scene,first[m],int(i))) scene.clothMultipleObjects[m]=true;
        if(!scene.clothNormalMask[m]) continue;
        Vec n=cross(p.u,p.v);
        double area=length(n);
        if(!(area>1e-15 && area<1e15 && area>1e-3*length(p.u)*length(p.v)
             && length(p.u)<1e18 && length(p.v)<1e18)) {
            scene.clothNormalMask[m]=0;
            continue;
        }
        unsigned mask=0;
        for(int k=0;k<3;++k) {
            if(n[k]>.51*area) mask|=1u<<k;
            if(n[k]<-.51*area) mask|=8u<<k;
        }
        scene.clothNormalMask[m]&=uint8_t(mask);
    }
}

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
    // A contact between different scene objects is not a sewn seam.
    // Keep unnamed geometry compatible and allow one sheet across OBJ files.
    auto order=[&](const Edge& e) {
        std::string_view object;
        if(size_t(e.face)<scene.primitiveObjects.size()) object=scene.primitiveObjects[e.face];
        return std::tuple<int,const Point&,const Point&,std::string_view>(e.material,e.a,e.b,object);
    };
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
    constexpr int maxEdges=48; // keep in sync with walkCloth in pathtrace.hlsl
    Vec start=point, previousNormal{};
    int previousFace=-1;
    for(int step=0;step<=maxEdges;++step) {
        const auto& f=s.primitives[id];
        Vec n=cross(f.u,f.v);
        double area=length(n);
        if(!(area>1e-15)) return;
        n=n/area;
        // Rotate on arrival so each visited triangle needs just one normal.
        if(step) {
            Vec axis=cross(previousNormal,n);
            Vec rest=target-start, turn=cross(axis,rest);
            target=start+rest+turn+cross(axis,turn)/(1+dot(previousNormal,n));
        }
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
        if(step==maxEdges || it==s.clothEdges.end()) return;
        Vec begin=weights(start);
        int edge=-1; double fraction=2;
        for(int k=0;k<3;++k) if(end[k]<0) {
            double a=std::max(0.,begin[k]), t=a/(a-end[k]);
            if(t<fraction) { edge=k; fraction=t; }
        }
        if(edge<0 || !it->second[edge]) return;
        int next=it->second[edge]-1;
        if(next==previousFace) return; // numerical recrossing at a seam
        previousFace=id;
        previousNormal=n;
        id=next;
        start=start+(target-start)*fraction;
    }
}
}
