#include "rt.hpp"
#include <chrono>
#include <iostream>
#include <numeric>
#include <random>
#include <vector>

using namespace rt;
struct Segment { Vec a,b; };
struct Result { uint64_t rays=0,nodes=0,shapes=0,certified=0,fallback=0; };

// A line segment is contained in the componentwise hull of its endpoints.
static bool overlaps(const Box& a,const Box& b) {
    for(int j=0;j<3;++j) if(a.hi[j]<b.lo[j] || b.hi[j]<a.lo[j]) return false;
    return true;
}
static void visit(const Scene& s,const std::vector<Segment>& rays,
                  const std::vector<int>& ids,const std::vector<int>& candidates,
                  std::vector<unsigned char>& visible,Result& result,int ordering) {
    Box envelope;
    for(int id:ids) { envelope.add(rays[id].a); envelope.add(rays[id].b); }
    std::vector<int> next;
    for(int id:candidates) {
        ++result.nodes;
        if(overlaps(envelope,s.nodes[id].box)) {
            const auto& n=s.nodes[id];
            if(n.left<0) next.push_back(id);
            else { next.push_back(n.left); next.push_back(n.right); }
        }
    }
    if(next.empty()) { result.certified+=ids.size(); return; }
    // When a small bundle still overlaps several nodes, use the existing
    // optimized any-hit traversal instead of expanding the whole frontier.
    if(ordering==4 && ids.size()<=32 && next.size()>=2) {
        for(int id:ids) {
            Ray ray{rays[id].a,rays[id].b-rays[id].a,1e-6,1.-1e-6};
            Hit h; Stats stats;
            visible[id]=!s.intersect(ray,h,stats,false,true);
            result.nodes+=stats.boxTests;
            result.shapes+=stats.primitiveTests;
            ++result.rays; ++result.fallback;
        }
        return;
    }
    bool leaves=true;
    for(int id:next) leaves&=s.nodes[id].left<0;
    if(ids.size()<=8 && leaves) {
        for(int id:ids) {
            Ray ray{rays[id].a,rays[id].b-rays[id].a,1e-6,1.-1e-6};
            ++result.rays;
            for(int node:next) {
                for(int j=s.nodes[node].begin;j<s.nodes[node].end;++j) {
                    ++result.shapes;
                    double t=ray.hi; Vec normal;
                    if(s.primitives[s.order[j]].intersect(ray,t,normal)) {
                        visible[id]=0; break;
                    }
                }
                if(!visible[id]) break;
            }
        }
        return;
    }
    // Subdivide a large ray group before expanding every remaining BVH leaf.
    // Stable endpoint sorting keeps nearby source and destination positions
    // together without changing the finite segment being tested.
    if(ordering && ids.size()>((ordering==3 || ordering==4) ? 32u : 8u)) {
        double lo[4]={INFINITY,INFINITY,INFINITY,INFINITY};
        double hi[4]={-INFINITY,-INFINITY,-INFINITY,-INFINITY};
        for(int id:ids) for(int k=0;k<4;++k) {
            double value=k<2 ? rays[id].a[k==0?0:2] : rays[id].b[k==2?0:2];
            lo[k]=std::min(lo[k],value); hi[k]=std::max(hi[k],value);
        }
        int axis=0;
        for(int k=1;k<4;++k) if(hi[k]-lo[k]>hi[axis]-lo[axis]) axis=k;
        auto sorted=ids;
        auto less=[&](int a,int b) {
            return axis<2 ? rays[a].a[axis==0?0:2]<rays[b].a[axis==0?0:2] :
                            rays[a].b[axis==2?0:2]<rays[b].b[axis==2?0:2];
        };
        size_t middle=sorted.size()/2;
        if(ordering==1) std::stable_sort(sorted.begin(),sorted.end(),less);
        else std::nth_element(sorted.begin(),sorted.begin()+middle,sorted.end(),less);
        std::vector<int> a(sorted.begin(),sorted.begin()+middle),b(sorted.begin()+middle,sorted.end());
        visit(s,rays,a,next,visible,result,ordering);
        visit(s,rays,b,next,visible,result,ordering);
        return;
    }
    if(!leaves) { visit(s,rays,ids,next,visible,result,ordering); return; }
    size_t middle=ids.size()/2;
    std::vector<int> a(ids.begin(),ids.begin()+middle),b(ids.begin()+middle,ids.end());
    visit(s,rays,a,next,visible,result,ordering);
    visit(s,rays,b,next,visible,result,ordering);
}

int main(int argc,char** argv) try {
    if(argc<2 || argc>4 || (argc>=3 && std::string(argv[2])!="--spatial" && std::string(argv[2])!="--median" && std::string(argv[2])!="--median32" && std::string(argv[2])!="--fallback")) {
        std::cerr<<"expected scene path [--spatial|--median|--median32|--fallback [seed]]\n"; return 2;
    }
    Scene scene; scene.load(argv[1]); scene.sah=true; scene.build();
    if(scene.nodes.empty() || !scene.opacityPixels.empty() || scene.medium.enabled)
        throw std::runtime_error("requires opaque surfaces and binary BVH");
    uint64_t seed=argc==4 ? std::stoull(argv[3]) : 479;
    std::mt19937_64 rng(seed); std::uniform_real_distribution<double> u(-1.,1.);
    std::vector<Segment> rays;
    for(int i=0;i<8192;++i) rays.push_back({{u(rng)*.9,.01,u(rng)*.9},
                                             {u(rng)*.3,1.97,u(rng)*.3}});
    std::vector<unsigned char> expected(rays.size(),1),actual=expected;
    Stats baseline;
    auto start=std::chrono::steady_clock::now();
    for(size_t i=0;i<rays.size();++i) {
        Ray ray{rays[i].a,rays[i].b-rays[i].a,1e-6,1.-1e-6};
        Hit h; expected[i]=!scene.intersect(ray,h,baseline,false,true);
    }
    auto middle=std::chrono::steady_clock::now();
    std::vector<int> ids(rays.size()); std::iota(ids.begin(),ids.end(),0);
    Result counts;
    visit(scene,rays,ids,{0},actual,counts,argc==2 ? 0 : std::string(argv[2])=="--spatial" ? 1 : std::string(argv[2])=="--median" ? 2 : std::string(argv[2])=="--median32" ? 3 : 4);
    auto end=std::chrono::steady_clock::now();
    if(actual!=expected) throw std::runtime_error("visibility mismatch");
    auto ms=[](auto a,auto b){return std::chrono::duration<double,std::milli>(b-a).count();};
    std::cout<<"seed="<<seed<<" rays="<<rays.size()<<" baseline_box="<<baseline.boxTests
             <<" baseline_shape="<<baseline.primitiveTests<<" bundle_box="<<counts.nodes
             <<" bundle_shape="<<counts.shapes<<" traced="<<counts.rays
             <<" certified="<<counts.certified<<" fallback="<<counts.fallback<<" baseline_ms="<<ms(start,middle)
             <<" bundle_ms="<<ms(middle,end)<<" mismatch=0\n";
    return 0;
} catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
