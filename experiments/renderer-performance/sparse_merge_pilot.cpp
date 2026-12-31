// Independent CPU controls for #135 and #134. These are not trained FSSA or VCM.
#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <random>

constexpr int width=1024;
using Row=std::array<double,width>;
double field(double x,int offset=0) {
    return 0.1+0.5*(x>=400+offset)+2.0*std::exp(-std::pow((x-650-offset)/3.,2));
}

int main() {
    for(int shift:{0,16,32}) {
        // Extend the original paired control with a fixed uncertainty radius.
        for(int budget:{128,256,512,1024}) for(int mode:{0,1,2,3}) {
            const int radius=mode>=2 ? 16 : 0;
            Row mass{};
            int high=0;
            if(mode) for(int i=0;i<width;++i) {
                if(std::abs(field(i+2,shift)-field(i-2,shift))<=.01) continue;
                for(int j=std::max(0,i-radius);j<=std::min(width-1,i+radius);++j)
                    if(!mass[j]) { mass[j]=1; ++high; }
            }
            // Spend part of the same budget testing the outside of each
            // predicted interval. Reuse those observations during reconstruction.
            Row probes{};
            int used=0;
            if(mode==3) {
                bool stale=false;
                for(int i=1;i+1<width;++i) {
                    if(mass[i] || (!mass[i-1] && !mass[i+1])) continue;
                    probes[i]=field(i);
                    ++used;
                    stale |= std::abs(probes[i]-field(i,shift))>.01;
                }
                if(stale) { mass.fill(0); high=0; }
            }
            if(high+used>=budget) return 2;
            std::mt19937 rng(135);
            std::uniform_real_distribution<double> u;
            double error=0;
            for(int trial=0;trial<256;++trial) {
                Row samples=probes;
                double carry=u(rng);
                int count=used;
                for(int i=0;i<width;++i) {
                    if(probes[i]) continue;
                    carry+=mass[i] ? 1. : double(budget-high-used)/(width-high-used);
                    if(carry>=1) { carry-=1; samples[i]=field(i); ++count; }
                }
                if(count!=budget) return 1;
                for(int i=0;i<width;++i) {
                    int l=i,r=i;
                    while(l>0 && !samples[l]) --l;
                    while(r<width-1 && !samples[r]) ++r;
                    double y=samples[l] && samples[r] ? .5*(samples[l]+samples[r]) : samples[l]+samples[r];
                    error+=std::pow(y-field(i),2);
                }
            }
            std::cout<<"history_shift="<<shift<<" budget="<<budget<<" mode="<<mode<<" mse="<<error/(width*256)<<"\n";
        }
    }
    // Photon density control on a periodic unit-spaced receiver. Equal photon
    // budget per trial; the box filter trades variance for spatial bias.
    for(int radius:{0,2,8,32}) {
        std::mt19937 rng(134);
        std::uniform_int_distribution<int> position(0,width-1);
        double err=0,peak=0;
        for(int trial=0;trial<256;++trial) {
            Row row{};
            for(int j=0;j<width*16;++j) {
                int x=position(rng);
                for(int k=-radius;k<=radius;++k)
                    row[(x+k+width)%width]+=field(x)/(16*(2*radius+1));
            }
            for(int x=0;x<width;++x) err+=std::pow(row[x]-field(x),2);
            peak+=row[650];
        }
        std::cout<<"radius="<<radius<<" mse="<<err/(256*width)<<" peak_mean="<<peak/256<<"\n";
    }
}
