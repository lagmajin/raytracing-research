// Parallel slices of a projected spherical cap, isolated from the scene parser.
// Surface normal +Z, cap axis (sin(beta),0,cos(beta)). Angles in radians.
#include "rt.hpp"
#include <chrono>
#include <iostream>
#include <random>
#include <stdexcept>

using namespace rt;

struct Cap {
    double a,b,s,c,r,k,cut,limit,total;
    Cap(double alpha,double beta): a(alpha),b(beta),s(std::sin(b)),c(std::cos(b)),
        r(std::sin(a)),k(std::cos(a)) {
        if(!(a>0 && a<pi/2 && b>=0 && b<pi/2+a)) throw std::invalid_argument("empty or invalid cap");
        cut=s>k ? std::sqrt(std::max(0.,1-k*k/(s*s))) : 0.;
        limit=c>=0 ? r : cut;
        total=2*area(limit);
    }
    static double primitive(double radius,double y) {
        return .5*(y*std::sqrt(std::max(0.,radius*radius-y*y))+
                   radius*radius*std::asin(std::min(1.,y/radius)));
    }
    double area(double y) const {
        double t=std::min(y,cut);
        double clipped=primitive(1,t)-s*k*t+c*primitive(r,t);
        return clipped+2*c*(primitive(r,y)-primitive(r,t));
    }
    static constexpr int bins=128;
    std::array<double,bins+1> table;
    void prepare() {
        table.front()=0;
        for(int i=1;i<bins;++i) table[i]=invert(.5+.5*i/bins);
        table.back()=limit;
    }
    double invert(double u) const {
        double target=std::abs(u-.5)*total;
        double lo=0,hi=limit;
        for(int i=0;i<25;++i) {
            double mid=.5*(lo+hi);
            if(area(mid)<target) lo=mid;
            else hi=mid;
        }
        return .5*(lo+hi);
    }
    Vec project(double u,double v,bool lookup,double& weight) const {
        double y,dy=0;
        if(lookup) {
            double t=std::abs(u-.5)*(2*bins);
            int i=std::min(int(t),bins-1);
            dy=table[i+1]-table[i];
            y=table[i]+dy*(t-i);
        } else y=invert(u);
        double dx=c*std::sqrt(std::max(0.,r*r-y*y));
        double left=s*k-dx,right=y<cut ? std::sqrt(1-y*y) : s*k+dx;
        // The piecewise linear inverse has a different Jacobian.
        weight=lookup ? (right-left)*2*bins*dy : total;
        double x=left+(right-left)*v;
        return {x,u<.5 ? -y : y,std::sqrt(std::max(0.,1-x*x-y*y))};
    }
    Vec cone(double u,double v) const {
        double z=1-(1-k)*u, rad=std::sqrt(1-z*z);
        double x=rad*std::cos(2*pi*v);
        return {s*z+c*x,rad*std::sin(2*pi*v),c*z-s*x};
    }
};

int main() {
    constexpr int runs=8192;
    std::mt19937 rng(42);
    std::uniform_real_distribution<double> draw;
    std::vector<Vec> uv;
    for(int j=0;j<runs;++j) for(int i=0;i<4;++i)
        uv.push_back({((i&1)+draw(rng))*.5,((i>>1)+draw(rng))*.5,0});
    for(int angle:{0,60,85,100,109}) {
        Cap cap(20*pi/180,angle*pi/180);
        // Independent polar midpoint integration over solid angle, no occlusion.
        double check=0;
        for(int j=0;j<512;++j) for(int i=0;i<1024;++i)
            check+=std::max(0.,cap.cone((j+.5)/512,(i+.5)/1024).z);
        check*=2*pi*(1-cap.k)/(512*1024);
        if(std::abs(check-cap.total)>2e-6) return 1;
        auto t0=std::chrono::steady_clock::now();
        cap.prepare();
        double prep=std::chrono::duration<double,std::micro>(std::chrono::steady_clock::now()-t0).count();
        for(int projected:{0,1,2}) {
            double sum=0,mse=0,unblocked=0;
            int wasted=0;
            // An edge parallel to X hides directions below the specified Y.
            double threshold=.23*cap.limit, truth=.5*cap.total-cap.area(threshold);
            auto start=std::chrono::steady_clock::now();
            for(int j=0;j<runs;++j) {
                double estimate=0;
                for(int i=0;i<4;++i) {
                    double w=0;
                    Vec t=uv[4*j+i],d=projected ? cap.project(t.x,t.y,projected==2,w) : cap.cone(t.x,t.y);
                    if(projected && (d.z<0 || cap.s*d.x+cap.c*d.z<cap.k-1e-10 ||
                                      std::abs(dot(d,d)-1)>1e-10)) return 2;
                    if(d.z<=0) ++wasted;
                    if(!projected) w=2*pi*(1-cap.k)*std::max(0.,d.z);
                    unblocked+=w;
                    if(d.y>threshold) estimate+=.25*w;
                }
                sum+=estimate;
                mse+=(estimate-truth)*(estimate-truth);
            }
            double ns=std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count()/(4*runs);
            std::cout<<"{\"angle\":"<<angle<<",\"projected\":"<<projected<<",\"ns\":"<<ns
                     <<",\"prep_us\":"<<(projected==2 ? prep : 0)<<",\"wasted\":"<<wasted<<",\"area\":"<<cap.total<<",\"check\":"<<check
                     <<",\"full_mean\":"<<unblocked/(4*runs)<<",\"truth\":"<<truth
                     <<",\"bias\":"<<sum/runs-truth<<",\"mse\":"<<mse/runs<<"}\n";
        }
    }
}
