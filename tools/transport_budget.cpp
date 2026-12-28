#include "transport_budget.hpp"
#include <iostream>
#include <cstdio>
#include <limits>

int main(int argc,char** argv) {
    using namespace rt::transport_budget;
    if (argc==5) {
        Profile p{};
        if (std::sscanf(argv[1],"%lf",&p.directVariance)!=1 ||
            std::sscanf(argv[2],"%lf",&p.indirectVariance)!=1 ||
            std::sscanf(argv[3],"%lf",&p.directCost)!=1 ||
            std::sscanf(argv[4],"%lf",&p.indirectCost)!=1) return 2;
        auto n=allocate(p);
        std::cout<<n.direct<<" "<<n.indirect<<"\n";
        return 0;
    }
    if (argc!=1) return 2;
    const Evidence ref{7,5,6,.1};
    if (!accept(7,ref,{7,4,6,.1}) || accept(8,ref,{7,4,6,.1}) ||
        accept(7,ref,{7,4,6,.11}) || accept(7,ref,{7,4,7,.09}) ||
        accept(7,ref,{7,4,6,std::numeric_limits<double>::quiet_NaN()})) return 1;
    for (double cost : {.01,.5,1.0,10.0}) for(double var : {.01,1.0,100.0}) {
        auto n=allocate({var,1,cost,1});
        if(n.direct<2 || n.indirect<1 || n.direct*cost+n.indirect>4*(cost+1)+1e-10 ||
           var/n.direct+1.0/n.indirect>(var+1)/4+1e-10) return 1;
    }
    auto fallback=allocate({0,1,1,1});
    if(fallback.direct!=4 || fallback.indirect!=4) return 1;
    std::cout<<"transport budget checks passed\n";
}
