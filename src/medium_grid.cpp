#include "rt.hpp"
#include <stdexcept>

namespace rt {
namespace {
int addr(int x,int y,int z,int n) { return x+n*(y+n*z); }
}

void Medium::buildGrid(bool hierarchy,bool automatic) {
    emptyBricks=-1;
    for(auto& level:occupied) level.clear();
    if(density.size()!=33*33*33) throw std::invalid_argument("expected 33^3 nodes");
    for(float v:density) if(!std::isfinite(v) || v<0) throw std::invalid_argument("invalid density");
    if(!hierarchy) return;
    for(int l=0;l<=5;++l) {
        int n=32>>l;
        auto& dst=occupied[l];
        dst.resize(n*n*n);
        for(int z=0;z<n;++z) for(int y=0;y<n;++y) for(int x=0;x<n;++x) {
            bool any=false;
            for(int i=0;i<8;++i) {
                int a=i&1,b=(i>>1)&1,c=i>>2;
                any|=l==0 ? density[addr(x+a,y+b,z+c,33)]>0 :
                            occupied[l-1][addr(2*x+a,2*y+b,2*z+c,2*n)]!=0;
            }
            dst[addr(x,y,z,n)]=any;
        }
        if(l==2) {
            emptyBricks=int(std::count(dst.begin(),dst.end(),0));
            if(automatic && emptyBricks<=256) {
                for(auto& level:occupied) level.clear();
                return;
            }
        }
    }
}

// Stratified primary-ray pilot. The mask used to skip is still conservative.
double chooseGridForView(Scene& s) {
    auto& m=s.medium;
    if(m.occupied[2].empty()) throw std::logic_error("view walk needs an occupied grid");
    double total=0,empty=0;
    Stats ignored;
    for(int j=0;j<8;++j) for(int i=0;i<8;++i) {
        Ray ray=cameraRay(s,(i+.5)*s.width/8,(j+.5)*s.height/8);
        Hit hit;
        s.intersect(ray,hit,ignored,s.nodes.empty());
        double a,b;
        if(!m.segment(ray,hit.t,a,b)) continue;
        for(int k=0;k<16;++k) {
            Vec p=ray.o+ray.d*(a+(b-a)*(k+.5)/16);
            int idx=0;
            for(int axis=2;axis>=0;--axis) {
                double u=(p[axis]-m.lo[axis])/(m.hi[axis]-m.lo[axis]);
                idx=idx*8+std::clamp(int(8*u),0,7);
            }
            total+=b-a;
            if(!m.occupied[2][idx]) empty+=b-a;
        }
    }
    double ratio=total>0 ? empty/total : m.emptyBricks/512.;
    if(ratio<=.5) for(auto& level:m.occupied) level.clear();
    return ratio;
}

double Medium::integrate(const Ray& ray,double a,double b,double target,double& event,Stats* stats) const {
    event=b;
    double origin[3],dir[3],inv[3];
    int cell[3];
    for(int j=0;j<3;++j) {
        double scale=32/(hi[j]-lo[j]);
        origin[j]=(ray.o[j]-lo[j])*scale;
        dir[j]=ray.d[j]*scale;
        inv[j]=dir[j]==0 ? 0 : 1/dir[j];
    }
    // Reconstruct the cell after each block jump, correcting rounded boundary hits
    // with the same plane times used to advance. Never skip by a fixed epsilon.
    double t=a, sum=0;
    for(int step=0;t<b;++step) {
        if(step>100) throw std::runtime_error("grid traversal failed to advance");
        for(int j=0;j<3;++j) {
            int k=std::clamp(int(std::floor(origin[j]+dir[j]*t)),0,31);
            if(dir[j]>0 && k<31 && (k+1-origin[j])*inv[j]<=t) ++k;
            if(dir[j]<0 && k>0 && (k-origin[j])*inv[j]<=t) --k;
            cell[j]=k;
        }
        int empty=-1;
        if(!occupied[0].empty()) {
            for(int l=0;l<=5;++l) {
                if(occupied[l][addr(cell[0]>>l,cell[1]>>l,cell[2]>>l,32>>l)]) break;
                empty=l;
            }
        }
        int size=1<<std::max(empty,0);
        double end=b;
        for(int j=0;j<3;++j) if(dir[j]!=0) {
            int plane=(cell[j]/size+(dir[j]>0))*size;
            if(plane>0 && plane<32) end=std::min(end,(plane-origin[j])*inv[j]);
        }
        if(end<=t) throw std::runtime_error("invalid grid interval");
        if(empty>=0) {
            if(stats) ++stats->gridJumps;
            t=end;
            continue;
        }
        if(stats) ++stats->gridCells;
        const float* v=density.data()+addr(cell[0],cell[1],cell[2],33);
        auto sample=[&](double u) {
            double x=std::clamp(origin[0]+dir[0]*u-cell[0],0.,1.);
            double y=std::clamp(origin[1]+dir[1]*u-cell[1],0.,1.);
            double z=std::clamp(origin[2]+dir[2]*u-cell[2],0.,1.);
            auto slice=[&](int k) {
                return (1-y)*((1-x)*v[k]+x*v[k+1])+y*((1-x)*v[k+33]+x*v[k+34]);
            };
            return (1-z)*slice(0)+z*slice(1089);
        };
        auto integral=[&](double stop) {
            double half=(stop-t)/2, mid=t+half, d=half/std::sqrt(3.);
            return half*(sample(mid-d)+sample(mid+d));
        };
        double area=integral(end);
        if(area>0 && sum+area>=target) {
            double left=t,right=end;
            for(int i=0;i<36;++i) {
                double mid=left+(right-left)/2;
                if(sum+integral(mid)<target) left=mid;
                else right=mid;
            }
            event=(left+right)/2;
            return target;
        }
        sum+=area;
        t=end;
    }
    return sum;
}
}
