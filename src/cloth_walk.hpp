#pragma once
#include "rt.hpp"
#include <algorithm>
#include <tuple>
#include <string_view>
#include <future>
#include <thread>

namespace rt {
inline bool sameClothObject(const Scene& s,int a,int b) {
    return s.primitiveObjects.empty() || s.primitiveObjects[a]==s.primitiveObjects[b];
}

// For normals with projection > 1/2 on the same signed axis, the mutual
// dot product exceeds -1/2. The rear-face cutoff is -0.8. Decline to
// certify poorly conditioned or extreme triangles in the FP32 path.
inline uint8_t clothAxisMask(const Primitive& p) {
    Vec n=cross(p.u,p.v);
    double area=length(n);
    if(!(area>1e-15 && area<1e15 && area>1e-3*length(p.u)*length(p.v)
         && length(p.u)<1e18 && length(p.v)<1e18)) {
        return 0;
    }
    unsigned mask=0;
    for(int k=0;k<3;++k) {
        if(n[k]>.51*area) mask|=1u<<k;
        if(n[k]<-.51*area) mask|=8u<<k;
    }
    return uint8_t(mask);
}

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
        scene.clothNormalMask[m]&=clothAxisMask(p);
    }
}

// Temporary per-material BVH. Euclidean distance between boxes is
// a lower bound on the distance between every pair of points in two faces.
// A shared axis bit also rules out the required opposing normals.
inline void boundClothRear(Scene& scene) {
    struct Face { Box box; int id; uint8_t mask; Vec normal; };
    struct Node { Box box; size_t begin,end,left=0,right=0; uint8_t common=63; };
    scene.clothRearMM.clear();
    std::unordered_map<int,std::vector<Face>> groups;
    for(size_t i=0;i<scene.primitives.size();++i) {
        const auto& p=scene.primitives[i];
        auto detail=scene.materials[p.material].detail;
        if((detail!=15 && detail!=18) || p.shape==Shape::Sphere || scene.clothNormalMask[p.material]) continue;
        Box box=p.bounds();
        for(int k=0;k<3;++k)
            if(!std::isfinite(box.lo[k]) || !std::isfinite(box.hi[k]) ||
               std::max(std::abs(box.lo[k]),std::abs(box.hi[k]))>1e8) return;
        auto mask=clothAxisMask(p);
        groups[p.material].push_back({box,int(i),mask,mask ? unit(cross(p.u,p.v)) : Vec{}});
    }
    if(groups.empty()) return;
    scene.clothRearMM.assign(scene.primitives.size(),0);
    for(auto& group:groups) {
        auto& faces=group.second;
        std::vector<Node> tree;
        auto build=[&](auto&& self,size_t begin,size_t end)->size_t {
            Node node{};
            node.begin=begin; node.end=end;
            for(size_t i=begin;i<end;++i) {
                node.box.add(faces[i].box);
                node.common&=faces[i].mask;
            }
            size_t index=tree.size();
            tree.push_back(node);
            if(end-begin>8) {
                Vec extent=node.box.hi-node.box.lo;
                int axis=extent.y>extent.x ? 1 : 0;
                if(extent.z>extent[axis]) axis=2;
                size_t mid=begin+(end-begin)/2;
                std::nth_element(faces.begin()+begin,faces.begin()+mid,faces.begin()+end,
                    [axis](const Face& a,const Face& b) {
                        return a.box.lo[axis]+a.box.hi[axis]<b.box.lo[axis]+b.box.hi[axis];
                    });
                size_t left=self(self,begin,mid), right=self(self,mid,end);
                tree[index].left=left; tree[index].right=right;
            }
            return index;
        };
        build(build,0,faces.size());
        // Allow 0.1 mm plus a coordinate-scaled FP32 margin. Decline
        // the entire group when the coordinate scale swamps the probe.
        double scale=1;
        for(int k=0;k<3;++k)
            scale=std::max({scale,std::abs(tree[0].box.lo[k]),std::abs(tree[0].box.hi[k])});
        const double guard=.0001+scale*1e-5;
        if(!(guard<.03)) continue;
        auto query=[&](const Face& f) {
            if(!f.mask) return;
            // A tighter leaf bound can keep more nodes alive. On overflow
            // retry with the original pruning order and its own fixed cap.
            // Rear rays travel along the geometric normal. Allow extra
            // component error for FP32 normalization, then account for
            // positional uncertainty BEFORE dividing by a small speed.
            double invSpeed[3];
            for(int k=0;k<3;++k)
                invSpeed[k]=1./(std::abs(f.normal[k])+.002);
            for(bool tight:{true,false}) {
                auto gap=[&](const Box& box) {
                    double d=0, travel=0;
                    for(int k=0;k<3;++k) {
                        double above=box.lo[k]-f.box.hi[k], below=f.box.lo[k]-box.hi[k];
                        // -normal moves away from this box even with component error.
                        if(tight && ((above>guard && f.normal[k]>.002) ||
                                     (below>guard && f.normal[k]<-.002))) return .032+guard;
                        double delta=std::max({0.,above,below});
                        if(tight) travel=std::max(travel,(delta-guard)*invSpeed[k]);
                        d=tight ? d+delta*delta : std::max(d,delta);
                    }
                    return tight ? std::max(std::sqrt(d),travel) : d;
                };
                double best=.032+guard;
                int remaining=128;
                auto visit=[&](auto&& self,size_t index)->void {
                    if(best<guard+.001) return;
                    if(--remaining<0) { best=0; return; }
                    const Node& n=tree[index];
                    if((f.mask&n.common) || gap(n.box)>=best) return;
                    if(n.left) { self(self,n.left); self(self,n.right); return; }
                    for(size_t i=n.begin;i<n.end;++i) {
                        const Face& other=faces[i];
                        if((f.mask&other.mask) || !sameClothObject(scene,f.id,other.id)) continue;
                        double lower=gap(other.box);
                        if(lower>=best) continue;
                        if(other.mask) {
                            // Both cross products passed the conditioning check.
                            // Leave slack against the shader's -0.8 threshold.
                            if(dot(f.normal,other.normal)>-.7) continue;
                            // Each plane independently bounds every point pair.
                            // Take the maximum, since the axes can be correlated.
                            auto planeGap=[&](const Face& plane,const Face& target) {
                                const auto& q=scene.primitives[target.id];
                                double a=dot(q.p-scene.primitives[plane.id].p,plane.normal);
                                double u=dot(q.u,plane.normal),v=dot(q.v,plane.normal);
                                double w=q.shape==Shape::Quad ? u+v : 0.;
                                double lo=a+std::min({0.,u,v,w});
                                // Along -f.normal the source signed distance decreases
                                // and the opposing plane signed distance increases.
                                // Neither face can lie wholly in front of the other.
                                if(tight && lo>guard) return .032+guard;
                                return std::max(lo,-a-std::max({0.,u,v,w}));
                            };
                            lower=std::max(lower,planeGap(f,other));
                            if(tight && lower<best) lower=std::max(lower,planeGap(other,f));
                            if(tight && lower<best) {
                                // A normal ray stays inside the projected source
                                // polygon. Allow lateral drift over the full probe.
                                const auto& src=scene.primitives[f.id];
                                const auto& dst=scene.primitives[other.id];
                                auto separated=[&](Vec edge) {
                                    Vec axis=cross(f.normal,edge);
                                    auto interval=[&](const Primitive& q) {
                                        double u=dot(q.u,axis),v=dot(q.v,axis);
                                        double w=q.shape==Shape::Quad ? u+v : 0.;
                                        return std::pair{std::min({0.,u,v,w}),std::max({0.,u,v,w})};
                                    };
                                    auto x=interval(src),y=interval(dst);
                                    double offset=dot(dst.p-src.p,axis);
                                    double margin=(guard+.004*.03)*length(axis);
                                    return offset+y.first>x.second+margin || offset+y.second<x.first-margin;
                                };
                                if(separated(src.u) || separated(src.v) ||
                                   (src.shape==Shape::Triangle && separated(src.v-src.u))) continue;
                            }
                        }
                        best=std::min(best,lower);
                    }
                };
                visit(visit,0);
                if(remaining<0 && tight) continue;
                scene.clothRearMM[f.id]=uint8_t(std::clamp((best-guard)*1000.,0.,31.));
                break;
            }
        };
        // Independent reads of the finished tree, one output byte per face.
        size_t workers=std::max<size_t>(1,std::min<size_t>({8,faces.size()/4096,
                                                           std::thread::hardware_concurrency()}));
        auto range=[&](size_t worker) {
            size_t end=faces.size()*(worker+1)/workers;
            for(size_t i=faces.size()*worker/workers;i<end;++i) query(faces[i]);
        };
        std::vector<std::future<void>> jobs;
        for(size_t worker=1;worker<workers;++worker)
            jobs.push_back(std::async(std::launch::async,range,worker));
        range(0);
        for(auto& job:jobs) job.get();
    }
}

// Adjacency is keyed by both endpoints. A repeated point alone cannot
// establish a continuous sheet. Seams with duplicated OBJ indices weld.
inline void buildClothEdges(Scene& scene) {
    scene.clothEdges.clear();
    if(std::none_of(scene.materials.begin(),scene.materials.end(),
                    [](const Material& m){ return m.detail==18; })) return;
    std::vector<double> foldCos(scene.materials.size(),.8);
    for(size_t i=0;i<scene.materials.size();++i) {
        int angle=scene.materials[i].clothFoldDegrees;
        if(angle) foldCos[i]=angle==90 ? 0. : std::cos(angle*pi/180.);
    }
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
        double cosine=dot(unit(cross(p.u,p.v)),unit(cross(q.u,q.v)));
        if(!(cosine>foldCos[a.material] ||
             (scene.materials[a.material].clothFoldDegrees && cosine>=foldCos[a.material]-1e-12))) continue;
        scene.clothEdges[a.face][a.side]=b.face+1;
        scene.clothEdges[b.face][b.side]=a.face+1;
    }
}

// The largest directional sigma cannot exceed the Frobenius norm of
// the two scaled unit yarn directions, even for a severely sheared chart.
inline uint16_t clothBudgetWidth(const Material& m) {
    if(!m.clothUvAxes) return std::max(m.clothSigmaUm,m.clothCrossSigmaUm);
    return uint16_t(std::ceil(std::hypot(double(m.clothSigmaUm),double(m.clothCrossSigmaUm))));
}

// Estimate crossings on each connected sheet, so an unrelated coarse
// mesh with the same material cannot dilute a fine sheet's budget.
inline void resolveClothWalkLimits(Scene& s) {
    s.clothWalkByMaterial.clear();
    if(!s.autoClothWalk) return;
    s.clothWalkEdges=48;
    s.clothWalkByMaterial.assign(s.materials.size(),48);
    if(s.clothEdges.empty()) return;
    std::vector<bool> seen(s.primitives.size()),dense(s.primitives.size());
    std::vector<size_t> stack,patchRoots;
    auto visit=[&](size_t root,bool patch) {
        if(seen[root]) return;
        const auto& material=s.materials[s.primitives[root].material];
        const double reach=clothBudgetWidth(material)/312500.; // 3.2 sigma in metres
        stack.push_back(root);
        seen[root]=true;
        double twiceArea=0,sharedLength=0;
        size_t count=0;
        while(!stack.empty()) {
            size_t id=stack.back();
            stack.pop_back();
            ++count;
            const auto& f=s.primitives[id];
            const double area=length(cross(f.u,f.v));
            double perimeter=0;
            const auto& neighbors=s.clothEdges.at(int(id));
            for(int side=0;side<3;++side) if(neighbors[side]) {
                size_t next=size_t(neighbors[side]-1);
                if(patch && !dense[next]) continue;
                perimeter+=length(side==0 ? f.v-f.u : side==1 ? f.v : f.u);
                if(!seen[next]) {
                    seen[next]=true;
                    stack.push_back(next);
                }
            }
            if(!patch && area>0 && reach*perimeter>48*area) {
                dense[id]=true;
                patchRoots.push_back(id);
            }
            twiceArea+=area;
            sharedLength+=perimeter;
        }
        // Avoid promoting a whole material for a few isolated slivers.
        if(patch && count<=48) return;
        if(!(twiceArea>0) || !std::isfinite(twiceArea) || !std::isfinite(sharedLength)) return;
        // Both shared edges and area were counted twice.
        double estimate=reach*sharedLength/twiceArea;
        auto& limit=s.clothWalkByMaterial[s.primitives[root].material];
        limit=std::max(limit,unsigned(std::ceil(std::clamp(estimate,48.,256.))));
        s.clothWalkEdges=std::max(s.clothWalkEdges,limit);
    };
    for(size_t root=0;root<s.primitives.size();++root)
        if(!seen[root] && s.materials[s.primitives[root].material].detail==18 &&
           s.clothEdges.count(int(root))) visit(root,false);
    // Revisit only connected high-density patches. Excluding boundary
    // edges here preserves the estimate of the original fine sheet.
    for(size_t id:patchRoots) seen[id]=false;
    for(size_t id:patchRoots) visit(id,true);
}

// Intersect the displacement with the first crossed edge. Rotate the
// remainder around the hinge using the shortest rotation between normals.
// One transported tangent and the final normal encode the whole sequence
// of hinge rotations, including the twist on non-coplanar paths.
struct ClothFrame {
    Vec n,t;
    Vec from(const ClothFrame& src,Vec v) const {
        return t*dot(src.t,v)+cross(n,t)*dot(cross(src.n,src.t),v)+n*dot(src.n,v);
    }
};

inline void walkCloth(const Scene& s,Vec& point,int& face,Vec target,ClothFrame* frame=nullptr) {
    Vec tangent=frame ? frame->t : Vec{};
    int id=face;
    const int maxEdges=int(s.clothWalkLimit(s.primitives[face].material));
    const int turnDegrees=s.materials[s.primitives[face].material].clothTurnDegrees;
    const double turnCos=turnDegrees ? std::cos(turnDegrees*pi/180.) : -1.;
    Vec start=point, previousNormal{}, entryNormal{};
    int previousFace=-1;
    for(int step=0;step<=maxEdges;++step) {
        const auto& f=s.primitives[id];
        Vec n=cross(f.u,f.v);
        double area=length(n);
        if(!(area>1e-15)) return;
        n=n/area;
        // Compare every visited face with the entry frame, including
        // intermediate faces on paths that eventually turn back.
        if(!step) entryNormal=n;
        else if(turnDegrees && dot(entryNormal,n)<turnCos-1e-6) return;
        // Rotate on arrival so each visited triangle needs just one normal.
        if(step) {
            Vec axis=cross(previousNormal,n);
            Vec rest=target-start, turn=cross(axis,rest);
            target=start+rest+turn+cross(axis,turn)/(1+dot(previousNormal,n));
            if(frame) {
                Vec dt=cross(axis,tangent);
                tangent=tangent+dt+cross(axis,dt)/(1+dot(previousNormal,n));
            }
        }
        auto weights=[&](Vec p) {
            double u=dot(cross(p-f.p,f.v),n), v=dot(cross(f.u,p-f.p),n);
            return Vec{area-u-v,u,v};
        };
        Vec end=weights(target);
        if(end.x>=0 && end.y>=0 && end.z>=0) {
            if(frame) *frame={n,unit(tangent-n*dot(n,tangent))};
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
