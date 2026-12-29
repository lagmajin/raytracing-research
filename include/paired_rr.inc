// Pair adjacent paths, never active-queue neighbors. Use a fresh dimension
// at each depth. Integer tickets avoid an endpoint at 1 and quantize the
// actual compensation probability to the same grid as the lottery.
float pairedSurvival(uint key, uint path, uint bounce, float probability) {
    uint ticket=RR_HASH(key ^ RR_HASH((path>>1u)+0x6c8e9cf5u) ^ RR_HASH(bounce+0x94d049bbu)) >> 9u;
    if((path&1u)!=0u) ticket=8388607u-ticket;
    float slots=ceil(clamp(probability,0.0,1.0)*8388608.0);
    return float(ticket)<slots ? slots/8388608.0 : 0.0;
}
// Bounce 1 leaves the primary surface. Energy is a throughput proxy,
// not a radiance bound. The ticket returned above sets the actual weight.
float diffuseLodProbability(uint level,uint bounce,float energy) {
    if(level==0u || bounce<4u-level) return 1.0;
    float floorP=level==1u ? 0.75 : (level==2u ? 0.5 : 0.25);
    float scale=level==1u ? 2.0 : (level==2u ? 1.25 : 1.0);
    return clamp(scale*sqrt(max(0.0,energy)),floorP,1.0);
}
#undef RR_HASH
