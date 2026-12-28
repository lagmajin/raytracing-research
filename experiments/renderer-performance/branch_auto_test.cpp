#include "../../src/bvh_auto.hpp"
#include <iostream>

int main() {
    rt::BranchTrial t;
    t.simd={10,10,10,10};
    t.masked={9,9,9,50};
    if(!t.choose() || t.wins!=3) return 1;
    t.equal=false;
    if(t.choose()) return 2;
    t.equal=true;
    t.masked={9.8,9.8,9.8,9.8};
    if(t.choose()) return 3;
    t.masked={5,5,11,11};
    if(t.choose()) return 4;
    t.masked={5,5,5,0};
    if(t.choose()) return 5;
    t.masked={5,5,5,NAN};
    if(t.choose()) return 6;
    for(int n:{1,7,8,9,127,8100,8160,1000000}) {
        for(int area:{256,1024,1920}) {
            auto ids=rt::branchProbes(n,area);
            if(ids.size()>size_t(n/8) || ids.size()*area>24576) return 7;
            int previous=-1;
            for(int id:ids) {
                if(id<=previous || id>=n) return 8;
                previous=id;
            }
        }
    }
    std::cout<<"branch selection and sample bounds OK\n";
}
