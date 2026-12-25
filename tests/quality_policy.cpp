#include "rt.hpp"
#include <iostream>
#include <stdexcept>
#include <string>
using namespace rt;

static void check(bool ok,const char* message) {
    if(!ok) throw std::runtime_error(message);
}

int main() {
    int failures=0;
    try {
        check(parseQualityPolicy("reference")==QualityPolicy::Reference,"parse reference");
        check(parseQualityPolicy("fast")==QualityPolicy::Fast,"parse fast");
        check(parseQualityPolicy("custom")==QualityPolicy::Custom,"parse custom");
        bool threw=false;
        try { parseQualityPolicy("bogus"); } catch(const std::exception&) { threw=true; }
        check(threw,"unknown policy name throws");

        Options ref;
        ref.directBudget=123; ref.directBound=456; ref.shadowRoulette=7;
        ref.rrDepth=3; ref.rrGuide=0.5; ref.nee=false;
        applyQualityPolicy(ref,QualityPolicy::Reference);
        check(ref.directBound==0 && ref.directBudget==0,
              "reference clears biased contribution-omission thresholds");
        check(ref.shadowRoulette==0 && ref.rrDepth==0 && ref.rrGuide==0,
              "reference disables stochastic shadow/path termination gambles");
        check(ref.nee==true,"reference keeps exact NEE+MIS enabled");

        Options fast;
        fast.directBudget=5; fast.shadowRoulette=2; fast.rrDepth=4;
        applyQualityPolicy(fast,QualityPolicy::Fast);
        check(fast.directBudget==5 && fast.shadowRoulette==2 && fast.rrDepth==4,
              "fast is permissive: explicit experimental thresholds are retained");

        Options custom;
        custom.directBound=9;
        applyQualityPolicy(custom,QualityPolicy::Custom);
        check(custom.directBound==9,"custom leaves all control to explicit flags");

        std::cout<<"quality policy tests passed\n";
    } catch(const std::exception& e) {
        std::cerr<<"quality policy test failure: "<<e.what()<<"\n";
        failures=1;
    }
    return failures;
}
