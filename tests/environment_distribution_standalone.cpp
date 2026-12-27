#include "environment_distribution.hpp"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cmath>
#include <random>
#include <vector>

int main() {
    using D=rt::EnvironmentDistribution;
    D black(8,4,std::vector<double>(8*4*3,0));
    assert(std::abs(black.pdf({1,0,0})-1/(4*D::pi))<1e-14);
    D blackCdf(2,2,std::vector<double>(2*2*3,0));
    const double expectedBlackCdf[]={.25,.5,.75,1};
    for(size_t i=0;i<4;++i) assert(std::abs(blackCdf.cdf()[i]-expectedBlackCdf[i])<1e-12);
    std::vector<double> pixels(8*4*3,0);
    pixels[(1*8+2)*3]=20;
    D bright(8,4,pixels);
    assert(bright.pdf({0,1,0})>0);
    assert(bright.pdf({0,-1,0})>0);
    std::vector<double> brightCdfPixels(2*2*3,0);
    brightCdfPixels[2*3]=20;
    D brightCdf(2,2,brightCdfPixels);
    const double expectedBrightCdf[]={0,0,1,1};
    for(size_t i=0;i<4;++i) assert(std::abs(brightCdf.cdf()[i]-expectedBrightCdf[i])<1e-12);
    std::mt19937_64 rng(145);
    std::uniform_real_distribution<double> random(0,1);
    double integral=0, inversePdf=0;
    constexpr int n=200000;
    for(int i=0;i<n;++i) {
        auto sample=bright.sample(random(rng),random(rng),random(rng));
        assert(std::abs(sample.pdf-bright.pdf(sample.direction))<1e-12);
        inversePdf+=1/sample.pdf;
        double y=1-2*random(rng), a=2*D::pi*random(rng), r=std::sqrt(1-y*y);
        integral+=bright.pdf({r*std::cos(a),y,r*std::sin(a)});
    }
    assert(std::abs(integral*4*D::pi/n-1)<.03);
    assert(std::abs(inversePdf/n-4*D::pi)<.12);
    bool bad=false;
    try { D invalid(1,1,{-1,0,0}); } catch(const std::invalid_argument&) { bad=true; }
    assert(bad);
}
