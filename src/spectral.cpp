#include "rt.hpp"
#include "spectral_layout.hpp"
#include <chrono>
#include <fstream>
#include <sstream>
#include <stdexcept>

namespace rt {
namespace {
constexpr size_t maxMaterials=8;
constexpr size_t maxSamples=4096;
struct Band {
    Vec weight;
    std::array<double,maxMaterials> reflectance{};
};

struct Spectrum {
    std::vector<size_t> materials;
    std::vector<Band> bands;
};

Spectrum readSpectrum(const std::string& path,const Scene& scene) {
    std::ifstream input(path);
    if(!input) throw std::runtime_error("cannot open spectral table: "+path);
    Spectrum spectrum;
    std::string line;
    size_t lineNumber=0;
    double previous=0;
    while(std::getline(input,line)) {
        ++lineNumber;
        auto fail=[&](const std::string& message) {
            throw std::runtime_error(path+":"+std::to_string(lineNumber)+": "+message);
        };
        auto hash=line.find('#');
        if(hash!=std::string::npos) line.resize(hash);
        std::istringstream row(line);
        row>>std::ws;
        if(row.eof()) continue;
        if(spectrum.materials.empty()) {
            for(const char* label:{"nm","X","Y","Z"}) {
                std::string token;
                if(!(row>>token) || token!=label) fail("expected nm X Y Z followed by material names");
            }
            std::string name;
            while(row>>name) {
                auto it=std::find(scene.materialNames.begin(),scene.materialNames.end(),name);
                if(it==scene.materialNames.end()) fail("unknown spectral material "+name);
                size_t id=size_t(it-scene.materialNames.begin());
                auto& ids=spectrum.materials;
                Kind kind=scene.materials.at(id).kind;
                if(kind==Kind::Light || kind==Kind::Unlit || std::find(ids.begin(),ids.end(),id)!=ids.end())
                    fail("expected a unique scattering material: "+name);
                if(ids.size()==maxMaterials) fail("at most eight spectral materials");
                ids.push_back(id);
            }
            if(spectrum.materials.empty()) fail("missing spectral material names");
            continue;
        }
        if(spectrum.bands.size()==maxSamples) fail("too many wavelengths");
        Band band;
        double nm;
        auto& w=band.weight;
        if(!(row>>nm>>w.x>>w.y>>w.z) || !std::isfinite(nm) || nm<=previous ||
           !std::isfinite(w.x+w.y+w.z) || w.x<0 || w.y<0 || w.z<0)
            fail("expected increasing positive wavelengths and nonnegative XYZ weights");
        previous=nm;
        for(size_t k=0;k<spectrum.materials.size();++k) {
            auto& rho=band.reflectance[k];
            if(!(row>>rho) || !(rho>=0 && rho<=1)) fail("reflectance outside [0,1] or missing");
        }
        std::string extra;
        if(row>>extra) fail("trailing spectral input");
        spectrum.bands.push_back(band);
    }
    if(input.bad() || spectrum.bands.empty()) throw std::runtime_error("missing spectral data in "+path);
    return spectrum;
}

// Equal spectral factors share a counter even when the directional scattering
// laws are different. Compact left to right, leaving unread columns intact.
// A paired run may merge two columns only if both tables agree on equality.
void assignColumns(Spectrum& first,Spectrum& second,std::vector<Material>& materials) {
    size_t unique=0;
    for(size_t k=0;k<first.materials.size();++k) {
        auto id=first.materials[k];
        size_t dst=0;
        for(;dst<unique;++dst) {
            auto same=[&](const Band& b){return b.reflectance[dst]==b.reflectance[k];};
            if(std::all_of(first.bands.begin(),first.bands.end(),same) &&
               std::all_of(second.bands.begin(),second.bands.end(),same)) break;
        }
        if(dst==unique) {
            if(dst!=k) {
                for(auto& b:first.bands) b.reflectance[dst]=b.reflectance[k];
                for(auto& b:second.bands) b.reflectance[dst]=b.reflectance[k];
                first.materials[dst]=id;
            }
            ++unique;
        }
        materials.at(id).spectralColumn=uint32_t(dst);
    }
    first.materials.resize(unique);
    if(!second.materials.empty()) second.materials=first.materials;
}

// Elastic, wavelength-independent path sampling. The ordered material
// sequence only affects geometry. Its spectral product depends on the counts.
// Each unique product gets one canonical parent for integration, even when
// many paths (e.g. red/teal and teal/red) share the same integrated response.
Vec compileSteps(const Spectrum& spectrum,const Spectrum& second,SpectralTable& table) {
    const auto columns=uint32_t(spectrum.materials.size());
    const auto layout=makeSpectralLayout(columns,table.maxDepth-1,
                                         spectrum.bands.size()+second.bands.size());
    const auto& states=layout.states;
    const auto& children=layout.children;
    auto integrate=[&](const Spectrum& source) {
        std::vector<Vec> integrated(states.size());
        std::vector<double> product(states.size(),1);
        for(const auto& band:source.bands) {
            integrated[0]=integrated[0]+band.weight;
            for(size_t i=1;i<states.size();++i) {
                const auto& s=states[i];
                product[i]=product[s.parent]*band.reflectance[s.column];
                integrated[i]=integrated[i]+band.weight*product[i];
            }
        }
        Vec white=integrated[0];
        if(!(white.y>0) || !std::isfinite(white.x+white.y+white.z))
            throw std::runtime_error("spectral white must have finite XYZ and positive Y");
        return integrated;
    };
    auto integrated=integrate(spectrum);
    if(!second.bands.empty()) {
        auto other=integrate(second);
        table.secondWavelengths=second.bands.size();
        table.responses.reserve(states.size());
        for(size_t i=0;i<states.size();++i)
            table.responses.push_back({integrated[i],other[i]});
    }
    // The path throughput telescopes. Nonnegative weights guarantee that once
    // a channel vanishes, all of its descendants vanish as well.
    auto ratio=[](double b,double a) { return a>0 ? b/a : 0.; };
    table.steps.reserve(children.size());
    for(size_t i=0;i<children.size();++i) {
        const Vec a=integrated[i/columns],b=integrated[children[i]];
        // With a pair, keep geometric throughput achromatic and apply the
        // two absolute responses at emission. A zero in one cannot kill the other.
        Vec factor=table.responses.empty() ? Vec{ratio(b.x,a.x),ratio(b.y,a.y),ratio(b.z,a.z)} : Vec{1,1,1};
        table.steps.push_back({factor,children[i]*columns});
    }
    table.states=states.size();
    table.columns=columns;
    table.wavelengths=spectrum.bands.size();
    return integrated[0];
}
} // namespace

void Scene::prepareSpectral(const std::string& path,int maxDepth,const std::string& secondPath) {
    using Clock=std::chrono::steady_clock;
    const auto start=Clock::now();
    if(spectral.maxDepth || maxDepth<1 || maxDepth>64)
        throw std::runtime_error("load a fresh scene and select a spectral depth in [1,64]");
    if(medium.enabled || !envPixels.empty() || maxcomp(envColor)>0 || !albedoPixels.empty() ||
       !materialAlbedoMaps.empty() || !normalPixels.empty() || !opacityPixels.empty())
        throw std::runtime_error("spectral mode requires untextured surfaces without media or environment");
    auto spectrum=readSpectrum(path,*this);
    Spectrum second;
    if(!secondPath.empty()) {
        second=readSpectrum(secondPath,*this);
        if(second.materials!=spectrum.materials)
            throw std::runtime_error("spectral pair requires identical material names in identical order");
    }
    auto updated=materials;
    assignColumns(spectrum,second,updated);
    for(size_t i=0;i<updated.size();++i) {
        const auto& m=updated[i];
        if(m.kind==Kind::Unlit)
            throw std::runtime_error("spectral mode does not support unlit materials");
        if(m.spectralColumn==UINT32_MAX && (m.color.x!=m.color.y || m.color.y!=m.color.z))
            throw std::runtime_error("expected an achromatic light or an explicit reflectance for "+materialNames.at(i));
    }
    SpectralTable table;
    table.maxDepth=maxDepth;
    auto white=compileSteps(spectrum,second,table);
    double peak=maxcomp(white);
    if(!table.responses.empty()) peak=std::max(peak,maxcomp(table.responses[0].second));
    for(auto& m:updated) if(m.kind==Kind::Light) {
        if(peak*maxcomp(m.color)>std::numeric_limits<float>::max() ||
           (!table.responses.empty() && std::max(peak,maxcomp(m.color))>std::numeric_limits<float>::max()))
            throw std::runtime_error("spectral radiance out of range");
        if(table.responses.empty()) m.color=m.color*white;
    }
    table.buildMs=std::chrono::duration<double,std::milli>(Clock::now()-start).count();
    materials.swap(updated);
    spectral=std::move(table);
}

std::string SpectralTable::jsonFields() const {
    if(!maxDepth) return {};
    std::ostringstream out;
    out<<", \"color_space\": \"XYZ\", \"spectral_samples\": "<<wavelengths
       <<", \"spectral_states\": "<<states<<", \"spectral_materials\": "<<columns
       <<", \"spectral_transitions\": "<<steps.size()<<", \"spectral_build_ms\": "<<buildMs;
    if(secondWavelengths) out<<", \"spectral_pair_samples\": "<<secondWavelengths;
    return out.str();
}
} // namespace rt
