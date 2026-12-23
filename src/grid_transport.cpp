#include <algorithm>
#include <chrono>
#include <cmath>
#include <iostream>
#include <random>
#include <vector>

// Parallel oblique rays. Each ray stays in one XY cell column, crossing 64 z cells.
constexpr int n=64, b=4, m=n/b;
using Clock=std::chrono::steady_clock;
int index3(int x,int y,int z,int side) { return (z*side+y)*side+x; }
struct Grid {
    std::vector<double> rho=std::vector<double>((n+1)*(n+1)*(n+1));
    std::vector<unsigned char> mask=std::vector<unsigned char>(m*m*m);
    double& at(int x,int y,int z) { return rho[index3(x,y,z,n+1)]; }
    void build(bool halo) {
        std::fill(mask.begin(),mask.end(),0);
        for(int z=0;z<n;z+=b) for(int y=0;y<n;y+=b) for(int x=0;x<n;x+=b) {
            auto& occupied=mask[index3(x/b,y/b,z/b,m)];
            for(int k=0;k<b+halo;++k) for(int j=0;j<b+halo;++j) for(int i=0;i<b+halo;++i)
                occupied|=at(x+i,y+j,z+k)>0;
        }
    }
    double sample(int x,int y,int z,double t) {
        double u=.05+.9*(z+t)/n, v=.85-.7*(z+t)/n;
        auto plane=[&](int k) {
            return (1-v)*((1-u)*at(x,y,k)+u*at(x+1,y,k))
                  +v*((1-u)*at(x,y+1,k)+u*at(x+1,y+1,k));
        };
        return (1-t)*plane(z)+t*plane(z+1);
    }
    int render(int points,bool skip,std::vector<double>& out) {
        int cells=0;
        for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            double tau=0;
            for(int z=0;z<n;z+=b) {
                if(skip && !mask[index3(x/b,y/b,z/b,m)]) continue;
                cells+=b;
                for(int k=z;k<z+b;++k) {
                    auto f=[&](double t){ return sample(x,y,k,t); };
                    if(points==2) tau+=(f(.5-std::sqrt(1./12))+f(.5+std::sqrt(1./12)))/2;
                    else if(points==3) tau+=(f(0)+4*f(.5)+f(1))/6;
                    else for(int j=0;j<points;++j) tau+=f((j+.5)/points)/points;
                }
            }
            out[y*n+x]=std::exp(-tau*std::sqrt(1+1.3/(n*n))/n);
        }
        return cells;
    }
};
int main() {
    std::mt19937 rng(42);
    std::cout<<"scene,trial,points,mask,cells,build_ms,render_ms,max_error,mean_T\n";
    for(int scene=0;scene<3;++scene) {
        Grid g;
        for(int z=0;z<=n;++z) for(int y=0;y<=n;++y) for(int x=0;x<=n;++x) {
            int d=(x-32)*(x-32)+(y-32)*(y-32)+(z-32)*(z-32);
            if(scene==0 && d<144) g.at(x,y,z)=10*(1-d/144.);
            if(scene==1) g.at(x,y,z)=1+(rng()%100)*.02;
            if(scene==2 && z==32) g.at(x,y,z)=16;
        }
        std::vector<double> ref(n*n),out(n*n);
        g.render(3,false,ref);
        std::vector<std::pair<int,int>> cases={{8,0},{8,1},{2,0},{2,1},{2,2}};
        for(int trial=0;trial<11;++trial) {
            std::shuffle(cases.begin(),cases.end(),rng);
            for(auto [points,mask]:cases) {
                auto a=Clock::now();
                if(mask) g.build(mask==1);
                auto t=Clock::now();
                int cells=g.render(points,mask!=0,out);
                auto end=Clock::now();
                double err=0,avg=0;
                for(int i=0;i<n*n;++i) {
                    err=std::max(err,std::abs(out[i]-ref[i]));
                    avg+=out[i]/(n*n);
                }
                if(points==2 && mask!=2 && err>1e-12) return 1;
                if(scene==2 && mask==2 && err<.09) return 2;
                if(scene==2 && mask==1 && std::abs(avg-std::exp(-.25*std::sqrt(1+1.3/(n*n))))>1e-11) return 3;
                using Ms=std::chrono::duration<double,std::milli>;
                std::cout<<scene<<","<<trial<<","<<points<<","<<mask<<","<<cells<<","
                         <<Ms(t-a).count()<<","<<Ms(end-t).count()<<","<<err<<","<<avg<<"\n";
            }
        }
    }
}
