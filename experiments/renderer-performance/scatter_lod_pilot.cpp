// Synthetic feasibility tests, no external assets or model weights.
#include <algorithm>
#include <cmath>
#include <iostream>
#include <random>

// #137. Scalar bundle with a constant continuation probability q per event.
// Fit a 1-hidden-layer ReLU spline to Monte Carlo counts from order three on.
static void hair() {
    std::mt19937 rng(137);
    constexpr int n=16;
    double mean[n+1]{};
    for(int i=1;i<=n;++i) {
        std::geometric_distribution<int> sample(1.0-.9*i/n);
        for(int j=0;j<65536;++j) mean[i]+=std::max(0,sample(rng)-2)/65536.;
    }
    for(double upper:{.9,.98}) {
        double error=0, truncation=0, worst=0;
        for(int i=0;i<10000;++i) {
            double q=upper*(i+.5)/10000, x=q*n/.9;
            double predicted=mean[0]+(mean[1]-mean[0])*x;
            for(int j=1;j<n;++j)
                predicted+=(mean[j+1]-2*mean[j]+mean[j-1])*std::max(0.,x-j);
            double ref=q*q*q/(1-q);
            error+=(ref-predicted)*(ref-predicted);
            truncation+=ref*ref;
            worst=std::max(worst,std::abs(ref-predicted));
        }
        std::cout<<"hair upper="<<upper<<" truncated="<<std::sqrt(truncation/10000)
                 <<" relu="<<std::sqrt(error/10000)<<" peak="<<worst<<"\n";
    }
}

// #136. Unit Gaussian envelope along a ray. Infinite and clipped integrals
// differ even when high longitudinal frequencies cancel on the full line.
static void gabor() {
    int skipped=0;
    double full=0,half=0;
    for(int i=0;i<100;++i) {
        double omega=8*(i+.5)/100;
        if(std::exp(-.5*omega*omega)>1e-3) continue;
        ++skipped;
        double a=0,b=0;
        for(int j=-8192;j<8192;++j) {
            double t=(j+.5)/1024;
            double v=std::exp(-.5*t*t)*std::cos(omega*t+.7853981633974483)/1024;
            a+=v;
            if(j>=0) b+=v;
        }
        full=std::max(full,std::abs(a));
        half=std::max(half,std::abs(b));
    }
    std::cout<<"gabor skipped="<<skipped<<"/100 peak_full="<<full<<" peak_half="<<half<<"\n";
}

int main() { hair(); gabor(); }
