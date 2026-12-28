// Issue 89. Enumerate both outcomes of a Bernoulli visibility verification.
// A stale learned score is simulated by a shifted hard shadow, no model training.
#include <cmath>
#include <iostream>
#include <stdexcept>

int main() {
    for(int shift : {0,1,8}) for(double p : {0.125,0.5,1.0}) {
        double bias=0, variance=0, naive=0;
        int leaks=0, dark=0;
        for(int i=0;i<1024;++i) {
            auto shadow=[](int x){return (x%32)<2;};
            const double f=shadow(i)?0:1, g=shadow(i+shift)?0:1;
            const double verified=g+(f-g)/p;
            double mean=p*verified+(1-p)*g;
            if(std::abs(mean-f)>1e-12) throw std::runtime_error("biased residual");
            leaks+=g>f;
            dark+=g<f;
            bias+=mean-f;
            naive+=g-f;
            variance+=p*(verified-f)*(verified-f)+(1-p)*(g-f)*(g-f);
        }
        std::cout<<"shift="<<shift<<" p="<<p<<" leaks="<<leaks<<" dark="<<dark
                 <<" naive_bias="<<naive/1024<<" corrected_bias="<<bias/1024
                 <<" mse="<<variance/1024<<'\n';
    }
}
