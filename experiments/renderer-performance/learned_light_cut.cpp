#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <vector>
#include <chrono>

// A fixed tree and nonnegative pilot observations define a conditional CDF.
// The positive prior keeps every emitter reachable, including unseen lights.
struct LearnedTree {
    const rt::Scene& scene;
    std::vector<double> mass;
    std::vector<double> minimum,maximum;
    std::vector<int> leaves;
    LearnedTree(const rt::Scene& s,const std::vector<double>& observations,double prior)
        : scene(s),mass(s.lightTree.size()),minimum(s.lightTree.size()),
          maximum(s.lightTree.size()),leaves(s.lights.size()) {
        if(s.lightTree.empty() || observations.size()!=s.lights.size() || !(prior>0))
            throw std::invalid_argument("invalid light training data");
        for(size_t k=s.lightTree.size();k--;) {
            const auto& n=s.lightTree[k];
            if(n.index>=0) {
                double v=observations.at(n.index);
                if(!std::isfinite(v) || v<0) throw std::invalid_argument("invalid observation");
                mass[k]=v+prior;
                minimum[k]=maximum[k]=mass[k];
                leaves.at(s.leafPosition.at(n.index))=n.index;
            } else {
                mass[k]=mass.at(n.left)+mass.at(n.right);
                minimum[k]=std::min(minimum.at(n.left),minimum.at(n.right));
                maximum[k]=std::max(maximum.at(n.left),maximum.at(n.right));
            }
            if(!std::isfinite(mass[k])) throw std::invalid_argument("overflow");
        }
    }
    int walk(int target,double u,double& pdf,double cutRatio=0) const {
        if(!(u>=0 && u<1) || target>=int(scene.lights.size())) throw std::invalid_argument("invalid query");
        int id=0,first=0,end=int(leaves.size()); pdf=1;
        for(;;) {
            const auto& n=scene.lightTree.at(id);
            if(n.index>=0) return n.index;
            // Treat a sufficiently flat subtree as a uniform proposal.
            // The same range and conditional density apply to inverse MIS.
            if(cutRatio>0 && minimum[id]>=cutRatio*maximum[id]) {
                int count=end-first;
                pdf/=count;
                return target>=0 ? target : leaves.at(first+std::min(int(u*count),count-1));
            }
            double p=mass.at(n.left)/mass.at(id);
            bool left=target<0 ? u<p : scene.leafPosition.at(target)<n.split;
            if(target<0) u=left ? u/p : (u-p)/(1-p);
            pdf*=left?p:1-p;
            if(left) end=n.split; else first=n.split;
            id=left?n.left:n.right;
        }
    }
};

int main(int argc,char** argv) {
    if(argc!=2) return 2;
    rt::Scene scene; scene.load(argv[1]); scene.build(); scene.prepareLights(); scene.buildLightTree();
    if(scene.lights.empty()) throw std::runtime_error("no lights");
    std::vector<double> pilot(scene.lights.size());
    auto start=std::chrono::steady_clock::now();
    auto camera=rt::makeCameraFrame(scene);
    rt::Stats stats{};
    size_t surfaces=0,visible=0;
    // A deterministic, disjoint camera grid supplies surface vertices.
    // Center-point emitter estimates are a pilot proxy, not a path integral.
    for(int y=4;y<scene.height;y+=8) for(int x=4;x<scene.width;x+=8) {
        rt::Hit hit;
        if(!scene.intersect(rt::cameraRay(camera,x+.5,y+.5),hit,stats)) continue;
        ++surfaces;
        for(size_t i=0;i<pilot.size();++i) {
            auto& light=scene.lightInfo[i];
            rt::Vec delta=light.center-hit.p;
            double distance=rt::length(delta);
            if(distance<=1e-5) continue;
            rt::Vec direction=delta/distance;
            double cosine=std::max(0.,rt::dot(hit.n,direction));
            double facing=std::max(0.,-rt::dot(light.normal,direction));
            if(cosine==0 || facing==0) continue;
            rt::Hit blocker;
            rt::Ray shadow{hit.p,direction,1e-5,distance-1e-5};
            if(scene.intersect(shadow,blocker,stats,false,true)) continue;
            ++visible;
            pilot[i]+=light.power*cosine*facing/(distance*distance);
        }
    }
    double trainMs=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
    LearnedTree tree(scene,pilot,.001);
    std::vector<double> pdf(pilot.size());
    for(double ratio:{0.,.5,.9,1.}) {
    for(size_t i=0;i<pilot.size();++i) {
        double q; if(tree.walk(int(i),0,q,ratio)!=int(i) || !(q>0)) return 3; pdf[i]=q;
    }
    if(std::abs(std::accumulate(pdf.begin(),pdf.end(),0.)-1)>1e-10) return 4;
    for(int i=0;i<65536;++i) {
        double q; int id=tree.walk(-1,(i+.5)/65536.,q,ratio);
        if(std::abs(q-pdf.at(id))>1e-14) return 5;
    }
    }
    std::cout<<"lights "<<pilot.size()<<" nodes "<<tree.mass.size()<<" surfaces "<<surfaces
             <<" visible "<<visible<<" training_ms "<<trainMs<<" probability_sum "
             <<std::accumulate(pdf.begin(),pdf.end(),0.)<<"\n";
    for(size_t i=0;i<pilot.size();++i) std::cout<<i<<" "<<pilot[i]<<" "<<pdf[i]<<"\n";
}
