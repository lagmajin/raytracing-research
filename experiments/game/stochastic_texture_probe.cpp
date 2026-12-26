// Issue #58: bilinear footprint, evaluate-before/after-filtering experiment.
// This is an isolated CPU quadrature/Monte Carlo probe, not a renderer mode.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
#include <string>

struct Vec { double x,y,z; };
static Vec operator+(Vec a,Vec b) {return {a.x+b.x,a.y+b.y,a.z+b.z};}
static Vec operator*(Vec a,double s) {return {a.x*s,a.y*s,a.z*s};}
static double dot(Vec a,Vec b) {return a.x*b.x+a.y*b.y+a.z*b.z;}
static Vec unit(Vec a) {double l=std::sqrt(dot(a,a)); if(!(l>0)) throw std::runtime_error("zero normal"); return a*(1/l);}
struct Tap {double albedo,alpha; Vec normal;};
constexpr double pi=3.14159265358979323846;
static double eval(const Tap& m,Vec view,Vec light,bool rough) {
    const Vec n=unit(m.normal);
    const double v=std::max(0.,dot(n,view)),l=std::max(0.,dot(n,light));
    if(v==0 || l==0) return 0;
    if(!rough) return m.albedo*l/pi;
    // Single-scattering GGX term, matching the renderer's scalar factor;
    // a and alpha are fixed values from the taps, not perceptual roughness.
    const double a=m.alpha*m.alpha;
    const Vec h=view+light;
    const double z=std::min(1.,(v+l)*(v+l)/std::max(1e-30,dot(h,h)));
    const double q=1-(1-a)*z;
    auto g=[a](double t) {return t+std::sqrt(a+(1-a)*t*t);};
    return m.albedo*(l/pi)*(a/(q*q*g(v)*g(l)));
}

int main(int argc,char** argv) {
    try {
        const int trials=argc>1 ? std::stoi(argv[1]) : 20000;
        const auto seed=argc>2 ? std::stoull(argv[2]) : 2801ULL;
        if(trials<1000 || trials>1000000 || argc>3) throw std::runtime_error("usage: probe [trials 1000..1000000] [seed]");
        constexpr double fx=.37,fy=.68;
        const std::array<double,4> w={(1-fx)*(1-fy),fx*(1-fy),(1-fx)*fy,fx*fy};
        const std::array<double,4> colors={.06,.25,.72,.95};
        const std::array<double,4> alphas={.13,.22,.48,.85};
        const std::array<Vec,4> normals={unit({-.6,0,1}),unit({.6,0,1}),unit({0,-.5,1}),unit({0,.5,1})};
        const std::array<int,5> spp={1,2,4,16,64};
        std::cout<<std::setprecision(17)<<"{\"trials\":"<<trials<<",\"seed\":"<<seed<<",\"cases\":[";
        bool firstCase=true;
        for(int kind=0;kind<5;++kind) {
            const bool grazing=kind==4;
            const bool rough=kind!=0;
            const Vec view=grazing?unit({.98,0,.2}):unit({.25,0,1});
            const Vec light=grazing?unit({-.7,.05,.72}):unit({-.25,.1,1});
            std::array<Tap,4> tap;
            for(int i=0;i<4;++i) {
                tap[i]={kind==1 || kind==2 || kind==4 ? .5 : colors[i],
                        kind==0 || kind==2 ? .4 : alphas[i],
                        kind==2 || kind==3 || kind==4 ? normals[i] : Vec{0,0,1}};
            }
            const char* name=kind==0?"linear_albedo":kind==1?"ggx_alpha":kind==2?"ggx_normal":kind==3?"ggx_correlated":"ggx_grazing";
            Tap avg{0,0,{0,0,0}};
            double truth=0,second=0;
            for(int i=0;i<4;++i) {
                avg.albedo+=w[i]*tap[i].albedo;
                avg.alpha+=w[i]*tap[i].alpha;
                avg.normal=avg.normal+tap[i].normal*w[i];
                const double x=eval(tap[i],view,light,rough);
                truth+=w[i]*x; second+=w[i]*x*x;
            }
            const double pre=eval(avg,view,light,rough), variance=std::max(0.,second-truth*truth);
            if(kind==0 && std::abs(pre-truth)>1e-14) throw std::runtime_error("linear case mismatch");
            double independent=0;
            for(int a=0;a<4;++a) for(int b=0;b<4;++b) {
                Tap mixed=tap[b]; mixed.albedo=tap[a].albedo;
                independent+=w[a]*w[b]*eval(mixed,view,light,rough);
            }
            if(!firstCase) std::cout<<",";
            firstCase=false;
            std::cout<<"{\"name\":\""<<name<<"\",\"reference\":"<<truth<<",\"prefilter\":"<<pre
                     <<",\"prefilter_bias\":"<<(pre-truth)<<",\"independent_maps\":"<<independent
                     <<",\"one_sample_variance\":"<<variance<<",\"samples\":[";
            bool firstSpp=true;
            for(int n:spp) {
                std::mt19937_64 rng(seed ^ (0x9e3779b97f4a7c15ULL*unsigned(kind+1)) ^ unsigned(n));
                std::uniform_real_distribution<double> random(0,1);
                double sum=0,squared=0;
                for(int trial=0;trial<trials;++trial) {
                    double estimate=0;
                    for(int j=0;j<n;++j) {
                        const double r=random(rng);
                        double c=0; int idx=3;
                        for(int i=0;i<3;++i) {c+=w[i]; if(r<c) {idx=i; break;}}
                        estimate+=eval(tap[idx],view,light,rough);
                    }
                    estimate/=n;
                    sum+=estimate;
                    const double error=estimate-truth; squared+=error*error;
                }
                const double mean=sum/trials, mse=squared/trials;
                const double se=std::sqrt(variance/(n*double(trials)));
                if(std::abs(mean-truth)>6*se+1e-12) throw std::runtime_error("sample mean exceeds six standard errors");
                if(!firstSpp) std::cout<<",";
                firstSpp=false;
                std::cout<<"{\"spp\":"<<n<<",\"mean\":"<<mean<<",\"bias\":"<<(mean-truth)
                         <<",\"mse\":"<<mse<<",\"predicted_mse\":"<<(variance/n)<<"}";
            }
            std::cout<<"]}";
        }
        std::cout<<"]}\n";
        return 0;
    } catch(const std::exception& e) {std::cerr<<e.what()<<"\n";return 1;}
}
