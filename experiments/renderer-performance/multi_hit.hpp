#pragma once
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
