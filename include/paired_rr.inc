// Pair adjacent paths, never active-queue neighbors. Use a fresh dimension
// at each depth. Integer tickets avoid an endpoint at 1 and quantize the
// actual compensation probability to the same grid as the lottery.
float pairedSurvival(uint key, uint path, uint bounce, float probability) {
    uint ticket=RR_HASH(key ^ RR_HASH((path>>1u)+0x6c8e9cf5u) ^ RR_HASH(bounce+0x94d049bbu)) >> 9u;
    if((path&1u)!=0u) ticket=8388607u-ticket;
    float slots=ceil(clamp(probability,0.0,1.0)*8388608.0);
    return float(ticket)<slots ? slots/8388608.0 : 0.0;
}
#undef RR_HASH
