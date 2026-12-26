// Independent CPU Light Mix renderer. Each light is rendered as unit white
// so the stored RGB coefficients can be changed even from an original zero.
#include "rt.hpp"
#include "environment_distribution.hpp"
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

using namespace rt;
namespace fs=std::filesystem;

static std::string jsonQuote(const std::string& input) {
    std::ostringstream out; out<<'"';
    for(unsigned char c:input) {
        if(c=='"' || c=='\\') out<<'\\'<<char(c);
        else if(c<0x20) out<<"\\u00"<<std::hex<<std::setw(2)<<std::setfill('0')<<unsigned(c)<<std::dec;
        else out<<char(c);
    }
    out<<'"'; return out.str();
}

int main(int argc,char** argv) try {
    if(argc<6) {
        std::cerr<<"usage: rt_light_mix scene.rt new_output_directory spp seed max_depth [--env-nee] [--env-uniform-share VALUE]\n";
        return 2;
    }
    bool environmentNee=false,environmentShareSpecified=false;
    double environmentUniformShare=.1;
    for(int i=6;i<argc;++i) {
        std::string arg=argv[i];
        if(arg=="--env-nee" && !environmentNee) environmentNee=true;
        else if(arg=="--env-uniform-share" && i+1<argc && !environmentShareSpecified) {
            environmentShareSpecified=true;
            std::string value=argv[++i]; size_t consumed=0;
            environmentUniformShare=std::stod(value,&consumed);
            if(consumed!=value.size() || !std::isfinite(environmentUniformShare) ||
               environmentUniformShare<1e-6 || environmentUniformShare>1)
                throw std::runtime_error("--env-uniform-share requires a finite value in [1e-6,1]");
        } else throw std::runtime_error("unknown or repeated Light Mix option: "+arg);
    }
    if(environmentShareSpecified && !environmentNee) throw std::runtime_error("--env-uniform-share requires --env-nee");
    const int spp=std::stoi(argv[3]),depth=std::stoi(argv[5]);
    const uint64_t seed=std::stoull(argv[4]);
    if(spp<1 || depth<1 || depth>1024) throw std::runtime_error("invalid spp or max_depth");
    const fs::path dir=argv[2];
    if(fs::exists(dir)) throw std::runtime_error("output directory already exists");
    Scene scene; scene.load(argv[1]);
    if(scene.medium.enabled) throw std::runtime_error("Light Mix currently supports surface scenes only");
    if(environmentNee && !scene.hasEnv()) throw std::runtime_error("--env-nee requires an environment");
    std::unique_ptr<EnvironmentDistribution> distribution;
    if(environmentNee) {
        std::vector<double> rgb;
        if(scene.envPixels.empty()) rgb={scene.envColor.x,scene.envColor.y,scene.envColor.z};
        else {
            rgb.reserve(scene.envPixels.size()*3);
            for(Vec pixel:scene.envPixels) { rgb.push_back(pixel.x); rgb.push_back(pixel.y); rgb.push_back(pixel.z); }
        }
        distribution=std::make_unique<EnvironmentDistribution>(scene.envPixels.empty()?1:scene.envWidth,
            scene.envPixels.empty()?1:scene.envHeight,rgb,environmentUniformShare);
    }
    const size_t pixels=size_t(scene.width)*size_t(scene.height),count=scene.lights.size();
    constexpr size_t maxBytes=512u*1024u*1024u;
    if(pixels==0 || count>4096 || pixels>maxBytes/sizeof(Vec)/(count+3))
        throw std::runtime_error("Light Mix image and layers exceed 512 MiB limit");
    std::vector<Vec> original; original.reserve(count);
    for(int id:scene.lights) original.push_back(scene.materials.at(scene.primitives.at(id).material).color);
    // All emitter surfaces become white; their original RGB is restored by
    // multiplying the independent linear contribution layers below.
    for(auto& material:scene.materials) if(material.kind==Kind::Light) material.color={1,1,1};
    scene.build();
    std::vector<std::vector<Vec>> layers(count,std::vector<Vec>(pixels));
    std::vector<Vec> remainder(pixels),environment(pixels),beauty(pixels),bins(count);
    Options options; options.maxDepth=depth; options.contributions=&bins;
    options.environmentDistribution=distribution.get();
    Vec environmentSum{},remainderSum{};
    options.environmentContribution=&environmentSum;
    options.remainderContribution=&remainderSum;
    Stats stats;
    const CameraFrame camera=makeCameraFrame(scene);
    for(size_t i=0;i<pixels;++i) {
        Rng rng(seed^((uint64_t(i)+1)*0xd2b74407b1ce6e93ULL));
        environmentSum={}; remainderSum={};
        std::fill(bins.begin(),bins.end(),Vec{});
        for(int k=0;k<spp;++k) {
            const double u=rng.uniform(),v=rng.uniform();
            double lensU=-1,lensV=-1;
            if(scene.aperture>0) { lensU=rng.uniform(); lensV=rng.uniform(); }
            const Ray ray=cameraRay(camera,double(i%scene.width)+u,double(i/scene.width)+v,lensU,lensV);
            trace(scene,ray,rng,options,stats);
        }
        for(size_t l=0;l<count;++l) {
            layers[l][i]=bins[l]/spp;
            beauty[i]=beauty[i]+layers[l][i]*original[l];
        }
        environment[i]=environmentSum/spp;
        remainder[i]=remainderSum/spp;
        beauty[i]=beauty[i]+remainder[i]+environment[i];
    }
    // PFM stores float32; reject overflow before creating any output files.
    auto checkFinite=[](const Vec& v) {
        constexpr double limit=std::numeric_limits<float>::max();
        if(!std::isfinite(v.x) || !std::isfinite(v.y) || !std::isfinite(v.z) ||
           std::abs(v.x)>limit || std::abs(v.y)>limit || std::abs(v.z)>limit)
            throw std::runtime_error("Light Mix layer exceeds finite float32");
    };
    for(const Vec& v:beauty) checkFinite(v);
    for(const Vec& v:remainder) checkFinite(v);
    for(const Vec& v:environment) checkFinite(v);
    for(const auto& layer:layers) for(const Vec& v:layer) checkFinite(v);
    if(!fs::create_directories(dir)) throw std::runtime_error("cannot create output directory");
    writePfm((dir/"beauty.pfm").string(),scene.width,scene.height,beauty);
    writePfm((dir/"remainder.pfm").string(),scene.width,scene.height,remainder);
    writePfm((dir/"environment.pfm").string(),scene.width,scene.height,environment);
    std::ofstream manifest(dir/"manifest.json");
    if(!manifest) throw std::runtime_error("cannot write manifest");
    manifest<<std::setprecision(17)<<"{\n  \"format\": \"rt-light-mix-v2\",\n  \"width\": "<<scene.width
            <<", \"height\": "<<scene.height<<", \"spp\": "<<spp<<", \"seed\": "<<seed
            <<", \"max_depth\": "<<depth<<", \"environment_nee\": "<<(environmentNee?"true":"false")
            <<", \"environment_uniform_share\": "<<environmentUniformShare
            <<",\n  \"remainder\": \"remainder.pfm\",\n  \"environment\": \"environment.pfm\",\n  \"lights\": [\n";
    for(size_t l=0;l<count;++l) {
        std::ostringstream filename;
        filename<<"light_"<<std::setw(4)<<std::setfill('0')<<l<<".pfm";
        writePfm((dir/filename.str()).string(),scene.width,scene.height,layers[l]);
        const int primitive=scene.lights[l];
        const std::string name=size_t(primitive)<scene.primitiveObjects.size()?scene.primitiveObjects[primitive]:"";
        manifest<<"    {\"index\": "<<l<<", \"primitive\": "<<primitive<<", \"object\": "<<jsonQuote(name)<<", \"file\": \""<<filename.str()
                <<"\", \"rgb\": ["<<original[l].x<<", "<<original[l].y<<", "<<original[l].z<<"]}"
                <<(l+1<count?",":"")<<'\n';
    }
    manifest<<"  ]\n}\n";
    if(!manifest) throw std::runtime_error("failed writing manifest");
    std::cout<<"lights="<<count<<" size="<<scene.width<<"x"<<scene.height<<" spp="<<spp<<'\n';
} catch(const std::exception& e) {
    std::cerr<<"rt_light_mix: "<<e.what()<<'\n';
    return 1;
}
