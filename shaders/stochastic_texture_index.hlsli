// frac(uv) * size - 0.5 produces a base index in [-1, size-1].
// Bilinear selection can add one, so a single conditional wrap per axis is
// sufficient, including size == 1.
int2 wrapStochasticTexturePixel(int2 pixel,uint width,uint height) {
    int w=int(width),h=int(height);
    return int2(pixel.x<0 ? pixel.x+w : (pixel.x>=w ? pixel.x-w : pixel.x),
                pixel.y<0 ? pixel.y+h : (pixel.y>=h ? pixel.y-h : pixel.y));
}
