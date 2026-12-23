#pragma once
#include "rt.hpp"
#include <stdexcept>

namespace rt {
// Pinhole camera, unit box pixel filter. An unoccluded emitter is the
// control, never a visibility decision. Keep the ordinary trace unchanged.
struct EmitterFootprint {
    std::array<Vec,4> edge{}; // inward half-planes in local pixel coordinates
    Vec color;
    double area=0;
    bool contains(double x,double y) const {
        for(Vec e:edge) if(e.x*x+e.y*y+e.z<0) return false;
        return true;
    }
    double score() const { return area*(1-area)*dot(color,color); }
};

struct ClipPolygon {
    std::array<Vec,12> points;
    int size=0;
};
inline double coverageArea(const std::array<Vec,4>& edges,Vec* interior=nullptr,ClipPolygon* polygon=nullptr) {
    // Clip the unit square against the projected convex quad.
    std::array<Vec,12> a{},b{};
    a[0]={0,0,1}; a[1]={1,0,1}; a[2]={1,1,1}; a[3]={0,1,1};
    int n=4;
    for(Vec e:edges) {
        int m=0;
        Vec p=a[n-1];
        double d=dot(e,p);
        for(int j=0;j<n;j++) {
            Vec q=a[j]; double t=dot(e,q);
            if((d<0)!=(t<0)) b[m++]=p+(q-p)*(d/(d-t));
            if(t>=0) b[m++]=q;
            p=q; d=t;
        }
        if(m<3) return 0;
        a.swap(b); n=m;
    }
    if(polygon) *polygon={a,n};
    if(interior) {
        *interior={};
        for(int j=0;j<n;j++) *interior=*interior+a[j];
        *interior=*interior/double(n);
    }
    double twice=0;
    for(int j=0;j<n;j++) twice+=cross(a[j],a[(j+1)%n]).z;
    return std::clamp(.5*std::abs(twice),0.,1.);
}

struct EmitterControls {
    std::vector<uint32_t> index;
    std::vector<EmitterFootprint> records;
    const EmitterFootprint* at(size_t i) const {
        return index.empty() || !index[i] ? nullptr : &records[index[i]-1];
    }
    // For DXR setup there is no CPU acceleration structure. Keep input order
    // (including equal-distance tie breaking) and merge adjacent leaf boxes.
    struct GuardTree {
        static constexpr size_t width=8;
        size_t leaves=1;
        std::vector<Box> boxes;
        void build(const Scene& scene) {
            size_t n=scene.primitives.size();
            while(leaves*width<n) leaves*=2;
            boxes.resize(2*leaves);
            for(size_t i=0;i<n;i++) boxes[leaves+i/width].add(scene.primitives[i].bounds());
            for(size_t i=leaves;i-->1;) {
                boxes[i]=boxes[i*2];
                if(boxes[i*2+1].lo.x<=boxes[i*2+1].hi.x) boxes[i].add(boxes[i*2+1]);
            }
        }
        void visit(const Scene& scene,const Ray& ray,Hit& hit,Stats& stats,size_t i=1) const {
            if(boxes[i].lo.x>boxes[i].hi.x) return;
            ++stats.boxTests;
            if(!boxes[i].hit(ray,hit.t)) return;
            if(i<leaves) {
                visit(scene,ray,hit,stats,i*2);
                visit(scene,ray,hit,stats,i*2+1);
                return;
            }
            size_t first=(i-leaves)*width;
            for(size_t j=first;j<std::min(first+width,scene.primitives.size());++j) {
                ++stats.primitiveTests;
                Vec normal;
                if(scene.primitives[j].intersect(ray,hit.t,normal)) hit.primitive=int(j);
            }
        }
    };
    size_t probes=0,treeBytes=0,partial=0;
    Stats probeStats{};
    void build(const Scene& scene,bool guard=false,bool useBvh=false,bool temporary=false,bool fractional=false) {
        struct Candidate { Vec sample; int id; };
        std::vector<Candidate> checks;
        probes=treeBytes=partial=0;
        probeStats={};
        if(scene.medium.enabled) throw std::runtime_error("emitter CV requires surface transport");
        const int w=scene.width,h=scene.height;
        index.assign(size_t(w)*h,0);
        records.clear();
        Vec f=unit(scene.target-scene.eye),r=unit(cross(f,scene.up)),u=cross(r,f);
        double focal=.5*w/std::tan(scene.fov*pi/360.);
        for(int id:scene.lights) {
            const auto& light=scene.primitives[id];
            if(light.shape!=Shape::Quad || dot(cross(light.u,light.v),scene.eye-light.p)<=0) continue;
            Vec a=light.p-scene.eye;
            std::array<Vec,4> p{a,a+light.u,a+light.u+light.v,a+light.v};
            bool valid=true;
            Box bounds;
            for(auto& v:p) {
                double z=dot(v,f);
                if(!(z>1e-6)) { valid=false; break; }
                v={w*.5+focal*dot(v,r)/z,h*.5-focal*dot(v,u)/z,1};
                if(!(std::abs(v.x)<1e7 && std::abs(v.y)<1e7)) { valid=false; break; }
                bounds.add(v);
            }
            if(!valid) continue;
            if(cross(p[1]-p[0],p[2]-p[0]).z<0) std::reverse(p.begin(),p.end());
            std::array<Vec,4> planes;
            for(int j=0;j<4;j++) planes[j]=cross(p[j],p[(j+1)%4]);
            for(int y=std::max(0,int(bounds.lo.y));y<std::min(h,int(std::ceil(bounds.hi.y)));y++)
                for(int x=std::max(0,int(bounds.lo.x));x<std::min(w,int(std::ceil(bounds.hi.x)));x++) {
                    EmitterFootprint q;
                    q.color=scene.materials[light.material].color;
                    for(int j=0;j<4;j++) {
                        Vec e=planes[j];
                        q.edge[j]={e.x,e.y,e.x*x+e.y*y+e.z};
                    }
                    Vec point;
                    q.area=coverageArea(q.edge,guard ? &point : nullptr);
                    if(!(q.area>0 && q.area<1)) continue;
                    auto& slot=index[size_t(y)*w+x];
                    if(!slot) {
                        records.push_back(q); slot=uint32_t(records.size());
                        if(guard) checks.push_back({point,id});
                    } else if(q.score()>records[slot-1].score()) {
                        records[slot-1]=q;
                        if(guard) checks[slot-1]={point,id};
                    }
                }
        }
        if(guard) {
            // Deterministic probes independent of the integration samples.
            // A wrong prediction changes variance, not the control's integral.
            // DXR preprocessing and callers with no CPU build retain the scalar guard.
            bool ready=!scene.nodes.empty() || !scene.packed.empty() ||
                       !scene.compactNodes.empty() || !scene.quantizedNodes.empty();
#ifdef RT_WITH_EMBREE
            ready=ready || bool(scene.embree);
#endif
            if(useBvh && !ready) throw std::runtime_error("guard requires a built acceleration structure");
            GuardTree tree;
            if(temporary && !checks.empty()) {
                tree.build(scene);
                treeBytes=tree.boxes.size()*sizeof(Box);
            }
            std::vector<EmitterFootprint> kept;
            for(size_t i=0;i<index.size();i++) {
                auto& slot=index[i];
                if(!slot) continue;
                const auto& candidate=checks[slot-1];
                auto visible=[&](Vec location) {
                    Ray ray=cameraRay(scene,double(i%w)+location.x,double(i/w)+location.y);
                    Hit hit;
                    ++probes;
                    if(temporary) tree.visit(scene,ray,hit,probeStats);
                    else scene.intersect(ray,hit,probeStats,!useBvh);
                    return hit.primitive==candidate.id;
                };
                auto control=records[slot-1];
                double coefficient=0;
                if(!fractional) coefficient=visible(candidate.sample)?1.:0.;
                else {
                    // Area-weighted centroid quadrature on a triangle fan.
                    // Only the coefficient changes. The exact same multiplier
                    // must apply to the analytic area and the sampled indicator.
                    ClipPolygon poly;
                    coverageArea(control.edge,nullptr,&poly);
                    double all=0,seen=0;
                    Vec center=candidate.sample;
                    for(int j=0;j<poly.size;j++) {
                        Vec a=poly.points[j],b=poly.points[(j+1)%poly.size];
                        double weight=std::abs(cross(a-center,b-center).z);
                        if(weight<=0) continue;
                        all+=weight;
                        if(visible((center+a+b)/3.)) seen+=weight;
                    }
                    if(all>0) coefficient=seen/all;
                    if(coefficient>0 && coefficient<1) ++partial;
                }
                if(coefficient>0) {
                    control.color=control.color*coefficient;
                    kept.push_back(control);
                    slot=uint32_t(kept.size());
                } else slot=0;
            }
            records.swap(kept);
        }
    }
};
}
