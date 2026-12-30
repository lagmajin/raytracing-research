// Mixed CLAS input. Keep geometry IDs and each original 42-face group intact.
static bool deviceClas=false,mixedClas=false, fineGrid=false;
#include "dxr2_quant.hpp"
#include "dxr2_vertex_cache.hpp"
struct MixedInput {
    MixedGpu gpu;
    MixedCache cache;
    std::vector<UINT> offsets;
    std::vector<unsigned char> quantized;
    UINT compactCount=0;
    ComPtr<ID3D12Resource> upload(Device& d,const std::vector<float>& v,const std::vector<uint32_t>& lights) {
        enum : UINT { stride=42*18 };
        if(v.empty() || v.size()%18) throw std::runtime_error("mixed CLAS needs expanded faces");
        quantized.assign((v.size()+stride-1)/stride,1);
        for(auto id:lights) quantized.at(id/42)=0;
        if(!vertexCacheDir.empty()) {
            if(auto vb=cache.load(d,v,quantized,offsets)) {
                compactCount=UINT(std::count(quantized.begin(),quantized.end(),1));
                return vb;
            }
        }
        if(deviceClas) return d.upload(v);
        if(gpuQuant) {
            gpu.classify(d,v,quantized);
            compactCount=UINT(std::count(quantized.begin(),quantized.end(),1));
            offsets.resize(quantized.size());
            for(UINT i=0;i<quantized.size();++i) {
                offsets[i]=i*stride*4;
                size_t n=std::min<size_t>(stride,v.size()-size_t(i)*stride);
                packedBytes+=quantized[i]?12+2*n:4*n;
            }
            return gpu.src;
        }
        // One shared grid across compressed clusters, maximum half-step 3.82 micrometres at metre scale.
        const int exponent=fineGrid ? -19 : -17;
        const double scale=std::ldexp(1.,-exponent);
        const size_t workers=std::min<size_t>(8,(quantized.size()+1023)/1024);
        offsets.resize(quantized.size());
        std::vector<std::vector<UINT16>> parts(workers);
        auto start=[&](size_t i){return i*quantized.size()/workers;};
        auto encode=[&](size_t i) {
          auto& data=parts[i];
          data.reserve((start(i+1)-start(i))*stride*2);
          for(size_t base=start(i)*stride;base<start(i+1)*stride;base+=stride) {
            const size_t end=std::min(base+stride,v.size());
            offsets[base/stride]=UINT(data.size()*2);
            auto& use=quantized[base/stride];
            int lo[3]={8388607,8388607,8388607},hi[3]={-8388608,-8388608,-8388608};
            int xyz[stride];
            for(size_t j=base;use && j<end;++j) {
                double x=v[j]*scale;
                if(!(x>=-8388608 && x<=8388607)) {use=0; break;}
                int q=int(x+(x<0 ? -.5 : .5)), c=int(j%3);
                xyz[j-base]=q;
                lo[c]=std::min(lo[c],q);
                hi[c]=std::max(hi[c],q);
                if(hi[c]-lo[c]>65535) use=0;
            }
            for(size_t j=base;use && j<end;j+=9) {
                const float* p=v.data()+j;
                // Padded second triangle is intentionally degenerate.
                if((j-base)%18 && !std::memcmp(p+3,p+6,3*sizeof(float))) continue;
                double u[3],w[3],a=0,b=0,c=0;
                for(int k=0;k<3;++k) {
                    u[k]=double(p[k+3])-p[k]; w[k]=double(p[k+6])-p[k];
                    a+=u[k]*u[k]; b+=w[k]*w[k]; c+=(u[k]-w[k])*(u[k]-w[k]);
                }
                double area2=0;
                for(int k=0;k<3;++k) {
                    int t=(k+1)%3;
                    double f=u[k]*w[t]-u[t]*w[k];
                    area2+=f*f;
                }
                // Reject minimum altitude <= 32 grid steps.
                if(area2<=std::max({a,b,c})*(32./scale)*(32./scale)) use=0;
            }
            if(!use) {
                auto n=data.size();
                data.resize(n+(end-base)*2);
                std::memcpy(data.data()+n,v.data()+base,(end-base)*sizeof(float));
                continue;
            }

            D3D12_VERTEX_FORMAT_COMPRESSED1_HEADER h{};
            ENCODE_D3D12_COMPRESSED1_EXPONENT_X_ANCHOR(h,exponent+127,lo[0]);
            ENCODE_D3D12_COMPRESSED1_XY_BITS_Y_ANCHOR(h,15,15,lo[1]);
            ENCODE_D3D12_COMPRESSED1_Z_BITS_Z_ANCHOR(h,15,lo[2]);
            auto n=data.size();
            data.resize(n+6);
            std::memcpy(data.data()+n,&h,sizeof(h));
            for(size_t j=0;j<end-base;++j) data.push_back(UINT16(xyz[j]-lo[j%3]));
          }
        };
        std::vector<std::future<void>> tasks;
        for(size_t i=1;i<workers;++i) tasks.push_back(std::async(std::launch::async,encode,i));
        encode(0);
        for(auto& task:tasks) task.get();
        compactCount=UINT(std::count(quantized.begin(),quantized.end(),1));
        packedBytes=0;
        for(size_t i=0;i<workers;++i) {
            for(size_t j=start(i);j<start(i+1);++j) offsets[j]+=UINT(packedBytes);
            packedBytes+=parts[i].size()*2;
        }
        auto vb=d.buffer(packedBytes,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr;
        D3D12_RANGE empty{0,0};
        check(vb->Map(0,&empty,&mapped),"mixed CLAS upload");
        for(size_t i=0;i<workers;++i)
            std::memcpy(static_cast<unsigned char*>(mapped)+offsets[start(i)],parts[i].data(),parts[i].size()*2);
        vb->Unmap(0,nullptr);
        if(!vertexCacheDir.empty()) cache.save(quantized,parts);
        return vb;
    }
};
