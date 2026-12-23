#include "rt.hpp"
#include <chrono>
#include <iostream>

using namespace rt;

// Static generated sequence only. Estimate transport per unit emitter intensity.
int main(int argc,char** argv) {
    if(argc!=4) return 2;
    const int rank=std::stoi(argv[1]),seed=std::stoi(argv[2]);
    Options opt;
    opt.shadowRoulette=std::stod(argv[3]);
    if((rank<0 || rank>4) || opt.shadowRoulette<0) return 2;
    const std::string dir="out/multilight/";
    std::vector<Vec> history;
    std::vector<Vec> bins(4);
    if(rank) opt.contributions=&bins;
    for(int f=0;f<6;++f) {
        Scene s;
        s.load(dir+std::to_string(f)+".rt");
        s.build();
        if(s.lights.size()!=4 || s.width!=64 || s.height!=64) return 3;
        const int n=s.width*s.height;
        Stats stats;
        std::vector<Vec> image(n);
        auto start=std::chrono::steady_clock::now();
        history.resize(n*rank);
        double power[4], mean[4]={};
        // Orthogonal projection onto constant intensity within each group.
        // Rank 3 keeps the two independently dimmed left lights separate.
        constexpr int edges[5][5]={{0,4},{0,4},{0,2,4},{0,1,2,4},{0,1,2,3,4}};
        const auto& edge=edges[rank];
        for(int j=0;j<4;++j) {
            Vec c=s.materials[s.primitives[s.lights[j]].material].color;
            if(c.x<=0 || c.x!=c.y || c.x!=c.z) return 3;
            power[j]=c.x;
        }
        for(int j=0;j<rank;++j)
            for(int l=edge[j];l<edge[j+1];++l)
                mean[j]+=power[l]/(edge[j+1]-edge[j]);
        const int spp=(!rank || !f) ? 4 : 2;
        const int prior=f && rank ? 4+2*(f-1) : 0;
        for(int i=0;i<n;++i) {
            auto key=(seed*16+f)^((uint64_t(i)+1)*0xd2b74407b1ce6e93ULL);
            Rng rng(key),shadow(key^0xa0761d6478bd642fULL);
            std::fill(bins.begin(),bins.end(),Vec{});
            Vec sum;
            double u=0,v=0;
            for(int k=0;k<spp;++k) {
                if(k&1) { u=1-u; v=1-v; }
                else { u=rng.uniform(); v=rng.uniform(); }
                sum=sum+trace(s,cameraRay(s,i%s.width+u,i/s.width+v),rng,opt,stats,&shadow);
            }
            Vec value=sum;
            for(int j=0;j<rank;++j) {
                Vec& h=history[i*rank+j];
                value=value+h*mean[j];
                for(int l=edge[j];l<edge[j+1];++l) h=h+bins[l]/power[l];
            }
            image[i]=value/(prior+spp);
        }
        double ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        std::cout<<ms<<" "<<stats.shadow<<" "<<history.capacity()*sizeof(Vec)<<"\n";
        writePfm(dir+"img"+std::to_string(f)+".pfm",s.width,s.height,image);
    }
}
