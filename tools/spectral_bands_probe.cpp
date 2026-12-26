// CPU cost and independent estimates for a fixed path's spectral integral.
// Input rows are wavelength, nonnegative unnormalized power mass and f_X f_Y f_Z.
#include "rt.hpp"
#include <chrono>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>

using namespace rt;
using Clock=std::chrono::steady_clock;

namespace {
struct Distribution {
    std::vector<double> cdf;
    std::vector<Vec> response;
    struct Alias { double threshold; size_t alternate; };
    std::vector<Alias> alias;
    std::array<uint32_t,1024> guide{};
    double buildGuide() {
        auto start=Clock::now();
        uint32_t index=0;
        for(size_t u=0;u<guide.size();++u) {
            while(cdf[index]<=double(u)/guide.size()) ++index;
            guide[u]=index;
        }
        return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    }
    Vec mean{};
    double shortMass=0;
    double buildAlias() {
        const auto start=Clock::now();
        std::vector<size_t> small,large;
        alias.resize(cdf.size());
        for(size_t i=0;i<cdf.size();++i) {
            auto probability=(cdf[i]-(i ? cdf[i-1] : 0))*cdf.size();
            alias[i]={probability,i};
            (probability<1 ? small : large).push_back(i);
        }
        while(!large.empty() && !small.empty()) {
            auto a=small.back(); small.pop_back();
            auto b=large.back(); large.pop_back();
            alias[a].alternate=b;
            alias[b].threshold-=1-alias[a].threshold;
            (alias[b].threshold<1 ? small : large).push_back(b);
        }
        for(auto i:small) alias[i].threshold=1;
        for(auto i:large) alias[i].threshold=1;
        auto stop=Clock::now();
        // Verify all masses independently of the timing loop.
        std::vector<double> prob(alias.size());
        for(size_t i=0;i<alias.size();++i) {
            prob[i]+=alias[i].threshold/alias.size();
            prob[alias[i].alternate]+=(1-alias[i].threshold)/alias.size();
        }
        for(size_t i=0;i<cdf.size();++i)
            if(std::abs(prob[i]-(cdf[i]-(i ? cdf[i-1] : 0)))>1.e-13)
                throw std::runtime_error("incorrect alias probabilities");
        return std::chrono::duration<double,std::milli>(stop-start).count();
    }

    explicit Distribution(const char* path) {
        std::ifstream file(path);
        if(!file) throw std::runtime_error("cannot open distribution");
        double nm, previous=0, p, sum=0;
        Vec v;
        while(file>>nm) {
            if(!(file>>p>>v.x>>v.y>>v.z) || nm<=previous || p<0 || v.x<0 || v.y<0 || v.z<0 ||
               !std::isfinite(nm+p+v.x+v.y+v.z)) throw std::runtime_error("invalid row");
            previous=nm;
            if(p==0) continue;
            sum+=p;
            if(nm<500) shortMass+=p;
            cdf.push_back(sum);
            response.push_back(v);
            mean=mean+v*p;
        }
        if(!file.eof() || !(sum>0 && mean.x>0 && mean.y>0 && mean.z>0 && std::isfinite(sum)))
            throw std::runtime_error("invalid spectrum or undefined relative XYZ error");
        for(auto& x:cdf) x/=sum;
        shortMass/=sum;
        mean=mean/sum;
    }
};

enum class Mode { Independent, Alias, Fixed, Aligned, Equal, Sweep, Guided, GuidedIID };

template<Mode mode>
Vec sample(const Distribution& d,int n,std::mt19937_64& rng) {
    int n0=std::clamp(int(std::nearbyint(n*d.shortMass)),1,n-1);
    double cut=mode==Mode::Fixed ? d.shortMass : double(n0)/n;
    Vec sum{};
    size_t idx=0;
    for(int j=0;j<n;++j) {
        // Uniform bin midpoints, no endpoints. A scaled variate can round to 1.
        double u=(double(rng()>>12)+.5)*0x1p-52;
        double weight=1./n;
        if constexpr(mode==Mode::Fixed || mode==Mode::Aligned) {
            const bool first=j<n0;
            u=first ? cut*u : cut+(1-cut)*u;
            if constexpr(mode==Mode::Fixed) weight=first ? cut/n0 : (1-cut)/(n-n0);
        } else if constexpr(mode==Mode::Equal || mode==Mode::Sweep || mode==Mode::Guided) {
            u=(j+u)/n;
        }
        u=std::min(u,0x1.fffffffffffffp-1);
        if constexpr(mode==Mode::Alias) {
            double uIndex=u*d.alias.size();
            size_t bucket=std::min(size_t(uIndex),d.alias.size()-1);
            auto entry=d.alias[bucket];
            idx=uIndex-bucket<entry.threshold ? bucket : entry.alternate;
        } else if constexpr(mode==Mode::Sweep || mode==Mode::Guided || mode==Mode::GuidedIID) {
            if constexpr(mode!=Mode::Sweep) idx=d.guide[size_t(u*d.guide.size())];
            while(d.cdf[idx]<=u) ++idx;
        } else {
            idx=std::upper_bound(d.cdf.begin(),d.cdf.end(),u)-d.cdf.begin();
        }
        sum=sum+d.response[idx]*weight;
    }
    return sum;
}

struct Result { double ms,mse; Vec bias; };

template<Mode mode>
Result measure(const Distribution& d,int n,int trials,uint64_t seed) {
    std::mt19937_64 rng(seed);
    Vec mean{};
    double sq=0;
    auto start=Clock::now();
    for(int trial=0;trial<trials;++trial) {
        auto x=sample<mode>(d,n,rng);
        Vec err{x.x/d.mean.x-1,x.y/d.mean.y-1,x.z/d.mean.z-1};
        mean=mean+err;
        sq+=dot(err,err);
    }
    auto stop=Clock::now();
    return {std::chrono::duration<double,std::milli>(stop-start).count(),sq/trials,mean/trials};
}
} // namespace

int main(int argc,char** argv) try {
    if(argc!=6) throw std::runtime_error("usage: rt_spectral_bands_probe table samples trials repeats seed");
    const auto start=Clock::now();
    Distribution d(argv[1]);
    double prepare=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    const int n=std::stoi(argv[2]),trials=std::stoi(argv[3]),repeats=std::stoi(argv[4]);
    const auto seed=std::stoull(argv[5]);
    if(n<2 || n>65536 || repeats<1 || repeats>1000 || trials<1 || trials>10000000)
        throw std::runtime_error("invalid sample or repeat count");
    if(!(d.shortMass>0 && d.shortMass<1))
        throw std::runtime_error("fixed band test requires support on both sides of 500 nm");
    double aliasMs=d.buildAlias();
    double guideMs=d.buildGuide();
    std::mt19937_64 verifyA(seed),verifyB(seed),verifyC(seed),verifyD(seed),verifyE(seed);
    for(int i=0;i<256;++i) {
        Vec a=sample<Mode::Sweep>(d,n,verifyA);
        Vec b=sample<Mode::Equal>(d,n,verifyB);
        Vec c=sample<Mode::Guided>(d,n,verifyC);
        Vec iid=sample<Mode::Independent>(d,n,verifyD);
        Vec guided=sample<Mode::GuidedIID>(d,n,verifyE);
        for(int k=0;k<3;++k)
            if(a[k]!=b[k] || b[k]!=c[k] || iid[k]!=guided[k])
                throw std::runtime_error("CDF lookup mismatch");
    }
    using Function=Result(*)(const Distribution&,int,int,uint64_t);
    struct Method {const char* name; Function run;};
    std::array<Method,8> methods{{{"guided",measure<Mode::Guided>},{"guided_iid",measure<Mode::GuidedIID>},
                                {"iid",measure<Mode::Independent>},{"alias",measure<Mode::Alias>},
                                {"fixed",measure<Mode::Fixed>},
                                {"aligned",measure<Mode::Aligned>},{"equal",measure<Mode::Equal>},
                                {"sweep",measure<Mode::Sweep>}}};
    std::mt19937_64 order(seed+17);
    std::cout<<std::setprecision(15)<<"{\"prepare_ms\":"<<prepare<<",\"alias_ms\":"<<aliasMs<<",\"guide_ms\":"<<guideMs<<",\"samples\":"<<n
             <<",\"trials\":"<<trials<<",\"repeats\":"<<repeats<<",\"seed\":"<<seed<<",\"runs\":[";
    bool first=true;
    for(int i=-1;i<repeats;++i) {
        std::shuffle(methods.begin(),methods.end(),order);
        for(const auto& m:methods) {
            // Independent repetitions with matched random variates across methods.
            Result r=m.run(d,n,i<0 ? std::min(trials,256) : trials,seed+uint64_t(i+1));
            if(i<0) continue;
            if(!first) std::cout<<',';
            first=false;
            std::cout<<"{\"repeat\":"<<i<<",\"method\":\""<<m.name<<"\",\"ms\":"<<r.ms
                     <<",\"mse\":"<<r.mse<<",\"bias\":["<<r.bias.x<<','<<r.bias.y<<','<<r.bias.z<<"]}";
        }
    }
    std::cout<<"]}\n";
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
