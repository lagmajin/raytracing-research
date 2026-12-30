// Trusted local cache only. Persist vertex bytes and format bits, never GPU addresses.
#include <intrin.h>
static std::filesystem::path vertexCacheDir;
struct MixedCache {
    std::filesystem::path path;
    bool hit=false,written=false;
    struct Header {
        UINT64 version=0x314353414c43584dull,source=0,count=0,precision=0,bytes=0,maskHash=0,dataHash=0;
    } header;
    // Independent lanes avoid a long per-word dependency chain. This checksum
    // detects stale or damaged local files, not adversarial modifications.
    static UINT64 serial(const void* data,size_t n) {
        auto p=static_cast<const unsigned char*>(data);
        UINT64 h=1469598103934665603ull^n;
#ifdef _M_X64
        if(IsProcessorFeaturePresent(PF_SSE4_2_INSTRUCTIONS_AVAILABLE)) {
            UINT64 a=0,b=1,c=2,d=3;
            for(;n>=32;n-=32,p+=32) {
                UINT64 w[4]; std::memcpy(w,p,32);
                a=_mm_crc32_u64(a,w[0]); b=_mm_crc32_u64(b,w[1]);
                c=_mm_crc32_u64(c,w[2]); d=_mm_crc32_u64(d,w[3]);
            }
            for(UINT64 x:{a,b,c,d}) h=(h^x)*1099511628211ull;
        }
#endif
        for(;n;--n) h=(h^*p++)*1099511628211ull;
        return h;
    }
    static UINT64 checksum(const void* data,size_t n,void* copy=nullptr) {
        if(n<4*1024*1024) {
            if(copy) std::memcpy(copy,data,n);
            return serial(data,n);
        }
        constexpr size_t lanes=8;
        std::array<UINT64,lanes> partial{};
        auto run=[&](size_t i) {
            const size_t offset=n/lanes*i;
            const size_t size=i==lanes-1?n-offset:n/lanes;
            auto src=static_cast<const unsigned char*>(data)+offset;
            // Touch each mapped page once while it is hot.
            UINT64 h=0;
            for(size_t j=0;j<size;j+=65536) {
                auto count=std::min<size_t>(65536,size-j);
                h=(h^serial(src+j,count))*1099511628211ull;
                if(copy) std::memcpy(static_cast<unsigned char*>(copy)+offset+j,src+j,count);
            }
            partial[i]=h;
        };
        std::vector<std::future<void>> tasks;
        for(size_t i=1;i<lanes;++i) tasks.push_back(std::async(std::launch::async,run,i));
        run(0);
        for(auto& task:tasks) task.get();
        return serial(partial.data(),sizeof(partial));
    }
    struct View {
        const unsigned char* data=nullptr;
        ~View(){if(data) UnmapViewOfFile(data);}
    };
    ComPtr<ID3D12Resource> load(Device& d,const std::vector<float>& v,
                               std::vector<unsigned char>& mask,std::vector<UINT>& offsets) {
        header.source=checksum(v.data(),v.size()*4);
        header.count=v.size();
        header.precision=fineGrid?19:17;
        header.maskHash=checksum(mask.data(),mask.size());
        path=vertexCacheDir/("mixed-v2-"+std::to_string(checksum(&header,sizeof(header)))+".bin");
        HANDLE f=CreateFileW(path.c_str(),GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,nullptr,
                             OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
        if(f==INVALID_HANDLE_VALUE) return {};
        LARGE_INTEGER length{};
        HANDLE section=nullptr;
        if(GetFileSizeEx(f,&length) && length.QuadPart>0 &&
           UINT64(length.QuadPart)<=sizeof(Header)+mask.size()+v.size()*4)
            section=CreateFileMappingW(f,nullptr,PAGE_READONLY,0,0,nullptr);
        CloseHandle(f);
        if(!section) return {};
        View view;
        view.data=static_cast<const unsigned char*>(MapViewOfFile(section,FILE_MAP_READ,0,0,0));
        CloseHandle(section);
        if(!view.data || UINT64(length.QuadPart)<sizeof(Header)+mask.size()) return {};
        Header saved;
        std::memcpy(&saved,view.data,sizeof(saved));
        if(saved.version!=header.version || saved.source!=header.source || saved.count!=header.count ||
           saved.precision!=header.precision || saved.maskHash!=header.maskHash ||
           saved.bytes!=UINT64(length.QuadPart)-sizeof(saved)-mask.size()) return {};
        auto bits=view.data+sizeof(saved);
        auto payload=bits+mask.size();
        UINT64 size=0;
        offsets.resize(mask.size());
        for(size_t i=0;i<mask.size();++i) {
            if(bits[i]>mask[i]) return {};
            offsets[i]=UINT(size);
            auto n=std::min<size_t>(756,v.size()-i*756);
            size+=bits[i]?12+2*n:4*n;
        }
        if(size!=saved.bytes) return {};
        auto vb=d.buffer(size,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        void* mapped=nullptr;
        D3D12_RANGE empty{0,0};
        check(vb->Map(0,&empty,&mapped),"map cached vertices");
        UINT64 digest=checksum(payload,size,mapped)^checksum(bits,mask.size());
        vb->Unmap(0,nullptr);
        if(digest!=saved.dataHash) return {};
        std::memcpy(mask.data(),bits,mask.size());
        packedBytes=size;
        hit=true;
        return vb;
    }
    void save(const std::vector<unsigned char>& mask,const std::vector<std::vector<UINT16>>& parts) {
        std::error_code ec;
        std::filesystem::create_directories(vertexCacheDir,ec);
        if(ec) return;
        auto temp=path;
        temp+=L"."+std::to_wstring(GetCurrentProcessId())+L".tmp";
        auto file=CreateFileW(temp.c_str(),GENERIC_READ|GENERIC_WRITE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
        if(file==INVALID_HANDLE_VALUE) return;
        header.bytes=packedBytes;
        auto section=CreateFileMappingW(file,nullptr,PAGE_READWRITE,0,DWORD(sizeof(header)+mask.size()+packedBytes),nullptr);
        if(section) {
            auto base=static_cast<unsigned char*>(MapViewOfFile(section,FILE_MAP_WRITE,0,0,0));
            if(base) {
                std::memcpy(base+sizeof(header),mask.data(),mask.size());
                auto payload=base+sizeof(header)+mask.size(),cursor=payload;
                for(auto& part:parts) {
                    std::memcpy(cursor,part.data(),part.size()*2);
                    cursor+=part.size()*2;
                }
                header.dataHash=checksum(payload,packedBytes)^checksum(mask.data(),mask.size());
                std::memcpy(base,&header,sizeof(header));
                written=UnmapViewOfFile(base)!=0;
            }
            CloseHandle(section);
        }
        CloseHandle(file);
        written=written && MoveFileExW(temp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING);
        if(!written) DeleteFileW(temp.c_str());
    }
};
