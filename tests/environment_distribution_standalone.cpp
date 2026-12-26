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
    std::vector<double> pixels(8*4*3,0);
    pixels[(1*8+2)*3]=20;
    D bright(8,4,pixels);
    assert(bright.pdf({0,1,0})>0);
    assert(bright.pdf({0,-1,0})>0);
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
