// Synthetic controls only. Neither StatER's denoiser nor a trained guiding network.
#include <cmath>
#include <iostream>
#include <random>
#include <utility>

int main() {
    // #133: log (Box-Cox lambda=0) with and without lognormal mean correction.
    for(bool rare:{false,true}) {
        std::mt19937 gen(133);
        std::normal_distribution<double> gaussian;
        std::bernoulli_distribution spike(.001);
        double mse[3]{},bias[3]{};
        constexpr int trials=4096,n=256;
        for(int t=0;t<trials;++t) {
            double s=0,l=0,l2=0;
            for(int i=0;i<n;++i) {
                double x=std::exp(gaussian(gen)-.5)+(rare && spike(gen)?100:0);
                s+=x; l+=std::log(x); l2+=std::pow(std::log(x),2);
            }
            double var=(l2-l*l/n)/(n-1);
            double est[]={s/n,std::exp(l/n),std::exp(l/n+.5*var)};
            for(int j=0;j<3;++j) {
                double e=est[j]-(rare?1.1:1.);
                bias[j]+=e/trials;
                mse[j]+=e*e/trials;
            }
        }
        for(int j=0;j<3;++j) std::cout<<rare<<" estimator="<<j<<" bias="<<bias[j]<<" mse="<<mse[j]<<"\n";
    }
    // #132: synthetic hemispherical target in equal-area (azimuth,z).
    // p(u,v)=1+a*cos(2*pi*u)*(2*v-1). Uniform marginals. Compare
    // independent factors against interpolated conditional factors via
    // quadrature of the single-sample importance estimator second moment.
    for(int bins:{0,4,16,64}) {
        double norm=0,var=0;
        constexpr int n=512;
        auto wave=[](double u){return .95*std::cos(6.283185307179586*u);};
        for(int i=0;i<n;++i) {
            double u=(i+.5)/n, x=u*bins, k=std::floor(x);
            double slope=bins ? (1-(x-k))*wave(k/bins)+(x-k)*wave((k+1)/bins) : 0;
            for(int j=0;j<n;++j) {
                double z=2*(j+.5)/n-1;
                double f=1+wave(u)*z,p=1+slope*z;
                norm+=p/(n*n);
                var+=(f-p)*(f-p)/p/(n*n);
            }
        }
        std::cout<<"bins="<<bins<<" mass="<<norm<<" variance="<<var<<"\n";
    }

    // #131: paired temporal control with known mean 1/2. Use independent
    // pilot samples for the coefficient, never estimate it on the test set.
    for(double flip:{0.,.25,.5,1.}) {
        std::mt19937 gen(131);
        std::bernoulli_distribution coin(.5),change(flip);
        double beta=0, fixed=0, learned=0;
        auto draw=[&] {
            double old=coin(gen)?.5:-.5;
            double current=change(gen)?-old:old;
            return std::pair<double,double>{old,current};
        };
        for(int i=0;i<4096;++i) {
            auto [old,current]=draw();
            beta+=old*current/(4096*.25);
        }
        for(int i=0;i<65536;++i) {
            auto [old,current]=draw();
            fixed+=std::pow(current-old,2)/65536;
            learned+=std::pow(current-beta*old,2)/65536;
        }
        std::cout<<"flip="<<flip<<" fixed="<<fixed<<" fitted="<<learned<<" beta="<<beta<<"\n";
    }
}
