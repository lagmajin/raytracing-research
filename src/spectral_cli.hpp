#pragma once

#include <array>
#include <charconv>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <string_view>

namespace rt {

// A depth snapshot is the result that the same sample would have produced if
// the depth limit alone were shorter. Both front ends use identical cutoffs.
struct SpectralInput {
    std::string first,second;
    std::array<int,4> depths{};
    unsigned count=0;
    bool tails=false;

    bool consume(std::string_view flag,int& index,int argc,char** argv) {
        auto next=[&]() -> const char* {
            if(++index>=argc || !*argv[index])
                throw std::runtime_error("missing argument for "+std::string(flag));
            return argv[index];
        };
        if(flag=="--spectral-table" || flag=="--spectral-pair") {
            if(!first.empty()) throw std::runtime_error("choose one spectral input");
            first=next();
            if(flag=="--spectral-pair") second=next();
            return true;
        }
        if(flag!="--spectral-depths" && flag!="--spectral-tails") return false;
        tails=flag=="--spectral-tails";
        if(count) throw std::runtime_error("choose one spectral depth list");
        std::string_view list=next();
        int previous=0;
        while(true) {
            auto separator=list.find(',');
            auto token=list.substr(0,separator);
            int depth=0;
            auto parsed=std::from_chars(token.data(),token.data()+token.size(),depth);
            if(parsed.ec!=std::errc{} || parsed.ptr!=token.data()+token.size() || depth<=previous || count==depths.size())
                throw std::runtime_error("expected 1 to 4 increasing spectral depths, e.g. 2,4,6,8");
            depths[count++]=previous=depth;
            if(separator==std::string_view::npos) return true;
            list.remove_prefix(separator+1);
        }
    }

    void validate(int maxDepth,bool terminalNee,int prefixDepth) const {
        if(!count) return;
        if(first.empty() || !second.empty() || depths[count-1]>=maxDepth)
            throw std::runtime_error("spectral depth output requires one --spectral-table and cutoffs below max_depth");
        if(terminalNee || prefixDepth)
            throw std::runtime_error("depth snapshots require paths without terminal NEE or prefix sampling");
    }

    // The spectral shader does not otherwise use the fourth temporal constant.
    uint32_t packedDepths() const {
        // Each cutoff is <= 63. The top bit switches from prefixes to
        // direct accumulation of all contributions strictly after each cutoff.
        uint32_t word=tails ? 0x80000000u : 0;
        for(unsigned i=0;i<count;++i) word|=uint32_t(depths[i])<<(8*i);
        return word;
    }
    std::string outputPath(const std::string& path,unsigned i) const {
        return path+(tails ? ".tail" : ".d")+std::to_string(depths.at(i))+".pfm";
    }
    std::string jsonFields() const {
        if(!count) return {};
        std::string field=tails ? ", \"spectral_tails\": [" : ", \"spectral_depths\": [";
        for(unsigned i=0;i<count;++i) {
            if(i) field+=", ";
            field+=std::to_string(depths[i]);
        }
        return field+"]";
    }
};
} // namespace rt
