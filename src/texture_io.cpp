#include "texture_io.hpp"
#include <cstring>
#include <fstream>
#include <limits>

namespace rt {
bool readPfm(const std::string& path,std::vector<Vec>& pixels,int& width,int& height,double& fileScale) {
    std::ifstream in(path,std::ios::binary);
    if(!in) return false;
    std::string magic;
    if(!(in>>magic) || (magic!="PF" && magic!="Pf")) return false;
    int channels=magic=="PF" ? 3 : 1;
    if(!(in>>width>>height) || width<=0 || height<=0) return false;
    double scale;
    if(!(in>>scale) || !std::isfinite(scale) || scale==0) return false;
    char separator=0;
    if(!in.get(separator) || (separator!='\n' && separator!='\r')) return false;
    if(separator=='\r' && in.peek()=='\n') in.get();
    bool fileLittle=scale<0;
    fileScale=std::abs(scale);
    const size_t w=size_t(width),h=size_t(height),c=size_t(channels);
    if(w>std::numeric_limits<size_t>::max()/h || w*h>std::numeric_limits<size_t>::max()/c) return false;
    size_t count=w*h*c;
    if(count>size_t(std::numeric_limits<std::streamsize>::max())/sizeof(float) || count>std::vector<float>().max_size()) return false;
    std::vector<float> data(count);
    in.read(reinterpret_cast<char*>(data.data()),std::streamsize(count*sizeof(float)));
    if(!in) return false;
    if(!fileLittle) {
        for(float& value:data) {
            uint32_t bits;
            std::memcpy(&bits,&value,sizeof(bits));
            bits=((bits&0x000000FFu)<<24)|((bits&0x0000FF00u)<<8)|
                 ((bits&0x00FF0000u)>>8)|((bits&0xFF000000u)>>24);
            std::memcpy(&value,&bits,sizeof(value));
        }
    }
    pixels.assign(size_t(width)*size_t(height),Vec{});
    for(int fileRow=0;fileRow<height;++fileRow) {
        int imageRow=height-1-fileRow;
        for(int x=0;x<width;++x) {
            size_t src=(size_t(fileRow)*size_t(width)+size_t(x))*size_t(channels);
            Vec c=channels==3 ? Vec{data[src],data[src+1],data[src+2]}
                              : Vec{data[src],data[src],data[src]};
            c=c*fileScale;
            if(!std::isfinite(c.x) || !std::isfinite(c.y) || !std::isfinite(c.z)) return false;
            pixels[size_t(imageRow)*size_t(width)+size_t(x)]=c;
        }
    }
    return true;
}
void buildMipChain(const std::vector<Vec>& base,int width,int height,std::vector<std::vector<Vec>>& mips,std::vector<std::array<int,2>>& sizes) {
    mips.clear(); sizes.clear(); mips.push_back(base); sizes.push_back({width,height});
    while(width>1 || height>1) {
        int nw=std::max(1,width/2),nh=std::max(1,height/2);
        const auto& src=mips.back(); std::vector<Vec> dst(size_t(nw)*size_t(nh));
        for(int y=0;y<nh;++y) for(int x=0;x<nw;++x) {
            int x0=x*width/nw,x1=(x+1)*width/nw,y0=y*height/nh,y1=(y+1)*height/nh;
            Vec sum{}; int count=0;
            for(int sy=y0;sy<y1;++sy) for(int sx=x0;sx<x1;++sx) { sum=sum+src[size_t(sy)*width+sx]; ++count; }
            dst[size_t(y)*nw+x]=sum/double(count);
        }
        width=nw;height=nh;mips.push_back(std::move(dst));sizes.push_back({width,height});
    }
}
}
