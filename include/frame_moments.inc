// Welford over RGB pass means. The sum of channel variances estimates
// squared Euclidean error. A negative count marks a frozen pixel.
#ifdef GL_core_profile
#define MOM_RGB vec3
#define MOM_RGBA vec4
#else
#define MOM_RGB float3
#define MOM_RGBA float4
#endif
MOM_RGBA updateMoments(MOM_RGB value, MOM_RGBA previous, inout MOM_RGBA moments, float tolerance) {
    float n = previous.w + 1.0;
    MOM_RGB delta = value - previous.xyz;
    MOM_RGB mean = previous.xyz + delta / n;
    if (tolerance > 0.0) {
        moments.xyz += delta * (value - mean);
        if (n >= 4.0) {
            float limit = tolerance * max(length(mean), 0.02);
            float total = moments.x + moments.y + moments.z;
            bool quiet = total <= n * (n - 1.0) * limit * limit;
            // Require two consecutive checks. Keep early dark paths alive
            // until eight samples because rare emitters may arrive late.
            if (quiet && moments.w > 0.0 && (length(mean) > 0.0 || n >= 8.0)) n = -n;
            moments.w = quiet ? 1.0 : 0.0;
        }
    }
    return MOM_RGBA(mean,n);
}
#undef MOM_RGB
#undef MOM_RGBA
