// Issue 127: homogeneous, index-matched unit sphere, point camera entry.
// Scalar radiance, no NEE inside. The boundary guide is frozen per path.
#include "rt.hpp"
#include <chrono>
#include <iomanip>
#include <iostream>
#include <random>
#include <stdexcept>
using namespace rt;
namespace {
using Clock=std::chrono::steady_clock;
constexpr double tau=6.283185307179586, albedo=.8;
const Vec entry{0,0,1};
struct Random {
    std::mt19937 gen;
    double operator()() { return (gen()+.5)/4294967296.; }
};
Vec sample(Vec n,double z,Random& rng) {
    Vec x=unit(cross(n,std::abs(n.z)<.99?Vec{0,0,1}:Vec{1,0,0}));
    double a=tau*rng();
    return n*z+(x*std::cos(a)+cross(n,x)*std::sin(a))*std::sqrt(std::max(0.,1-z*z));
}
double light(Vec d,Vec axis) {
    return .01+std::exp(12*(dot(d,axis)-1));
}
struct Bin {
    Vec normal{},mean{};
    double mass=0,kappa=0,cdf=0;
};
struct Guide {
    Bin bins[8]{};
    double total=0;
    Guide(Vec axis,Random& rng) {
        // Uniform surface samples and cosine-distributed incoming directions.
        for(int i=0;i<32768;i++) {
            Vec n=sample(entry,2*rng()-1,rng);
            Vec w=sample(n,std::sqrt(rng()),rng);
            double L=light(w,axis);
            auto& b=bins[(n.x>0)+2*(n.y>0)+4*(n.z>0)];
            b.mass+=L;
            b.normal=b.normal+n*L;
            b.mean=b.mean+w*L;
        }
        for(auto& b:bins) {
            if(b.mass<=0) throw std::runtime_error("empty region");
            double r=std::min(.999,length(b.mean)/b.mass);
            b.kappa=r*(3-r*r)/(1-r*r);
            b.normal=unit(b.normal);
            b.mean=unit(b.mean);
            b.cdf=total+=b.mass;
        }
    }
    Vec draw(int mode,Random& rng) const {
        if(mode<=1) return entry;
        double u=rng()*total;
        for(auto& b:bins) if(u<b.cdf) {
            if(mode==2) return b.normal;
            double k=b.kappa;
            double z=k<1e-6 ? 2*rng()-1 : 1+std::log1p(-rng()*(-std::expm1(-2*k)))/k;
            return sample(b.mean,z,rng);
        }
        throw std::runtime_error("CDF");
    }
};
struct Kernel {
    double nu,logRatio;
    Kernel() {
        // Dimensionless diffusion length in mean free paths.
        double lo=1,hi=100;
        for(int i=0;i<64;i++) {
            double v=(lo+hi)*.5;
            if(albedo*v*std::atanh(1/v)>1) lo=v; else hi=v;
        }
        nu=hi;
        logRatio=std::log((nu+1)/(nu-1));
    }
};
double walk(const Guide& guide,const Kernel& k,Vec axis,double sigma,double g,int mode,
            Random& rng,size_t& steps) {
    Vec n=guide.draw(mode,rng),p=entry,d=entry*(-1.);
    double mix=mode?.75:0.,weight=1;
    double directionMix=mode==4?.1:mode==5?0.:mix;
    for(int depth=0;depth<4096;depth++) {
        ++steps;
        double b=dot(p,d),limit=-b+std::sqrt(std::max(0.,b*b+1-dot(p,p)));
        double rate=sigma*(1-dot(n,d)/k.nu);
        double t=-std::log(rng())/(rng()<mix?rate:sigma);
        bool escape=t>=limit;
        double x=std::min(t,limit);
        // At the boundary use survival probability, not collision density.
        double ratio=std::exp((sigma-rate)*x)*(escape?1:rate/sigma);
        weight/=1-mix+mix*ratio;
        if(escape) return weight*light(d,axis);
        p=p+d*t;
        weight*=albedo;
        Vec next;
        double u=rng();
        if(rng()<directionMix) {
            next=sample(n,k.nu-(k.nu+1)*std::exp(-u*k.logRatio),rng);
        } else {
            double a=(1-g*g)/(1-g+2*g*u);
            next=sample(d,g==0?2*u-1:(1+g*g-a*a)/(2*g),rng);
        }
        double v=1+g*g-2*g*dot(d,next);
        double hg=(1-g*g)/(2*v*std::sqrt(v));
        double dw=1/(k.logRatio*(k.nu-dot(n,next)));
        weight*=hg/((1-directionMix)*hg+directionMix*dw);
        d=next;
    }
    throw std::runtime_error("walk limit exceeded");
}
}
int main() {
    Kernel k;
    std::cout<<std::setprecision(12)<<"axis,sigma,g,seed,mode,training_ms,walk_ms,mean,variance,steps\n";
    for(int back:{0,1}) for(double sigma:{.5,3.}) for(double g:{0.,.7}) {
        Vec axis=unit(Vec{.5,0,back?-1.:1.});
        for(unsigned seed=1;seed<=16;seed++) {
            Random pilot{std::mt19937(100000+seed)};
            auto start=Clock::now();
            Guide guide(axis,pilot);
            double train=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
            for(unsigned i=0;i<6;i++) {
                int mode=(i+seed)%6;
                Random rng{std::mt19937(6*seed+mode)};
                double sum=0,sq=0;
                size_t steps=0;
                constexpr int N=16384;
                start=Clock::now();
                for(int j=0;j<N;j++) {
                    double value=walk(guide,k,axis,sigma,g,mode,rng,steps);
                    sum+=value;
                    sq+=value*value;
                }
                if(!std::isfinite(sq)) throw std::runtime_error("nonfinite");
                double ms=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
                std::cout<<back<<","<<sigma<<","<<g<<","<<seed<<","<<mode<<","<<(mode>=2?train:0)
                         <<","<<ms<<","<<sum/N<<","<<(sq-sum*sum/N)/(N-1)<<","<<steps<<"\n";
            }
        }
    }
}
