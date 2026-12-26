// t5 is available only for surface transport without media.
#ifdef RT_SPECTRAL_PAIR
struct SpectralPair { float3 first; uint next; float3 second; uint pad; };
StructuredBuffer<SpectralPair> spectralPairs : register(t5);
#else
struct SpectralStep { float3 ratio; uint next; };
StructuredBuffer<SpectralStep> spectralSteps : register(t5);
#endif

#ifdef RT_SPECTRAL_DEPTHS
uint4 spectralCutoffs() {
    return (temporal.w >> uint4(0,8,16,24)) & 127u;
}

bool spectralTails() { return (temporal.w & 0x80000000u)!=0; }

// Sum the small terms directly. Subtracting two rounded prefix images can
// discard them even if path selection and random numbers match exactly.
void addTail(inout float3 bins[4],float3 light,uint lightDepth) {
    if(spectralTails()) {
        uint4 cutoffs=spectralCutoffs();
        [unroll] for(uint t=0;t<4;++t)
            if(cutoffs[t] && lightDepth>cutoffs[t]) bins[t]+=light;
    }
}
#endif
