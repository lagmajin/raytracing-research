// clang++ -std=c++20 -Iinclude check_studio_tree.cpp
#include "wave_studio.hpp"
#include <cassert>
#include <random>

int main() {
    std::mt19937 random(41);
    unsigned checked=0;
    for(unsigned n=1;n<=255;++n) for(unsigned shape=0;shape<3;++shape) {
        std::vector<float> data(4+n*16);
        data[0]=float(n);
        const auto base=data.size();
        for(unsigned i=0;i<n;++i) {
            auto light=data.data()+4+16*i;
            light[0]=shape==0 ? 0.f : shape==1 ? float(random()%137) : (i==0 ? 1e5f : float(i));
            light[3]=float(i+1);
        }
        wave_studio::buildTree(data,n);
        if(n==1 || (base+24*(n-1))*sizeof(float)>wave_studio::bytes) {
            assert(data[3]==0 && data.size()==base);
            continue;
        }
        assert(data.size()==base+24*(n-1));
        auto before=data;
        wave_studio::reorderTree(data,base);
        assert(std::equal(data.begin(),data.begin()+base,before.begin()));
        // Follow the original links in breadth-first order. New child IDs must
        // be consecutive and every light must be reached exactly once.
        std::vector<unsigned> order{1};
        std::vector<unsigned> leaves(n);
        for(size_t i=0;i<order.size();++i) {
            assert(i<n-1 && order[i]>=1 && order[i]<n);
            for(unsigned side : {0,12}) {
                auto a=before.data()+base+24*(order[i]-1)+side;
                auto b=data.data()+base+24*i+side;
                for(unsigned k=0;k<12;++k) if(k!=7) assert(a[k]==b[k]);
                if(a[7]>0) {
                    order.push_back(unsigned(a[7]));
                    assert(b[7]==float(order.size()));
                } else {
                    assert(a[7]==b[7] && b[7]<=-1 && -b[7]<=n);
                    ++leaves[unsigned(-b[7])-1];
                }
            }
        }
        assert(order.size()==n-1 && std::all_of(leaves.begin(),leaves.end(),[](unsigned x){return x==1;}));
        ++checked;
    }
    std::cout<<checked<<" trees, "<<765-checked<<" fallbacks\n";
}
