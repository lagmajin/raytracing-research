#include "rt.hpp"
#include <algorithm>
#include <cmath>
#include <iostream>
#include <numeric>
#include <stdexcept>
#include <vector>

// A fixed tree and nonnegative pilot observations define a conditional CDF.
// The positive prior keeps every emitter reachable, including unseen lights.
struct LearnedTree {
    const rt::Scene& scene;
    std::vector<double> mass;
    LearnedTree(const rt::Scene& s,const std::vector<double>& observations,double prior)
        : scene(s),mass(s.lightTree.size()) {
        if(s.lightTree.empty() || observations.size()!=s.lights.size() || !(prior>0))
            throw std::invalid_argument("invalid light training data");
        for(size_t k=s.lightTree.size();k--;) {
            const auto& n=s.lightTree[k];
            if(n.index>=0) {
                double v=observations.at(n.index);
                if(!std::isfinite(v) || v<0) throw std::invalid_argument("invalid observation");
                mass[k]=v+prior;
            } else mass[k]=mass.at(n.left)+mass.at(n.right);
            if(!std::isfinite(mass[k])) throw std::invalid_argument("overflow");
        }
    }
    int walk(int target,double u,double& pdf) const {
        if(!(u>=0 && u<1) || target>=int(scene.lights.size())) throw std::invalid_argument("invalid query");
        int id=0; pdf=1;
        for(;;) {
            const auto& n=scene.lightTree.at(id);
            if(n.index>=0) return n.index;
            double p=mass.at(n.left)/mass.at(id);
            bool left=target<0 ? u<p : scene.leafPosition.at(target)<n.split;
            if(target<0) u=left ? u/p : (u-p)/(1-p);
            pdf*=left?p:1-p;
            id=left?n.left:n.right;
        }
    }
};

int main(int argc,char** argv) {
    if(argc!=2) return 2;
    rt::Scene scene; scene.load(argv[1]); scene.build(); scene.prepareLights(); scene.buildLightTree();
    if(scene.lights.empty()) throw std::runtime_error("no lights");
    std::vector<double> pilot(scene.lights.size());
    for(size_t i=0;i<pilot.size();++i) pilot[i]=scene.lightInfo[i].power;
    LearnedTree tree(scene,pilot,.001);
    std::vector<double> pdf(pilot.size());
    for(size_t i=0;i<pilot.size();++i) {
        double q; if(tree.walk(int(i),0,q)!=int(i) || !(q>0)) return 3; pdf[i]=q;
    }
    if(std::abs(std::accumulate(pdf.begin(),pdf.end(),0.)-1)>1e-10) return 4;
    for(int i=0;i<65536;++i) {
        double q; int id=tree.walk(-1,(i+.5)/65536.,q);
        if(std::abs(q-pdf.at(id))>1e-14) return 5;
    }
    std::cout<<"lights "<<pilot.size()<<" nodes "<<tree.mass.size()<<" probability_sum "
             <<std::accumulate(pdf.begin(),pdf.end(),0.)<<"\n";
}
