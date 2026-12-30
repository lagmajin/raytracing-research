// Exactly one translation unit per renderer, never linked into rtcore or DLLs.
#if defined(RT_ALLOC_MI)
#include <mimalloc-new-delete.h>
#elif defined(RT_ALLOC_SN)
#include <snmalloc/override/new.cc>
#elif defined(RT_ALLOC_JE)
#include <new>
#include <bit>
#define JEMALLOC_NO_DEMANGLE
#include <jemalloc/jemalloc.h>
namespace {
void* allocateJe(std::size_t n,int flags) {
    for(;;) {
        if(void* p=je_mallocx(n ? n : 1,flags)) return p;
        auto handler=std::get_new_handler();
        if(!handler) throw std::bad_alloc();
        handler();
    }
}
void releaseJe(void* p) noexcept { if(p) je_dallocx(p,0); }
}
void* operator new(std::size_t n) { return allocateJe(n,0); }
void* operator new[](std::size_t n) { return allocateJe(n,0); }
void* operator new(std::size_t n,std::align_val_t a) { return allocateJe(n,MALLOCX_LG_ALIGN(std::countr_zero(std::size_t(a)))); }
void* operator new[](std::size_t n,std::align_val_t a) { return ::operator new(n,a); }
void operator delete(void* p) noexcept { releaseJe(p); }
void operator delete[](void* p) noexcept { releaseJe(p); }
void operator delete(void* p,std::size_t) noexcept { releaseJe(p); }
void operator delete[](void* p,std::size_t) noexcept { releaseJe(p); }
void operator delete(void* p,std::align_val_t) noexcept { releaseJe(p); }
void operator delete[](void* p,std::align_val_t) noexcept { releaseJe(p); }
void operator delete(void* p,std::size_t,std::align_val_t) noexcept { releaseJe(p); }
void operator delete[](void* p,std::size_t,std::align_val_t) noexcept { releaseJe(p); }
#endif
