/* Issue 138. Independent scalar EM sanity check, no third-party code.
   True distribution: uniform background + Bernoulli caustic. */
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <iostream>
#include <random>
#include <vector>

struct Component { double p,mu,var; };
using Model=std::array<Component,4>;

Model fit(const std::vector<double>& x,int k) {
    auto range=std::minmax_element(x.begin(),x.end());
    Model a{};
    for(int j=0;j<k;++j)
        a[j]={1.0/k,*range.first+(*range.second-*range.first)*j/std::max(1,k-1),.01};
    for(int it=0;it<8;++it) {
        Model next{};
        for(double v:x) {
            double logp[4],top=-1e300,total=0;
            for(int j=0;j<k;++j) {
                double d=v-a[j].mu;
                logp[j]=std::log(a[j].p)-.5*(std::log(a[j].var)+d*d/a[j].var);
                top=std::max(top,logp[j]);
            }
            for(int j=0;j<k;++j) total+=(logp[j]=std::exp(logp[j]-top));
            for(int j=0;j<k;++j) {
                double r=logp[j]/total;
                next[j].p+=r;
                next[j].mu+=r*v;
                next[j].var+=r*v*v;
            }
        }
        for(int j=0;j<k;++j) {
            auto& c=next[j];
            if(c.p==0) { a[j].p=0; continue; }
            c.mu/=c.p;
            c.var=std::max(1e-7,c.var/c.p-c.mu*c.mu);
            c.p/=x.size();
            a[j]=c;
        }
    }
    return a;
}

// Emulate round-to-nearest binary16 storage, decode into double for reduction.
// Non-negative, finite component parameters in this synthetic experiment only.
double storage16(double v) {
    if (v==0) return 0;
    const int exponent=std::max(-14,std::ilogb(v));
    return std::ldexp(std::nearbyint(std::ldexp(v,10-exponent)),exponent-10);
}

int main() {
    constexpr int trials=1024;
    std::cout<<"spp,k,misses,model_bytes,fit_us,mean_rmse,clipped_bias,tail_mae,max_moment_error,half_mean_peak,renormalized_peak,half_second_peak\n";
    for(int n:{32,128,512}) for(int k=1;k<=4;++k) {
        std::mt19937 gen(138);
        std::bernoulli_distribution flash(1./128);
        std::uniform_real_distribution<double> bg(.9,1.1);
        int misses=0;
        double err=0,bias=0,tail=0,worst=0,us=0;
        double packed=0,normalized=0,second=0;
        std::vector<double> x(n);
        for(int trial=0;trial<trials;++trial) {
            double m=0,m2=0,clip=0;
            for(double& v:x) {
                v=bg(gen)+(flash(gen)?32.:0.);
                m+=v/n; m2+=v*v/n; clip+=std::min(v,2.)/n;
            }
            misses+=*std::max_element(x.begin(),x.end())<17;
            auto t=std::chrono::steady_clock::now();
            auto a=fit(x,k);
            us+=std::chrono::duration<double,std::micro>(std::chrono::steady_clock::now()-t).count();
            double y=0,y2=0,p=0;
            for(auto c:a) if(c.p>0) {
                y+=c.p*c.mu;
                y2+=c.p*(c.var+c.mu*c.mu);
                p+=.5*c.p*std::erfc((17-c.mu)/std::sqrt(2*c.var));
            }
            if(!std::isfinite(y+y2+p) || std::abs(y-m)>1e-9 || std::abs(y2-m2)>1.01e-7) return 1;
            worst=std::max({worst,std::abs(y-m),std::abs(y2-m2)});
            double mass=0,first16=0,second16=0;
            for(auto c:a) if(c.p>0) {
                const double w=storage16(c.p),u=storage16(c.mu),v=storage16(c.var);
                if(!(w<=65504 && u<=65504 && v<=65504)) return 2;
                mass+=w;
                first16+=w*u;
                second16+=w*(v+u*u);
            }
            if(!(mass>0)) return 3;
            packed=std::max(packed,std::abs(first16-y));
            normalized=std::max(normalized,std::abs(first16/mass-y));
            second=std::max(second,std::abs(second16/mass-y2));
            err+=(y-1.25)*(y-1.25); bias+=clip-1.25; tail+=std::abs(p-1./128);
        }
        std::cout<<n<<','<<k<<','<<misses<<','<<sizeof(Component)*k<<','<<us/trials<<','
                 <<std::sqrt(err/trials)<<','<<bias/trials<<','<<tail/trials<<','<<worst<<','<<packed<<','<<normalized<<','<<second<<'\n';
    }
}
