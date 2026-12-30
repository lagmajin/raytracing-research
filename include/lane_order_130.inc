// Fixed 8x8 full-ray dispatch only. Permute lanes before pixel bounds checks.
// The top-level tile and pixel-keyed random streams stay unchanged.
uint laneOrder130(uint x, uint y) {
#if RT_LANE_ORDER == 1
    return (x << 3u) | y;
#elif RT_LANE_ORDER == 2
    // Four consecutive lanes cover a 2x2 block.
    return (x & 1u) | ((x & 2u) << 2u) | ((x & 4u) >> 1u)
         | ((y & 1u) << 4u) | ((y & 2u) << 1u) | ((y & 4u) << 3u);
#elif RT_LANE_ORDER == 3
    // Alternating rows reverse only the low three bits.
    return (x ^ ((y & 1u) * 7u)) | (y << 3u);
#else
#error Unsupported RT_LANE_ORDER
#endif
}
