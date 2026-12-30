"""Check binary queue addressing and light mixture independently of the GPU."""
import random
rng=random.Random(42)
for n in [1, 31, 63, 64, 65, 127, 129, 4099, 6305]:
    for population in [[-1],[0],[1],[-1,0,1]]:
        bins=[rng.choice(population) for _ in range(n)]
        starts=list(range(0,n,64))
        film=[None]*n
        counts=[]
        for b in (0,1):
            rng.shuffle(starts)
            cursor=0
            for start in starts:
                for pixel in range(start,min(n,start+64)):
                    if bins[pixel]!=b:
                        continue
                    j=n-1-cursor if b else cursor
                    assert film[j] is None
                    film[j]=pixel
                    cursor+=1
            counts.append(cursor)
        queue=[film[j if j<counts[0] else n-1-(j-counts[0])] for j in range(sum(counts))]
        assert sorted(queue)==[i for i,v in enumerate(bins) if v>=0]
        assert [bins[i] for i in queue]==[0]*counts[0]+[1]*counts[1]

for n in range(2,129):
    # 16 equally spaced subintervals per light with a fixed reservoir.
    weights=[0.]*n
    for j in range(n*16):
        k=n-1 if j%16==0 else j//16
        weights[k]+=1/(15+(n if k==n-1 else 0))
    assert all(abs(w-1)<1e-12 for w in weights)
print('binary queues and conditional light weights OK')
# Stable local LSD ranks, including the boundary between the two 32-bit words.
for n in range(65):
    items=[i|(rng.randrange(16)<<22) for i in range(n)]
    lanes=items+[0xffffffff]*(64-n)
    for shift in (22,24):
        masks=[0]*8
        for i,v in enumerate(lanes):
            masks[2*((v>>shift)&3)+(i>>5)] |= 1<<(i&31)
        target=[None]*64
        for i,v in enumerate(lanes):
            limit=2*((v>>shift)&3)+(i>>5)
            rank=sum(x.bit_count() for x in masks[:limit])
            rank+=(masks[limit]&((1<<(i&31))-1)).bit_count()
            assert target[rank] is None
            target[rank]=v
        lanes=target
    assert lanes[:n]==sorted(items,key=lambda x:x>>22)
    assert all(v==0xffffffff for v in lanes[n:])

def refresh_dates(access):
    birth=None
    dates=[]
    for frame,hits in enumerate(access):
        prev=access[frame-1] if frame else 0
        period=1 if prev>=256 else 2 if prev>=16 else 8
        if hits and (birth is None or frame-birth>=period):
            birth=frame
            dates.append(frame)
    return dates
for hits,period in [(1,8),(15,8),(16,2),(255,2),(256,1)]:
    assert refresh_dates([hits]*10)==list(range(0,10,period))
assert refresh_dates([1]+[0]*8+[1])==[0,9]
print('stable digit ranks and cell age thresholds OK')

# Packed temporal proposal. Exercise the cap beyond the ten rendered frames.
import math
for birth in range(1,33):
    for count in range(1,22):
        for k in (0,1,127):
            for mass in (2e-8, 0.5, 1., 1e4, 1e12):
                code=round((math.log2(mass)+64)*128)
                word=(code<<18)|(count<<13)|(birth<<7)|k
                assert word<2**32
                assert (word&127,(word>>7)&63,(word>>13)&31)==(k,birth,count)
                recovered=2**((word>>18)/128-64)
                assert abs(recovered/mass-1)<=2**(1/256)-1+1e-14
                n=min(count,20)
                history=mass*n/count
                assert 1+n<=21 and math.isclose(history/n,mass/count)
print('packed temporal reservoir OK')
