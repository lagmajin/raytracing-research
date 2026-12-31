// Run with RT_FIBER_FOREST=adaptive, C++17, assertions enabled.
#include "fiber_frames.hpp"
#include <cassert>
#include <numeric>
using namespace wave_studio;
struct Strand { FiberVec center,axis; unsigned id; };
int main() {
    constexpr unsigned n=1024;
    for(int scenario=0;scenario<4;++scenario) {
        std::vector<Strand> data;
        std::vector<unsigned> batches(12,n);
        for(unsigned g=0;g<12;++g) for(unsigned i=0;i<n;++i) {
            double scale=scenario==0 ? 12-g : 1;
            double width=scenario==3 ? .03*(g+1) : scenario==1 ? .15+.02*g : .25;
            auto d=fiberUnit({width*std::cos(i*.71),width*std::sin(i*.71),1});
            if(i&1) for(double& x:d) x=-x;
            data.push_back({{scale*(i%16),scale*((i/16)%8),scale*(i/128)},d,g*n+i});
        }
        auto frames=orientStrands(data.begin(),batches,[](auto& s){return s.axis;},
                                  [](auto& s,int k){return s.center[k];});
        assert(frames.size()==batches.size());
        std::array<unsigned,12> counts{};
        std::vector<bool> seen(data.size());
        unsigned pos=0;
        for(size_t j=0;j<frames.size();++j) {
            auto& f=frames[j];
            ++counts.at(pos/n);
            assert(f.end==pos+batches[j] && batches[j]>0);
            for(;pos<f.end;++pos) {
                auto& s=data[pos];
                assert(s.id/n==pos/n && !seen.at(s.id));
                seen[s.id]=true;
                float p[3],v[3],u[3]={.01f,0,0};
                for(int k=0;k<3;++k) {
                    p[k]=float(s.center[k]-.5*s.axis[k]);
                    v[k]=float(s.axis[k]);
                }
                auto b=f.bounds(p,u,v);
                for(int k=0;k<3;++k) for(int end=0;end<2;++end) {
                    double q=0;
                    for(int t=0;t<3;++t) q+=(double(p[t])+end*v[t]-f.m[t][3])*f.m[t][k];
                    assert(b[k]<=q-.01 && q+.01<=b[k+3]);
                }
            }
        }
        assert(pos==data.size());
        for(unsigned g=0;g<12;++g) {
            if(scenario<2) assert(counts[g]==(g<1?8u:g<4?16u:32u));
            else if(scenario==2) assert(counts[g]==32);
            else assert(counts[g]==(g<3?8u:g<5?16u:32u));
        }
    }
}
