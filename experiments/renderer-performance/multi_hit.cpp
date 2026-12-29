#include "rt.hpp"
#include <algorithm>
#include <chrono>
#include <iostream>
#include <stdexcept>
using namespace rt;
using Event=std::pair<double,int>;
using Events=std::vector<Event>;

// Keep the nearest K events. Restart after the last complete (t,id)
// cursor on overflow so coplanar primitives survive chunk boundaries.
template<int K> static void query(const Scene& s,Ray r,Events& out,size_t& passes) {
    out.clear();
    Event cursor{r.lo,-1};
    for (;;) {
        ++passes;
        Event buf[K];
        int count=0;
        bool more=false;
        double limit=r.hi;
        auto visit=[&](auto&& self,int idx)->void {
            const auto& node=s.nodes[idx];
            if(!node.box.hit(r,limit)) return;
            if(node.left>=0) {
                self(self,node.left);
                self(self,node.right);
                return;
            }
            for(int i=node.begin;i<node.end;++i) {
                int id=s.order[i];
                const auto& p=s.primitives[id];
                Ray test=r;
                for(int root=0;root<(p.shape==Shape::Sphere?2:1);++root) {
                    Vec n;
                    double t=limit;
                    if(!p.intersect(test,t,n)) break;
                    test.lo=std::nextafter(t,INFINITY);
                    Event e{t,id};
                    if(e<=cursor) continue;
                    if(count==K) {
                        more=true;
                        if(e>=buf[K-1]) continue;
                        --count;
                    }
                    int j=count++;
                    while(j && e<buf[j-1]) { buf[j]=buf[j-1]; --j; }
                    buf[j]=e;
                    // Pruning can hide additional hits, so a full buffer
                    // always requires continuation when using this limit.
                    if(K==1) limit=t;
                }
            }
        };
        visit(visit,0);
        out.insert(out.end(),buf,buf+count);
        if(!more && !(K==1 && count)) return;
        cursor=out.back();
        r.lo=cursor.first;
    }
}

int main(int argc,char** argv) {
    if(argc!=2) return 2;
    Scene shells;
    for(double radius:{2.,1.,1.}) {
        Primitive p{};
        p.shape=Shape::Sphere;
        p.radius=radius;
        shells.primitives.push_back(p);
    }
    shells.materials.resize(1);
    shells.build();
    Events hits;
    size_t passes=0;
    Ray ray{{0,0,-3},{0,0,1}};
    query<2>(shells,ray,hits,passes);
    if(hits!=Events{{1,0},{2,1},{2,2},{4,1},{4,2},{5,0}}) throw std::runtime_error("tie");
    Scene s;
    s.load(argv[1]);
    s.build();
    auto cam=makeCameraFrame(s);
    std::vector<Ray> rays;
    for(int y=0;y<s.height;++y) for(int x=0;x<s.width;++x)
        rays.push_back(cameraRay(cam,x+.5,y+.5));
    std::vector<Events> ref(rays.size());
    size_t total=0;
    for(size_t i=0;i<rays.size();++i) {
        query<1>(s,rays[i],ref[i],passes);
        total+=ref[i].size();
    }
    std::cout<<"rays "<<rays.size()<<" events "<<total<<"\n";
    auto run=[&](auto fn,int k,int rep) {
        passes=0;
        using Clock=std::chrono::steady_clock;
        auto start=Clock::now();
        for(size_t i=0;i<rays.size();++i) {
            fn(s,rays[i],hits,passes);
            if(hits!=ref[i]) throw std::runtime_error("ordered event mismatch "+std::to_string(i));
        }
        std::cout<<rep<<" "<<k<<" "<<passes<<" "
                 <<std::chrono::duration<double,std::milli>(Clock::now()-start).count()<<std::endl;
    };
    for(int i=0;i<10;++i) {
        if(i%2) { run(query<16>,16,i); run(query<8>,8,i); run(query<4>,4,i); run(query<1>,1,i); }
        else { run(query<1>,1,i); run(query<4>,4,i); run(query<8>,8,i); run(query<16>,16,i); }
    }
}
