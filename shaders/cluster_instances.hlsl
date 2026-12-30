// Emit D3D12_RTAS_OPERATION_INSTANTIATE_CLUSTER_TEMPLATES_ARGS on device.
cbuffer Params : register(b0) { uint2 vertices; uint shapes; uint capacity; uint direct; };
ByteAddressBuffer addresses : register(t0);
RWByteAddressBuffer args : register(u0);

[RootSignature("RootConstants(num32BitConstants=5,b0),SRV(t0),UAV(u0)")]
[numthreads(64,1,1)]
void main(uint3 tid : SV_DispatchThreadID) {
    uint i = tid.x, first = i * capacity;
    if (first >= shapes) return;

    uint lo = vertices.x + first * 72;
    uint hi = vertices.y + uint(lo < vertices.x);
    if (direct != 0) {
        // Clone one validated triangle record and patch the four varying fields.
        uint base = i * 80;
        uint count = min(capacity, shapes - first);
        uint4 head = addresses.Load4(0);
        head.x = i;
        head.z = 2 * count | ((6 * count) << 16);
        args.Store4(base, head);
        args.Store4(base + 16, addresses.Load4(16));
        args.Store4(base + 32, uint4(lo, hi, addresses.Load2(40)));
        uint4 geometry = addresses.Load4(48);
        uint old = geometry.x;
        geometry.x += first * 8;
        geometry.y += uint(geometry.x < old);
        args.Store4(base + 48, geometry);
        args.Store4(base + 64, addresses.Load4(64));
        return;
    }
    uint tail = (i != 0 && shapes - first < capacity) ? 1 : 0;
    uint2 address = addresses.Load2(tail * 8);
    args.Store4(i * 32, uint4(first, i, address));
    args.Store4(i * 32 + 16, uint4(lo, hi, 12, 0));
}
