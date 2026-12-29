/* Single diffuse receiver, unit radiance. An opaque half plane at half
   distance clips the light at u=cut. Reference is the exact visible quad. */
#include "projected_quad.hpp"
#include <random>
#include <iostream>

int main() {
    using namespace rt;
    Vec n{0,1,0};
    for(double h:{.12,1.,20.}) {
        Primitive light{Shape::Quad,0,{-1,h,-1},{2,0,0},{0,0,2}};
        double full=detail::quadMass(light.p,light.u,light.v,n);
        for(double cut:{.1,.5,1.}) {
            double truth=detail::quadMass(light.p,light.u*cut,light.v,n)/full;
            for(int spp:{1,4,16,64}) for(bool split:{false,true}) {
                std::mt19937 gen(42);
                std::uniform_real_distribution<double> draw;
                double sum[2]={},mse[2]={};
                constexpr int runs=16384;
                for(int i=0;i<runs;++i) {
                    double num=0,den=0;
                    for(int j=0;j<spp;++j) {
                        double x=draw(gen),y=draw(gen);
                        double pdf=split ? detail::projectedQuad<true>(light,{},n,x,y) : 1.;
                        Vec p=light.p+x*light.u+y*light.v;
                        double d2=dot(p,p), w=4*h*h/(d2*d2*pdf);
                        den+=w;
                        if(x<cut) num+=w;
                    }
                    double e[]={num/(spp*full)-truth,num/den-truth};
                    for(int k=0;k<2;++k) {
                        sum[k]+=e[k];
                        mse[k]+=e[k]*e[k];
                    }
                }
                std::cout<<"{\"height\":"<<h<<",\"cut\":"<<cut<<",\"split\":"<<split
                         <<",\"spp\":"<<spp<<",\"truth\":"<<truth;
                for(int k=0;k<2;++k) {
                    const char* name=k?"ratio":"plain";
                    std::cout<<",\""<<name<<"_bias\":"<<sum[k]/runs
                             <<",\""<<name<<"_mse\":"<<mse[k]/runs;
                }
                std::cout<<"}\n";
            }
        }
    }
}
